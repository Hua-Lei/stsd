'''Agent 项目上下文端口的 Access 适配。

Access 报项目或版本不存在时，这里折叠为"读不到"，由 Agent 判定引用不存在；
映射只保留 Agent 记录需要的字段。
'''

from __future__ import annotations

from stsd.access import (
    AccessApp,
    AccessError,
    DocumentView,
    GetProject,
    GetProjectVersion,
    ListProjectVersions,
    ProjectView,
)
from stsd.agent.ports import ProjectContextReader
from stsd.agent.records import ProjectDocument, ProjectInfo


class AccessProjectContextReader(ProjectContextReader):
    '''用 Access 的读接口实现 ``ProjectContextReader``。'''

    def __init__(self, access: AccessApp) -> None:
        self._access = access

    def get_project(self, project_id: str) -> ProjectInfo | None:
        try:
            project = self._access.get_project(
                GetProject(project_id=project_id)
            )
        except AccessError:
            return None
        return _project_info(project)

    def list_versions(self, project_id: str) -> tuple[str, ...]:
        try:
            versions = self._access.list_project_versions(
                ListProjectVersions(project_id=project_id)
            )
        except AccessError:
            return ()
        return tuple(versions)

    def get_version_docs(
        self, project_id: str, proj_ver: str
    ) -> tuple[ProjectDocument, ...] | None:
        try:
            version = self._access.get_project_version(
                GetProjectVersion(project_id=project_id, proj_ver=proj_ver)
            )
        except AccessError:
            return None
        return tuple(_project_document(doc) for doc in version.docs)


def _project_info(project: ProjectView) -> ProjectInfo:
    return ProjectInfo(project_id=project.project_id, name=project.name)


def _project_document(document: DocumentView) -> ProjectDocument:
    return ProjectDocument(kind=document.kind, text=document.text)
