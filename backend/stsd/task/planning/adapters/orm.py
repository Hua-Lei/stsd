"""SQLAlchemy 映射：tasks / task_items。

一个任务一行；条目只保存 ``(seq, testpoint_id, revision_ver)``。任务锁定
后的不可变性和条目顺序由领域对象保证，表结构只保存事实。
"""

from __future__ import annotations

import json

from sqlalchemy import (
    Column,
    Connection,
    Engine,
    Enum,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    TypeDecorator,
    UniqueConstraint,
    delete,
    inspect,
    select,
    text,
)
from sqlalchemy.orm import registry, relationship

from ...orm_common import UTCDateTime, enum_values
from ..domain.model import Status, Task, TaskItem

metadata = MetaData()
mapper_registry = registry(metadata=metadata)


class JSONObject(TypeDecorator):
    """可空 JSON 对象列：用于环境快照等结构。"""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return json.dumps(value, ensure_ascii=False, sort_keys=True)

    def process_result_value(self, value, dialect):
        return None if value is None else json.loads(value)

tasks = Table(
    "tasks",
    metadata,
    Column("task_id", String, primary_key=True),
    Column("project_id", String, nullable=False, index=True),
    Column("project_version", String, nullable=False),
    Column("title", String),
    Column(
        "status",
        Enum(
            Status,
            values_callable=enum_values,
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
            name="task_status",
        ),
        nullable=False,
    ),
    Column("rev", Integer, nullable=False, default=0),
    Column("env_id", String),
    Column("config_snapshot", JSONObject),
    Column("source_task_id", String),
    Column("source_run_id", String),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

task_items = Table(
    "task_items",
    metadata,
    Column(
        "task_id",
        String,
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("testpoint_id", String, primary_key=True),
    Column("revision_ver", Integer, nullable=False),
    Column("name", String, nullable=False, default=""),
    Column("seq", Integer, nullable=False),
    UniqueConstraint("task_id", "seq", name="uq_task_items_seq"),
)


def start_mappers() -> None:
    """装配映射。重复调用安全：已装配时直接返回。"""

    if mapper_registry.mappers:
        return
    mapper_registry.map_imperatively(TaskItem, task_items)
    mapper_registry.map_imperatively(
        Task,
        tasks,
        properties={
            "items": relationship(
                TaskItem,
                order_by=task_items.c.seq,
                cascade="all, delete-orphan",
                lazy="selectin",
            ),
        },
    )


def upgrade_schema(engine: Engine) -> None:
    """给旧版 tasks 表补上环境选择与快照列；重复执行安全。"""

    inspector = inspect(engine)
    if "tasks" not in set(inspector.get_table_names()):
        return
    columns = {column["name"] for column in inspector.get_columns("tasks")}
    statements: list[str] = []
    if "env_id" not in columns:
        statements.append("ALTER TABLE tasks ADD COLUMN env_id VARCHAR")
    if "config_snapshot" not in columns:
        statements.append(
            "ALTER TABLE tasks ADD COLUMN config_snapshot TEXT"
        )
    if "source_task_id" not in columns:
        statements.append(
            "ALTER TABLE tasks ADD COLUMN source_task_id VARCHAR"
        )
    if "source_run_id" not in columns:
        statements.append(
            "ALTER TABLE tasks ADD COLUMN source_run_id VARCHAR"
        )
    if not statements:
        return
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


def list_project_task_ids(
    connection: Connection, project_id: str
) -> list[str]:
    '''列出项目在任务规划模块中的任务 id；不自行提交事务。'''

    return list(
        connection.scalars(
            select(tasks.c.task_id).where(
                tasks.c.project_id == project_id
            )
        )
    )


def purge_project(connection: Connection, project_id: str) -> None:
    '''清理项目在本模块下的任务项与任务；不自行提交事务。'''

    task_ids = list_project_task_ids(connection, project_id)
    if task_ids:
        connection.execute(
            delete(task_items).where(task_items.c.task_id.in_(task_ids))
        )
        connection.execute(
            delete(tasks).where(tasks.c.task_id.in_(task_ids))
        )
