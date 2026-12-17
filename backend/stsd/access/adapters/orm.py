'''Access 的 SQLAlchemy ORM 映射。

Access 独占 ``users``、``projects``、``project_members``、
``project_versions`` 四张表。其他模块只通过 Access 的读接口取数据，不直接
查询这些表。
'''

from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    Engine,
    ForeignKey,
    MetaData,
    String,
    Table,
    Text,
    TypeDecorator,
    inspect,
    text,
)
from sqlalchemy.orm import clear_mappers, registry

from stsd.access.domain.errors import InvalidArgument
from stsd.access.domain.model import (
    Document,
    Project,
    ProjectMember,
    ProjectVersion,
    User,
    VersionScope,
)
from stsd.shared.env_config import (
    InvalidEnvironmentConfig,
    ProjectEnvironments,
)

metadata = MetaData()
mapper_registry = registry(metadata=metadata)


class UTCDateTime(TypeDecorator):
    '''SQLite 不保存时区，读出来补回 UTC，保持领域层使用 aware datetime。'''

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        return value.astimezone(timezone.utc) if value is not None else None

    def process_result_value(self, value: datetime | None, dialect):
        return value.replace(tzinfo=timezone.utc) if value is not None else None


class DocumentsJSON(TypeDecorator):
    '''项目版本的文档列表：值对象元组整体存成一列 JSON。

    反序列化兼容没有 ``doc_id`` / ``name`` 的旧数据：按稳定规则补
    ``legacy-{index}`` 与 ``kind``；写入校验只在服务层命令入口执行，
    历史超长/不规范文本不会被读库打断。
    '''

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: tuple[Document, ...] | None, dialect):
        return json.dumps(
            [
                {
                    'doc_id': doc.doc_id,
                    'name': doc.name,
                    'kind': doc.kind,
                    'text': doc.text,
                }
                for doc in value or ()
            ],
            ensure_ascii=False,
        )

    def process_result_value(self, value: str | None, dialect):
        documents: list[Document] = []
        for index, doc in enumerate(json.loads(value or '[]')):
            documents.append(
                Document(
                    kind=doc['kind'],
                    text=doc['text'],
                    doc_id=doc.get('doc_id') or f'legacy-{index}',
                    name=doc.get('name') or '',
                )
            )
        return tuple(documents)


class WebConfigJSON(TypeDecorator):
    '''项目环境配置整体存成一列 JSON。

    写入时要求领域值对象并输出规范化结构；读库兼容历史空对象或不规范
    旧数据，遇到脏数据时丢弃坏环境而不打断读取。
    '''

    impl = Text
    cache_ok = True

    def process_bind_param(
        self, value: ProjectEnvironments | object | None, dialect
    ):
        if value is None:
            config = ProjectEnvironments()
        elif isinstance(value, ProjectEnvironments):
            config = value
        else:
            try:
                config = ProjectEnvironments.from_dict(value)
            except InvalidEnvironmentConfig as exc:
                raise InvalidArgument(str(exc)) from exc
        return json.dumps(
            config.to_dict(), ensure_ascii=False, sort_keys=True
        )

    def process_result_value(self, value: str | None, dialect):
        try:
            raw = json.loads(value or '{}')
        except (TypeError, ValueError):
            return ProjectEnvironments()
        try:
            return ProjectEnvironments.from_dict(raw, strict=False)
        except (InvalidEnvironmentConfig, TypeError, ValueError):
            return ProjectEnvironments()


class VersionScopeJSON(TypeDecorator):
    '''项目版本的本轮测试范围与排除项，序列化为 JSON 文本。'''

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: VersionScope | None, dialect):
        if value is None:
            return '{}'
        resolved = (
            value
            if isinstance(value, VersionScope)
            else VersionScope.from_dict(value)
        )
        return json.dumps(resolved.to_dict(), ensure_ascii=False)

    def process_result_value(self, value: str | None, dialect):
        if not value:
            return VersionScope()
        try:
            raw = json.loads(value)
            return VersionScope.from_dict(raw)
        except (ValueError, InvalidArgument):
            return VersionScope()


users = Table(
    'users', metadata,
    Column('user_id', String, primary_key=True),
    Column('name', String, nullable=False),
    Column('email', String),
    Column('password_hash', String, nullable=False),
    Column('created_by', String, nullable=False),
    Column('created_at', UTCDateTime, nullable=False),
)

projects = Table(
    'projects', metadata,
    Column('project_id', String, primary_key=True),
    Column('name', String, nullable=False),
    Column('web_config', WebConfigJSON, nullable=False),
    Column('created_by', String, nullable=False),
    Column('created_at', UTCDateTime, nullable=False),
)

project_members = Table(
    'project_members', metadata,
    Column('project_id', String,
           ForeignKey('projects.project_id'), primary_key=True),
    Column('user_id', String,
           ForeignKey('users.user_id'), primary_key=True),
    Column('added_by', String, nullable=False),
    Column('added_at', UTCDateTime, nullable=False),
)

# 项目版本以 (project_id, proj_ver) 标识；同一项目内 proj_ver 唯一。
project_versions = Table(
    'project_versions', metadata,
    Column('project_id', String,
           ForeignKey('projects.project_id'), primary_key=True),
    Column('proj_ver', String, primary_key=True),
    Column('docs', DocumentsJSON, nullable=False),
    Column('created_by', String, nullable=False),
    Column('created_at', UTCDateTime, nullable=False),
    Column(
        'scope',
        VersionScopeJSON,
        nullable=False,
        default=VersionScope,
        server_default='{}',
    ),
)


def start_mappers() -> None:
    '''装配映射。重复调用安全：已装配时直接返回。'''
    if mapper_registry.mappers:
        return
    mapper_registry.map_imperatively(User, users)
    mapper_registry.map_imperatively(Project, projects)
    mapper_registry.map_imperatively(ProjectMember, project_members)
    mapper_registry.map_imperatively(ProjectVersion, project_versions)


def upgrade_schema(engine: Engine) -> None:
    '''给旧版 project_versions 表补上 scope 列；重复执行安全。'''
    inspector = inspect(engine)
    if 'project_versions' not in set(inspector.get_table_names()):
        return
    columns = {
        column['name']
        for column in inspector.get_columns('project_versions')
    }
    if 'scope' in columns:
        return
    with engine.begin() as connection:
        connection.execute(
            text(
                "ALTER TABLE project_versions ADD COLUMN scope "
                "TEXT NOT NULL DEFAULT '{}'"
            )
        )


def stop_mappers() -> None:
    clear_mappers()
