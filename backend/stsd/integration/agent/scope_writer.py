'''Agent 版本范围写端口的 Access 适配。'''

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from stsd.access import (
    AccessApp,
    AccessError,
    UpdateProjectVersionScope,
    VersionScope,
)
from stsd.agent.errors import ToolFailure
from stsd.agent.ports import ScopeWriter


class AccessScopeWriter(ScopeWriter):
    '''用 Access 的版本范围写接口实现 ``ScopeWriter``。'''

    def __init__(self, access: AccessApp) -> None:
        self._access = access

    def update_version_scope(
        self,
        actor_id: str,
        project_id: str,
        proj_ver: str,
        *,
        summary: str,
        in_scope: Sequence[Mapping[str, Any]],
        exclusions: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        try:
            scope = VersionScope.from_dict(
                {
                    'summary': summary,
                    'in_scope': list(in_scope),
                    'exclusions': list(exclusions),
                }
            )
            view = self._access.update_project_version_scope(
                UpdateProjectVersionScope(
                    actor_id=actor_id,
                    project_id=project_id,
                    proj_ver=proj_ver,
                    scope=scope,
                )
            )
        except AccessError as exc:
            raise ToolFailure(exc.code, exc.message) from exc
        return {
            'project_id': view.project_id,
            'proj_ver': view.proj_ver,
            'scope': {
                'summary': view.scope.summary,
                'in_scope': [
                    {
                        'kind': item.kind,
                        'ref': item.ref,
                        'title': item.title,
                        'note': item.note,
                    }
                    for item in view.scope.in_scope
                ],
                'exclusions': [
                    {
                        'target': item.target,
                        'reason': item.reason,
                    }
                    for item in view.scope.exclusions
                ],
            },
        }
