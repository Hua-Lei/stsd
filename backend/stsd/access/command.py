'''Access 服务层的命令与查询对象。

所有写操作使用 ``...Command`` 语义的命令类；读接口也使用同类请求对象。
Access 没有外部端口，服务函数形状是 ``(uow, command)``。字段只放调用方
必须提供的数据，不放仓储、会话等基础设施对象。
'''

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from stsd.access.domain.model import (
    Document,
    DocumentKind,
    UserInfo,
    VersionScope,
)


# ---------------------------------------------------------------------------
# 写命令
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CreateUser:
    actor_id: str
    user_info: UserInfo


@dataclass(frozen=True)
class CreateProject:
    actor_id: str
    project_name: str
    web_config: Mapping[str, Any]


@dataclass(frozen=True)
class AddProjectVersion:
    actor_id: str
    project_id: str
    proj_ver: str
    docs: Sequence[Document]
    scope: VersionScope | None = None


@dataclass(frozen=True)
class UpdateProjectVersionScope:
    '''更新项目版本的本轮测试范围与排除项。'''

    actor_id: str
    project_id: str
    proj_ver: str
    scope: VersionScope


@dataclass(frozen=True)
class ReplaceProjectVersionDocs:
    '''整体替换版本下的文档列表。'''

    actor_id: str
    project_id: str
    proj_ver: str
    docs: Sequence[Document]


@dataclass(frozen=True)
class AddProjectVersionDocument:
    '''向版本追加一份新文档。'''

    actor_id: str
    project_id: str
    proj_ver: str
    kind: DocumentKind
    text: str
    name: str = ''


@dataclass(frozen=True)
class UpdateProjectVersionDocument:
    '''按 doc_id 更新一份文档的内容与/或名称。'''

    actor_id: str
    project_id: str
    proj_ver: str
    doc_id: str
    text: str
    name: str | None = None


@dataclass(frozen=True)
class RemoveProjectVersionDocument:
    '''按 doc_id 删除单份文档；不存在时按幂等处理。'''

    actor_id: str
    project_id: str
    proj_ver: str
    doc_id: str


@dataclass(frozen=True)
class DeleteProject:
    actor_id: str
    project_id: str


@dataclass(frozen=True)
class AddProjectEnvironment:
    '''新增一条环境配置；仍然保存在项目的 ``web_config`` 里。'''

    actor_id: str
    project_id: str
    environment: Mapping[str, Any]


@dataclass(frozen=True)
class UpdateProjectEnvironment:
    '''按 ``env_id`` 整体替换一条环境配置的非敏感字段。'''

    actor_id: str
    project_id: str
    env_id: str
    environment: Mapping[str, Any]


@dataclass(frozen=True)
class RemoveProjectEnvironment:
    actor_id: str
    project_id: str
    env_id: str


@dataclass(frozen=True)
class UpdateProject:
    actor_id: str
    project_id: str
    project_name: str | None = None
    web_config: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class AddUserToProject:
    actor_id: str
    project_id: str
    target_user_id: str


@dataclass(frozen=True)
class RemoveUserFromProject:
    actor_id: str
    project_id: str
    target_user_id: str


@dataclass(frozen=True)
class AuthenticateUser:
    email: str
    password: str = field(repr=False)


# ---------------------------------------------------------------------------
# 读请求
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GetUser:
    user_id: str


@dataclass(frozen=True)
class GetUserProjects:
    user_id: str


@dataclass(frozen=True)
class GetProject:
    project_id: str


@dataclass(frozen=True)
class GetProjectMembers:
    project_id: str


@dataclass(frozen=True)
class ListProjectVersions:
    project_id: str


@dataclass(frozen=True)
class GetProjectVersion:
    project_id: str
    proj_ver: str


@dataclass(frozen=True)
class ListProjectVersionDocuments:
    '''列出版本下所有文档的摘要（不含正文）。'''

    project_id: str
    proj_ver: str


@dataclass(frozen=True)
class GetProjectVersionDocument:
    '''按 doc_id 读取版本下的一份文档。'''

    project_id: str
    proj_ver: str
    doc_id: str


@dataclass(frozen=True)
class ListProjectEnvironments:
    '''列出项目的环境配置（对外读模型，敏感值已脱敏）。'''

    project_id: str


@dataclass(frozen=True)
class GetProjectConfigRaw:
    '''内部读端口：返回项目 ``web_config`` 的明文副本，不挂 HTTP 路由。'''

    project_id: str
