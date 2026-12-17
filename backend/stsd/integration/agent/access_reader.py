'''Agent 项目上下文端口的 Access 适配。

Access 报项目或版本不存在时，这里折叠为"读不到"，由 Agent 判定引用不存在；
单文档读取额外区分"版本不存在""doc_id 不存在"与"读到文档"，供工具给出
不同错误。映射只保留 Agent 记录需要的字段。
'''

from __future__ import annotations

from stsd.access import (
    AccessApp,
    AccessError,
    DocumentNotFound,
    DocumentSummaryView,
    DocumentView,
    GetProject,
    GetProjectVersion,
    GetProjectVersionDocument,
    ListProjectVersionDocuments,
    ListProjectVersions,
    ProjectNotFound,
    ProjectVersionNotFound,
    ProjectView,
)
from stsd.agent.ports import ProjectContextReader
from stsd.agent.records import (
    DocumentLookupResult,
    ExclusionItemRecord,
    ProjectDocument,
    ProjectDocumentSummary,
    ProjectInfo,
    ScopeItemRecord,
    VersionScopeRecord,
)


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

    def list_version_docs(
        self, project_id: str, proj_ver: str
    ) -> tuple[ProjectDocumentSummary, ...] | None:
        try:
            documents = self._access.list_project_version_documents(
                ListProjectVersionDocuments(
                    project_id=project_id, proj_ver=proj_ver
                )
            )
        except AccessError:
            return None
        return tuple(_project_document_summary(doc) for doc in documents)

    def get_version_doc(
        self, project_id: str, proj_ver: str, doc_id: str
    ) -> DocumentLookupResult:
        try:
            document = self._access.get_project_version_document(
                GetProjectVersionDocument(
                    project_id=project_id, proj_ver=proj_ver, doc_id=doc_id
                )
            )
        except (ProjectNotFound, ProjectVersionNotFound):
            return DocumentLookupResult(version_exists=False)
        except DocumentNotFound:
            return DocumentLookupResult(version_exists=True)
        return DocumentLookupResult(
            version_exists=True, document=_project_document(document)
        )

    def get_version_scope(
        self, project_id: str, proj_ver: str
    ) -> VersionScopeRecord | None:
        try:
            version = self._access.get_project_version(
                GetProjectVersion(project_id=project_id, proj_ver=proj_ver)
            )
        except AccessError:
            return None
        scope = getattr(version, 'scope', None)
        if scope is None:
            return VersionScopeRecord()
        return VersionScopeRecord(
            summary=scope.summary,
            in_scope=tuple(
                ScopeItemRecord(
                    kind=item.kind,
                    ref=item.ref,
                    title=item.title,
                    note=item.note,
                )
                for item in scope.in_scope
            ),
            exclusions=tuple(
                ExclusionItemRecord(
                    target=item.target,
                    reason=item.reason,
                )
                for item in scope.exclusions
            ),
        )


def _project_info(project: ProjectView) -> ProjectInfo:
    return ProjectInfo(project_id=project.project_id, name=project.name)


def _project_document(document: DocumentView) -> ProjectDocument:
    return ProjectDocument(
        doc_id=document.doc_id,
        name=document.name,
        kind=document.kind,
        text=document.text,
    )


def _project_document_summary(
    document: DocumentSummaryView,
) -> ProjectDocumentSummary:
    return ProjectDocumentSummary(
        doc_id=document.doc_id,
        name=document.name,
        kind=document.kind,
        char_count=document.char_count,
    )
