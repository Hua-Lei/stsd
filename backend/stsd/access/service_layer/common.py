'''Access 服务层的公共辅助与读模型投影。'''

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from stsd.access.domain.errors import (
    DocumentNotFound,
    InvalidArgument,
    ProjectNotFound,
    ProjectVersionNotFound,
)
from stsd.access.domain.model import (
    DOCUMENT_KINDS,
    REQUIREMENTS_MAX_CHARS,
    Document,
    Project,
    ProjectMember,
    ProjectVersion,
    User,
    VersionScope,
)
from stsd.access.service_layer.unit_of_work import AbstractUnitOfWork
from stsd.access.service_layer.views import (
    DocumentSummaryView,
    DocumentView,
    ExclusionItemView,
    ProjectMemberView,
    ProjectVersionView,
    ProjectView,
    ScopeItemView,
    UserView,
    VersionScopeView,
)
from stsd.shared.env_config import (
    InvalidEnvironmentConfig,
    ProjectEnvironments,
)
from stsd.shared.openapi import InvalidOpenAPISpec, validate_openapi_text


def _require_actor(actor_id: str) -> None:
    if not isinstance(actor_id, str) or not actor_id.strip():
        raise InvalidArgument('actor_id must not be empty')


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidArgument(f'{field} must not be empty')
    return value.strip()


def _require_project(uow: AbstractUnitOfWork, project_id: str) -> Project:
    project = uow.access.get_project(project_id)
    if project is None:
        raise ProjectNotFound(project_id)
    return project


def _require_version(
    uow: AbstractUnitOfWork, project_id: str, proj_ver: str
) -> ProjectVersion:
    _require_project(uow, project_id)
    version = uow.access.get_project_version(project_id, proj_ver)
    if version is None:
        raise ProjectVersionNotFound(project_id, proj_ver)
    return version


def _normalize_web_config(web_config: Mapping[str, Any]) -> dict[str, Any]:
    '''确保配置是 JSON 对象，并做一次深拷贝。'''
    if not isinstance(web_config, Mapping):
        raise InvalidArgument('web_config must be a mapping')
    try:
        normalized = json.loads(
            json.dumps(dict(web_config), ensure_ascii=False)
        )
    except (TypeError, ValueError) as exc:
        raise InvalidArgument('web_config must be JSON serializable') from exc
    if not isinstance(normalized, dict):
        raise InvalidArgument('web_config must serialize to a JSON object')
    return normalized


def parse_project_environments(
    raw: object, *, require_environments: bool = False
) -> ProjectEnvironments:
    '''把外部配置解析为值对象；校验失败统一映射为 InvalidArgument。'''
    if require_environments and (
        not isinstance(raw, Mapping) or 'environments' not in raw
    ):
        raise InvalidArgument(
            "web_config must be multi-environment format with an "
            "'environments' list"
        )
    try:
        return ProjectEnvironments.from_dict(raw)
    except InvalidEnvironmentConfig as exc:
        raise InvalidArgument(str(exc)) from exc


def merge_project_environments(
    incoming: ProjectEnvironments, old: ProjectEnvironments
) -> ProjectEnvironments:
    '''合并被脱敏占位符标记的旧密钥；校验失败映射为 InvalidArgument。'''
    try:
        return incoming.merge_secrets(old)
    except InvalidEnvironmentConfig as exc:
        raise InvalidArgument(str(exc)) from exc


def _validate_document_for_write(document: Document) -> None:
    '''写命令入口的文档校验：长度上限与 OpenAPI 骨架。'''
    if document.kind == 'requirements' and len(document.text) > (
        REQUIREMENTS_MAX_CHARS
    ):
        raise InvalidArgument(
            'requirements document exceeds maximum length of '
            f'{REQUIREMENTS_MAX_CHARS} characters'
        )
    if document.kind == 'openapi':
        try:
            validate_openapi_text(document.text)
        except InvalidOpenAPISpec as exc:
            raise InvalidArgument(f'invalid openapi document: {exc}') from exc


def _ensure_unique_doc_ids(documents: Sequence[Document]) -> None:
    seen: set[str] = set()
    for document in documents:
        if document.doc_id in seen:
            raise InvalidArgument(
                f'duplicate document doc_id {document.doc_id!r}'
            )
        seen.add(document.doc_id)


def _document_index(
    version: ProjectVersion, project_id: str, doc_id: str
) -> int:
    for index, document in enumerate(version.docs):
        if document.doc_id == doc_id:
            return index
    raise DocumentNotFound(project_id, version.proj_ver, doc_id)


def _require_document_kind(kind: str) -> None:
    if kind not in DOCUMENT_KINDS:
        raise InvalidArgument(
            f'document kind must be one of {DOCUMENT_KINDS}'
        )


def _normalize_docs(docs: Sequence[Document]) -> tuple[Document, ...]:
    if isinstance(docs, (str, bytes)) or not isinstance(docs, Sequence):
        raise InvalidArgument('docs must be a sequence of Document')
    normalized: list[Document] = []
    for doc in docs:
        if not isinstance(doc, Document):
            raise InvalidArgument('each document must be a Document')
        _validate_document_for_write(doc)
        normalized.append(doc)
    _ensure_unique_doc_ids(normalized)
    return tuple(normalized)


def _user_view(user: User) -> UserView:
    return UserView(user_id=user.user_id, name=user.name, email=user.email)


def _project_view(project: Project) -> ProjectView:
    return ProjectView(
        project_id=project.project_id,
        name=project.name,
        web_config=project.web_config.to_dict(),
        created_at=project.created_at,
    )


def _member_view(user: User, member: ProjectMember) -> ProjectMemberView:
    return ProjectMemberView(
        project_id=member.project_id,
        user_id=user.user_id,
        name=user.name,
        email=user.email,
        added_by=member.added_by,
        added_at=member.added_at,
    )


def _version_view(version: ProjectVersion) -> ProjectVersionView:
    return ProjectVersionView(
        project_id=version.project_id,
        proj_ver=version.proj_ver,
        docs=tuple(_document_view(doc) for doc in version.docs),
        created_at=version.created_at,
        scope=_scope_view(getattr(version, 'scope', None)),
    )


def _scope_view(scope: VersionScope | None) -> VersionScopeView:
    resolved = scope if isinstance(scope, VersionScope) else VersionScope()
    return VersionScopeView(
        summary=resolved.summary,
        in_scope=tuple(
            ScopeItemView(
                kind=item.kind,
                ref=item.ref,
                title=item.title,
                note=item.note,
            )
            for item in resolved.in_scope
        ),
        exclusions=tuple(
            ExclusionItemView(
                target=item.target,
                reason=item.reason,
            )
            for item in resolved.exclusions
        ),
    )


def _document_view(document: Document) -> DocumentView:
    return DocumentView(
        doc_id=document.doc_id,
        name=document.name,
        kind=document.kind,
        text=document.text,
    )


def _document_summary(document: Document) -> DocumentSummaryView:
    return DocumentSummaryView(
        doc_id=document.doc_id,
        name=document.name,
        kind=document.kind,
        char_count=len(document.text),
    )
