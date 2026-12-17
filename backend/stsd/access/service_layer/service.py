'''Access 服务层统一门面。

实现按子职责拆在 ``users``、``projects``、``environments``、``documents``
与 ``common`` 中；本模块保留原有导入路径，外部调用方不需要感知拆分。
'''

from __future__ import annotations

from stsd.access.service_layer.documents import (
    add_project_version,
    add_project_version_document,
    get_project_version,
    get_project_version_document,
    list_project_version_documents,
    list_project_versions,
    remove_project_version_document,
    replace_project_version_docs,
    update_project_version_document,
    update_project_version_scope,
)
from stsd.access.service_layer.environments import (
    add_project_environment,
    get_project_config_raw,
    list_project_environments,
    remove_project_environment,
    update_project_environment,
)
from stsd.access.service_layer.projects import (
    add_user_to_project,
    create_project,
    delete_project,
    get_project,
    get_project_members,
    remove_user_from_project,
    update_project,
)
from stsd.access.service_layer.users import (
    authenticate_user,
    create_user,
    get_user,
    get_user_projects,
)

__all__ = [
    'add_project_environment',
    'add_project_version',
    'add_project_version_document',
    'add_user_to_project',
    'authenticate_user',
    'create_project',
    'create_user',
    'delete_project',
    'get_project',
    'get_project_config_raw',
    'get_project_members',
    'get_project_version',
    'get_project_version_document',
    'get_user',
    'get_user_projects',
    'list_project_environments',
    'list_project_version_documents',
    'list_project_versions',
    'remove_project_environment',
    'remove_project_version_document',
    'remove_user_from_project',
    'replace_project_version_docs',
    'update_project',
    'update_project_environment',
    'update_project_version_document',
    'update_project_version_scope',
]
