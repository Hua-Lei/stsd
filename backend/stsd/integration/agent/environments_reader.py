'''Agent 环境列表只读端口的 Access 适配。

只暴露脱敏后的环境读模型：敏感变量与请求头在 Access 读接口里已经变成
占位结构，这里只做字段搬运，不接触内部明文端口。
'''

from __future__ import annotations

from typing import Any

from stsd.access import AccessApp, AccessError, ListProjectEnvironments
from stsd.agent.errors import ToolFailure
from stsd.agent.ports import EnvironmentReader


class AccessEnvironmentReader(EnvironmentReader):
    '''用 Access 的脱敏环境列表接口实现 ``EnvironmentReader``。'''

    def __init__(self, access: AccessApp) -> None:
        self._access = access

    def list_environments(self, project_id: str) -> dict[str, Any]:
        try:
            view = self._access.list_project_environments(
                ListProjectEnvironments(project_id=project_id)
            )
        except AccessError as exc:
            raise ToolFailure(exc.code, exc.message) from exc
        return {
            'default_env_id': view.default_env_id,
            'environments': [
                {
                    'id': env.id,
                    'name': env.name,
                    'target_version': env.target_version,
                    'base_url': env.base_url,
                    'allow_trial': env.allow_trial,
                    'variables': dict(env.variables),
                    'hooks': dict(env.hooks),
                    'auth_profiles': dict(env.auth_profiles),
                }
                for env in view.environments
            ],
        }
