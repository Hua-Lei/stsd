"""项目版本、环境、文档与 OpenAPI 接口只读工具。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from stsd.agent.errors import ToolFailure
from stsd.agent.records import ProjectDocument
from stsd.shared.openapi import (
    InvalidOpenAPISpec,
    OpenAPIEndpointDetail,
    OpenAPIEndpointSummary,
    OpenAPIOverview,
    get_openapi_endpoint,
    summarize_openapi,
)

from .common import (
    ToolContext,
    ToolSpec,
    _optional_text,
    _parameters,
    _required_text,
    tool_result,
)


def tool_specs() -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name='list_project_versions',
            description=(
                '列出当前项目已注册的项目版本号，例如 ["v0.1", "v0.2"]。'
            ),
            parameters_schema=_parameters({}),
            requires_approval=False,
            execute=_list_project_versions,
        ),
        ToolSpec(
            name='list_project_environments',
            description=(
                '列出当前项目的环境配置（只读）：返回 default_env_id 与 '
                'environments 列表，每条包含 id、name、target_version、'
                'base_url、allow_trial、脱敏后的 variables / hooks，以及'
                '按角色名组织的脱敏 auth_profiles（含 kind、header_name 等）。'
                '执行时平台会为每个角色注入环境变量 '
                'STSD_AUTH_<ROLE>_HEADERS（JSON 请求头）与 '
                'STSD_AUTH_<ROLE>_TOKEN（原始 token/cookie 值），'
                '<ROLE> 为角色名大写，例如 admin -> ADMIN。'
                '敏感值只返回 {value: null, is_set, hint} 占位，不会返回'
                '明文。需要试跑时用其中的 id 作为 run_trial 的 env_id；'
                '编写 API 测试用例前先查看环境配置，复用已有角色鉴权；'
                '需要新增或修改环境/鉴权骨架时使用 upsert_project_environment '
                '提交审批。'
            ),
            parameters_schema=_parameters({}),
            requires_approval=False,
            execute=_list_project_environments,
        ),
        ToolSpec(
            name='list_version_docs',
            description=(
                '列出指定项目版本的文档目录（doc_id、name、kind、char_count），'
                '不含正文；先看目录再按 doc_id 取需要的文档。'
            ),
            parameters_schema=_parameters(
                {'proj_ver': {'type': 'string'}}, ('proj_ver',)
            ),
            requires_approval=False,
            execute=_list_version_docs,
        ),
        ToolSpec(
            name='get_version_scope',
            description=(
                '读取指定项目版本的本轮测试范围（summary、in_scope）与排除项'
                '（exclusions 及排除原因）。规划测试用例前应先核对范围，避免为'
                '排除项生成用例。'
            ),
            parameters_schema=_parameters(
                {'proj_ver': {'type': 'string'}}, ('proj_ver',)
            ),
            requires_approval=False,
            execute=_get_version_scope,
        ),
        ToolSpec(
            name='get_version_doc',
            description=(
                '按 doc_id 读取单份文档：需求等说明性文档返回完整原文；'
                'OpenAPI 文档只返回目录提示，请改用 list_openapi_endpoints '
                '与 get_openapi_endpoint 按接口查询。'
            ),
            parameters_schema=_parameters(
                {
                    'proj_ver': {'type': 'string'},
                    'doc_id': {'type': 'string'},
                },
                ('proj_ver', 'doc_id'),
            ),
            requires_approval=False,
            execute=_get_version_doc,
        ),
        ToolSpec(
            name='list_openapi_endpoints',
            description=(
                '浏览 OpenAPI 接口目录；指定 doc_id 时只查该文档，省略时聚合'
                '该版本全部 OpenAPI 文档。可按 tag 或关键字过滤。'
            ),
            parameters_schema=_parameters(
                {
                    'proj_ver': {'type': 'string'},
                    'doc_id': {
                        'type': ['string', 'null'],
                        'description': '可选；省略时聚合该版本全部 OpenAPI 文档。',
                    },
                    'tag': {
                        'type': ['string', 'null'],
                        'description': '可选，按接口 tag 精确过滤（忽略大小写）。',
                    },
                    'keyword': {
                        'type': ['string', 'null'],
                        'description': (
                            '可选，对 path、summary、operationId、description '
                            '做子串过滤（忽略大小写）。'
                        ),
                    },
                },
                ('proj_ver',),
            ),
            requires_approval=False,
            execute=_list_openapi_endpoints,
        ),
        ToolSpec(
            name='get_openapi_endpoint',
            description=(
                '读取单个接口的完整定义：合并后的参数、请求/响应体、鉴权要求'
                '与引用到的 Schema。省略 doc_id 时扫描该版本全部 OpenAPI 文档，'
                '多份文档命中同一接口会要求带 doc_id 重试。'
            ),
            parameters_schema=_parameters(
                {
                    'proj_ver': {'type': 'string'},
                    'method': {'type': 'string'},
                    'path': {'type': 'string'},
                    'doc_id': {
                        'type': ['string', 'null'],
                        'description': '可选；多份 OpenAPI 文档命中同一接口时必填。',
                    },
                },
                ('proj_ver', 'method', 'path'),
            ),
            requires_approval=False,
            execute=_get_openapi_endpoint,
        ),
    )


def _list_project_versions(
    context: ToolContext, _arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    return {
        'versions': list(context.projects.list_versions(context.project_id))
    }


def _list_project_environments(
    context: ToolContext, _arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    reader = context.environments
    if reader is None:
        raise ToolFailure(
            'TOOL_UNAVAILABLE',
            'list_project_environments is not available in this session',
        )
    return reader.list_environments(context.project_id)


def _list_version_docs(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    documents = context.projects.list_version_docs(
        context.project_id, proj_ver
    )
    if documents is None:
        raise ToolFailure(
            'PROJECT_VERSION_NOT_FOUND',
            f'project has no version {proj_ver!r}',
        )
    return {
        'proj_ver': proj_ver,
        'documents': [
            {
                'doc_id': document.doc_id,
                'name': document.name,
                'kind': document.kind,
                'char_count': document.char_count,
            }
            for document in documents
        ],
    }


def _get_version_scope(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    getter = getattr(context.projects, 'get_version_scope', None)
    if getter is None:
        return {
            'proj_ver': proj_ver,
            'summary': '',
            'in_scope': [],
            'exclusions': [],
        }
    scope = getter(context.project_id, proj_ver)
    if scope is None:
        raise ToolFailure(
            'PROJECT_VERSION_NOT_FOUND',
            f'project has no version {proj_ver!r}',
        )
    return {
        'proj_ver': proj_ver,
        'summary': scope.summary,
        'in_scope': [
            {
                'kind': item.kind,
                'ref': item.ref,
                'title': item.title,
                'note': item.note,
            }
            for item in scope.in_scope
        ],
        'exclusions': [
            {
                'target': item.target,
                'reason': item.reason,
            }
            for item in scope.exclusions
        ],
    }


def _get_version_doc(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    doc_id = _required_text(arguments, 'doc_id')
    document = _version_document(context, proj_ver, doc_id)
    if document.kind == 'openapi':
        return {
            'proj_ver': proj_ver,
            'doc_id': document.doc_id,
            'name': document.name,
            'kind': document.kind,
            'endpoint_count': _endpoint_count(document.text),
            'message': (
                '这是 OpenAPI 接口文档，不直接返回原文；请使用 '
                'list_openapi_endpoints 浏览/过滤接口，再用 '
                'get_openapi_endpoint 读取单个接口的完整定义。'
            ),
        }
    payload: dict[str, Any] = {
        'proj_ver': proj_ver,
        'doc_id': document.doc_id,
        'name': document.name,
        'kind': document.kind,
        'text': document.text,
    }
    if len(document.text) > context.settings.docs_char_limit:
        payload['truncated'] = True
    return payload


def _list_openapi_endpoints(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    doc_id = _optional_text(arguments, 'doc_id')
    tag = _optional_text(arguments, 'tag')
    keyword = _optional_text(arguments, 'keyword')
    if doc_id is not None:
        documents = (_openapi_document(context, proj_ver, doc_id),)
    else:
        documents = _openapi_documents(context, proj_ver)
    catalog: list[Mapping[str, Any]] = []
    endpoints: list[Mapping[str, Any]] = []
    parse_errors: list[str] = []
    for document in documents:
        try:
            overview = summarize_openapi(
                document.text, tag=tag, keyword=keyword
            )
        except InvalidOpenAPISpec as exc:
            parse_errors.append(f'{document.doc_id}: {exc}')
            continue
        catalog.append(_catalog_payload(document, overview))
        endpoints.extend(
            _endpoint_payload(document, endpoint)
            for endpoint in overview.endpoints
        )
    if not catalog:
        raise ToolFailure(
            'INVALID_OPENAPI',
            '; '.join(parse_errors) or 'no parsable openapi document',
        )
    return {
        'proj_ver': proj_ver,
        'total_endpoints': len(endpoints),
        'documents': catalog,
        'endpoints': endpoints,
    }


def _get_openapi_endpoint(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    method = _required_text(arguments, 'method')
    path = _required_text(arguments, 'path')
    doc_id = _optional_text(arguments, 'doc_id')
    if doc_id is not None:
        documents = (_openapi_document(context, proj_ver, doc_id),)
    else:
        documents = _openapi_documents(context, proj_ver)
    matches: list[tuple[ProjectDocument, OpenAPIEndpointDetail]] = []
    parse_errors: list[str] = []
    for document in documents:
        try:
            detail = get_openapi_endpoint(document.text, method, path)
        except InvalidOpenAPISpec as exc:
            parse_errors.append(f'{document.doc_id}: {exc}')
            continue
        if detail is not None:
            matches.append((document, detail))
    if not matches:
        if parse_errors and len(parse_errors) == len(documents):
            raise ToolFailure(
                'INVALID_OPENAPI',
                '; '.join(parse_errors),
            )
        raise ToolFailure(
            'ENDPOINT_NOT_FOUND',
            f'openapi documents have no endpoint {method.upper()} {path!r}',
        )
    if len(matches) > 1:
        candidates = ', '.join(
            f'{document.doc_id}（{document.name}）'
            for document, _detail in matches
        )
        raise ToolFailure(
            'AMBIGUOUS_ENDPOINT',
            f'{method.upper()} {path!r} exists in multiple openapi '
            f'documents: {candidates}; retry with doc_id',
        )
    document, detail = matches[0]
    payload: dict[str, Any] = {
        'proj_ver': proj_ver,
        'doc_id': document.doc_id,
        'doc_name': document.name,
        'method': detail.method,
        'path': detail.path,
        'servers': list(detail.servers),
        'operation': dict(detail.operation),
        'effective_security': [
            dict(item) for item in detail.effective_security
        ],
        'security_schemes': dict(detail.security_schemes),
        'schemas': dict(detail.schemas),
    }
    if len(tool_result(payload)) > context.settings.docs_char_limit:
        payload['truncated'] = True
    return payload


def _version_documents(
    context: ToolContext, proj_ver: str
) -> tuple[ProjectDocument, ...]:
    documents = context.projects.get_version_docs(
        context.project_id, proj_ver
    )
    if documents is None:
        raise ToolFailure(
            'PROJECT_VERSION_NOT_FOUND',
            f'project has no version {proj_ver!r}',
        )
    return documents


def _version_document(
    context: ToolContext, proj_ver: str, doc_id: str
) -> ProjectDocument:
    lookup = context.projects.get_version_doc(
        context.project_id, proj_ver, doc_id
    )
    if not lookup.version_exists:
        raise ToolFailure(
            'PROJECT_VERSION_NOT_FOUND',
            f'project has no version {proj_ver!r}',
        )
    if lookup.document is None:
        raise ToolFailure(
            'DOCUMENT_NOT_FOUND',
            f'project version {proj_ver!r} has no document {doc_id!r}',
        )
    return lookup.document


def _openapi_documents(
    context: ToolContext, proj_ver: str
) -> tuple[ProjectDocument, ...]:
    documents = tuple(
        document
        for document in _version_documents(context, proj_ver)
        if document.kind == 'openapi'
    )
    if not documents:
        raise ToolFailure(
            'OPENAPI_NOT_FOUND',
            f'project version {proj_ver!r} has no openapi document',
        )
    return documents


def _openapi_document(
    context: ToolContext, proj_ver: str, doc_id: str
) -> ProjectDocument:
    document = _version_document(context, proj_ver, doc_id)
    if document.kind != 'openapi':
        raise ToolFailure(
            'INVALID_ARGUMENT',
            f'document {doc_id!r} is not an openapi document',
        )
    return document


def _endpoint_count(text: str) -> int | None:
    try:
        return len(summarize_openapi(text).endpoints)
    except InvalidOpenAPISpec:
        return None


def _catalog_payload(
    document: ProjectDocument, overview: OpenAPIOverview
) -> Mapping[str, Any]:
    return {
        'doc_id': document.doc_id,
        'doc_name': document.name,
        'spec_version': overview.spec_version,
        'servers': list(overview.servers),
        'security_schemes': list(overview.security_schemes),
        'endpoint_count': len(overview.endpoints),
    }


def _endpoint_payload(
    document: ProjectDocument, endpoint: OpenAPIEndpointSummary
) -> Mapping[str, Any]:
    return {
        'doc_id': document.doc_id,
        'doc_name': document.name,
        'method': endpoint.method,
        'path': endpoint.path,
        'summary': endpoint.summary,
        'operation_id': endpoint.operation_id,
        'tags': list(endpoint.tags),
        'deprecated': endpoint.deprecated,
    }
