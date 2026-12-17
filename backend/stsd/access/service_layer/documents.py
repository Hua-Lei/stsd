'''Access 项目版本与文档用例。'''

from __future__ import annotations

from sqlalchemy.exc import IntegrityError

from stsd.access.command import (
    AddProjectVersion,
    AddProjectVersionDocument,
    GetProjectVersion,
    GetProjectVersionDocument,
    ListProjectVersionDocuments,
    ListProjectVersions,
    RemoveProjectVersionDocument,
    ReplaceProjectVersionDocs,
    UpdateProjectVersionDocument,
    UpdateProjectVersionScope,
)
from stsd.access.domain.errors import (
    DuplicateProjectVersion,
    ProjectVersionNotFound,
)
from stsd.access.domain.model import (
    Document,
    ProjectVersion,
    VersionScope,
    now_utc,
)
from stsd.access.service_layer.common import (
    _document_index,
    _document_summary,
    _document_view,
    _ensure_unique_doc_ids,
    _normalize_docs,
    _require_actor,
    _require_document_kind,
    _require_project,
    _require_text,
    _require_version,
    _validate_document_for_write,
    _version_view,
)
from stsd.access.service_layer.unit_of_work import AbstractUnitOfWork
from stsd.access.service_layer.views import (
    DocumentSummaryView,
    DocumentView,
    ProjectVersionView,
)


def add_project_version(
    uow: AbstractUnitOfWork, command: AddProjectVersion
) -> ProjectVersionView:
    '''AddProjectVersion：添加项目版本及其全部文档。'''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    normalized_docs = _normalize_docs(command.docs)
    scope = VersionScope.from_dict(command.scope)

    with uow:
        _require_project(uow, command.project_id)
        if uow.access.get_project_version(
            command.project_id, proj_ver
        ) is not None:
            raise DuplicateProjectVersion(command.project_id, proj_ver)

        version = ProjectVersion(
            project_id=command.project_id,
            proj_ver=proj_ver,
            docs=normalized_docs,
            created_by=command.actor_id,
            created_at=now_utc(),
            scope=scope,
        )
        try:
            uow.access.save(version)
            uow.commit()
        except IntegrityError as exc:
            raise DuplicateProjectVersion(
                command.project_id, proj_ver
            ) from exc
        return _version_view(version)


def replace_project_version_docs(
    uow: AbstractUnitOfWork,
    command: ReplaceProjectVersionDocs,
) -> ProjectVersionView:
    '''ReplaceProjectVersionDocs：整体替换版本下的文档列表。'''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    normalized_docs = _normalize_docs(command.docs)

    with uow:
        _require_project(uow, command.project_id)
        version = uow.access.get_project_version(
            command.project_id, proj_ver
        )
        if version is None:
            raise ProjectVersionNotFound(command.project_id, proj_ver)
        version.docs = normalized_docs
        uow.access.save(version)
        uow.commit()
        return _version_view(version)


def add_project_version_document(
    uow: AbstractUnitOfWork,
    command: AddProjectVersionDocument,
) -> ProjectVersionView:
    '''AddProjectVersionDocument：向版本追加一份新文档。'''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    _require_document_kind(command.kind)
    document = Document(
        kind=command.kind, text=command.text, name=command.name
    )
    _validate_document_for_write(document)

    with uow:
        version = _require_version(uow, command.project_id, proj_ver)
        _ensure_unique_doc_ids((*version.docs, document))
        version.docs = (*version.docs, document)
        uow.access.save(version)
        uow.commit()
        return _version_view(version)


def update_project_version_document(
    uow: AbstractUnitOfWork,
    command: UpdateProjectVersionDocument,
) -> ProjectVersionView:
    '''UpdateProjectVersionDocument：按 doc_id 替换单份文档。'''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    doc_id = _require_text(command.doc_id, 'doc_id')

    with uow:
        version = _require_version(uow, command.project_id, proj_ver)
        index = _document_index(version, command.project_id, doc_id)
        existing = version.docs[index]
        name = existing.name if command.name is None else command.name
        document = Document(
            kind=existing.kind,
            text=command.text,
            doc_id=doc_id,
            name=name,
        )
        _validate_document_for_write(document)
        version.docs = (
            *version.docs[:index],
            document,
            *version.docs[index + 1 :],
        )
        uow.access.save(version)
        uow.commit()
        return _version_view(version)


def remove_project_version_document(
    uow: AbstractUnitOfWork,
    command: RemoveProjectVersionDocument,
) -> ProjectVersionView:
    '''RemoveProjectVersionDocument：按 doc_id 删除单份文档。'''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    doc_id = _require_text(command.doc_id, 'doc_id')

    with uow:
        version = _require_version(uow, command.project_id, proj_ver)
        remaining = tuple(
            doc for doc in version.docs if doc.doc_id != doc_id
        )
        if len(remaining) == len(version.docs):
            return _version_view(version)
        version.docs = remaining
        uow.access.save(version)
        uow.commit()
        return _version_view(version)


def update_project_version_scope(
    uow: AbstractUnitOfWork,
    command: UpdateProjectVersionScope,
) -> ProjectVersionView:
    '''UpdateProjectVersionScope：更新项目版本的范围与排除项。'''
    _require_actor(command.actor_id)
    proj_ver = _require_text(command.proj_ver, 'proj_ver')
    scope = VersionScope.from_dict(command.scope)

    with uow:
        version = _require_version(uow, command.project_id, proj_ver)
        version.scope = scope
        uow.access.save(version)
        uow.commit()
        return _version_view(version)


def list_project_versions(
    uow: AbstractUnitOfWork, command: ListProjectVersions
) -> list[str]:
    '''list_project_versions：列出项目的全部版本，供界面选择。'''
    with uow:
        _require_project(uow, command.project_id)
        return uow.access.list_project_versions(command.project_id)


def get_project_version(
    uow: AbstractUnitOfWork, command: GetProjectVersion
) -> ProjectVersionView:
    '''get_project_version：返回版本及其全部文档，不存在时报不存在。'''
    with uow:
        _require_project(uow, command.project_id)
        version = uow.access.get_project_version(
            command.project_id, command.proj_ver
        )
        if version is None:
            raise ProjectVersionNotFound(command.project_id, command.proj_ver)
        return _version_view(version)


def list_project_version_documents(
    uow: AbstractUnitOfWork,
    query: ListProjectVersionDocuments,
) -> list[DocumentSummaryView]:
    '''list_project_version_documents：返回文档目录（不含正文）。'''
    with uow:
        version = _require_version(uow, query.project_id, query.proj_ver)
        return [_document_summary(doc) for doc in version.docs]


def get_project_version_document(
    uow: AbstractUnitOfWork,
    query: GetProjectVersionDocument,
) -> DocumentView:
    '''get_project_version_document：按 doc_id 读取单份文档。'''
    doc_id = _require_text(query.doc_id, 'doc_id')
    with uow:
        version = _require_version(uow, query.project_id, query.proj_ver)
        index = _document_index(version, query.project_id, doc_id)
        return _document_view(version.docs[index])
