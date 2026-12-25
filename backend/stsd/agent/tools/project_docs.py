"""项目版本、环境、文档与 OpenAPI 接口只读工具。"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
import difflib
import json
import re
from typing import Any

from stsd.agent.errors import ToolFailure
from stsd.agent.records import (
    ProjectDocument,
    RevisionDetail,
    SectionNode,
    VersionScopeRecord,
)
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
        ToolSpec(
            name='get_version_coverage',
            description=(
                '计算指定项目版本的需求与接口覆盖情况：对照本轮范围 '
                'in_scope / exclusions 与用例库中的已冻结/草稿测试点，返回覆盖率、'
                '未覆盖需求（uncovered_req_ids）、仅草稿覆盖需求、范围接口覆盖明细'
                '与未映射到本轮范围的测试点。'
            ),
            parameters_schema=_parameters(
                {'proj_ver': {'type': 'string'}}, ('proj_ver',)
            ),
            requires_approval=False,
            execute=_get_version_coverage,
        ),
        ToolSpec(
            name='diff_project_versions',
            description=(
                '对比两个项目版本（base_ver -> target_ver）的 OpenAPI 接口、'
                '需求/说明文档与本轮范围差异；默认同时扫描项目用例库，识别受影响'
                '需修订（to_revise）、需评审/废弃（to_deprecate_or_review）的既有'
                '测试点，以及尚无用例覆盖的新增条目（uncovered_new_items）。'
            ),
            parameters_schema=_parameters(
                {
                    'base_ver': {
                        'type': 'string',
                        'description': '基线版本号，例如 "v1.0"。',
                    },
                    'target_ver': {
                        'type': 'string',
                        'description': '目标版本号，例如 "v2.0"。',
                    },
                    'include_testpoint_impact': {
                        'type': ['boolean', 'null'],
                        'description': '是否分析对现有用例库测试点的影响，默认 true。',
                    },
                },
                ('base_ver', 'target_ver'),
            ),
            requires_approval=False,
            execute=_diff_project_versions,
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


# ---------------------------------------------------------------------------
# 需求覆盖与版本差异影响分析
# ---------------------------------------------------------------------------
_DIFF_LINES_LIMIT = 60
_DIFF_CHARS_LIMIT = 2500
_UNMAPPED_LIMIT = 50
_ENDPOINT_REF_RE = re.compile(
    r'^(?:(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|TRACE)\s+)?(/[^\s?#]*)',
    re.IGNORECASE,
)


def _get_version_coverage(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    proj_ver = _required_text(arguments, 'proj_ver')
    getter = getattr(context.projects, 'get_version_scope', None)
    if getter is None:
        raise ToolFailure(
            'TOOL_UNAVAILABLE',
            'version scope lookup is not available in this session',
        )
    scope = getter(context.project_id, proj_ver)
    if scope is None:
        raise ToolFailure(
            'PROJECT_VERSION_NOT_FOUND',
            f'project has no version {proj_ver!r}',
        )

    nodes = _collect_project_testpoints(context)
    frozen_by_req: dict[str, list[dict[str, Any]]] = {}
    frozen_req_seen: dict[str, set[str]] = {}
    draft_by_req: dict[str, list[dict[str, Any]]] = {}
    draft_req_seen: dict[str, set[str]] = {}
    frozen_by_ep: dict[str, list[dict[str, Any]]] = {}
    frozen_ep_seen: dict[str, set[str]] = {}
    draft_by_ep: dict[str, list[dict[str, Any]]] = {}
    draft_ep_seen: dict[str, set[str]] = {}
    tp_refs: list[tuple[SectionNode, set[str], set[tuple[str | None, str]]]] = []
    frozen_tp_count = 0

    for node in nodes:
        node_req_keys: set[str] = set()
        node_ep_keys: set[tuple[str | None, str]] = set()
        if node.latest_frozen_revision_ver is not None:
            frozen_tp_count += 1
            detail = context.library.get_testpoint_detail(
                context.project_id,
                node.node_id,
                node.latest_frozen_revision_ver,
            )
            if detail is not None:
                _index_revision_coverage(
                    detail,
                    frozen_by_req,
                    frozen_req_seen,
                    frozen_by_ep,
                    frozen_ep_seen,
                    node_req_keys,
                    node_ep_keys,
                )
        if (
            node.latest_revision_status == 'draft'
            and node.latest_revision_ver is not None
        ):
            detail = context.library.get_testpoint_detail(
                context.project_id,
                node.node_id,
                node.latest_revision_ver,
            )
            if detail is not None:
                _index_revision_coverage(
                    detail,
                    draft_by_req,
                    draft_req_seen,
                    draft_by_ep,
                    draft_ep_seen,
                    node_req_keys,
                    node_ep_keys,
                )
        tp_refs.append((node, node_req_keys, node_ep_keys))

    req_items: list[dict[str, Any]] = []
    uncovered_req_ids: list[str] = []
    draft_only_req_ids: list[str] = []
    in_scope_req_keys: set[str] = set()
    in_scope_ep_refs: list[tuple[str | None, str]] = []
    ep_items: list[dict[str, Any]] = []

    for item in scope.in_scope:
        if item.kind == 'requirement':
            key = item.ref.strip().upper()
            in_scope_req_keys.add(key)
            frozen_cases = frozen_by_req.get(key, [])
            draft_cases = draft_by_req.get(key, [])
            covered = bool(frozen_cases)
            if not covered:
                uncovered_req_ids.append(item.ref)
                if draft_cases:
                    draft_only_req_ids.append(item.ref)
            req_items.append(
                {
                    'req_id': item.ref,
                    'title': item.title,
                    'note': item.note,
                    'covered': covered,
                    'frozen_cases': frozen_cases,
                    'draft_cases': draft_cases,
                }
            )
        elif item.kind == 'endpoint':
            ep_ref = _normalize_endpoint_ref(item.ref)
            if ep_ref is not None:
                in_scope_ep_refs.append(ep_ref)
            frozen_cases = _lookup_endpoint_cases(item.ref, frozen_by_ep)
            draft_cases = _lookup_endpoint_cases(item.ref, draft_by_ep)
            ep_items.append(
                {
                    'ref': item.ref,
                    'title': item.title,
                    'note': item.note,
                    'covered': bool(frozen_cases),
                    'frozen_cases': frozen_cases,
                    'draft_cases': draft_cases,
                }
            )

    total_count = len(req_items)
    covered_count = sum(1 for item in req_items if item['covered'])
    coverage_rate = (
        round(covered_count / total_count, 4) if total_count > 0 else None
    )

    unmapped: list[dict[str, Any]] = []
    for node, node_req_keys, node_ep_keys in tp_refs:
        if node_req_keys & in_scope_req_keys:
            continue
        if any(
            _endpoint_ref_matches(ep_a, ep_b)
            for ep_a in node_ep_keys
            for ep_b in in_scope_ep_refs
        ):
            continue
        unmapped.append(
            {
                'testpoint_id': node.node_id,
                'name': node.name,
                'latest_revision_ver': node.latest_revision_ver,
                'latest_revision_status': node.latest_revision_status,
                'latest_frozen_revision_ver': node.latest_frozen_revision_ver,
            }
        )

    return {
        'proj_ver': proj_ver,
        'summary': scope.summary,
        'covered_count': covered_count,
        'total_count': total_count,
        'coverage_rate': coverage_rate,
        'items': req_items,
        'uncovered_req_ids': uncovered_req_ids,
        'draft_only_req_ids': draft_only_req_ids,
        'in_scope_endpoints': ep_items,
        'exclusions': [
            {'target': item.target, 'reason': item.reason}
            for item in scope.exclusions
        ],
        'frozen_testpoint_count': frozen_tp_count,
        'total_testpoint_count': len(nodes),
        'unmapped_testpoint_count': len(unmapped),
        'unmapped_testpoints': unmapped[:_UNMAPPED_LIMIT],
    }


def _diff_project_versions(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    base_ver = _required_text(arguments, 'base_ver')
    target_ver = _required_text(arguments, 'target_ver')
    if base_ver == target_ver:
        raise ToolFailure(
            'INVALID_ARGUMENT', 'base_ver and target_ver must be different'
        )
    include_impact_raw = arguments.get('include_testpoint_impact')
    include_impact = True if include_impact_raw is None else include_impact_raw
    if not isinstance(include_impact, bool):
        raise ToolFailure(
            'INVALID_ARGUMENT',
            'include_testpoint_impact must be a boolean or null',
        )

    base_docs = _version_documents(context, base_ver)
    target_docs = _version_documents(context, target_ver)
    scope_getter = getattr(context.projects, 'get_version_scope', None)
    base_scope = (
        scope_getter(context.project_id, base_ver)
        if scope_getter is not None
        else VersionScopeRecord()
    ) or VersionScopeRecord()
    target_scope = (
        scope_getter(context.project_id, target_ver)
        if scope_getter is not None
        else VersionScopeRecord()
    ) or VersionScopeRecord()

    scope_diff = _diff_scopes(base_scope, target_scope)
    openapi_diff = _diff_openapi_docs(base_docs, target_docs)
    document_diff = _diff_non_openapi_docs(base_docs, target_docs)

    impact: dict[str, Any] | None = None
    if include_impact:
        impact = _analyze_testpoint_impact(
            context, scope_diff, openapi_diff
        )

    payload: dict[str, Any] = {
        'base_ver': base_ver,
        'target_ver': target_ver,
        'scope_diff': scope_diff,
        'openapi_diff': openapi_diff,
        'document_diff': document_diff,
        'summary': {
            'added_endpoints': len(openapi_diff['added']),
            'removed_endpoints': len(openapi_diff['removed']),
            'changed_endpoints': len(openapi_diff['changed']),
            'added_docs': len(document_diff['added']),
            'removed_docs': len(document_diff['removed']),
            'modified_docs': len(document_diff['modified']),
            'to_revise_count': len(impact['to_revise']) if impact else 0,
            'to_deprecate_count': (
                len(impact['to_deprecate_or_review']) if impact else 0
            ),
            'uncovered_new_count': (
                len(impact['uncovered_new_items']) if impact else 0
            ),
        },
    }
    if impact is not None:
        payload['impact'] = impact

    char_limit = context.settings.docs_char_limit
    if len(tool_result(payload)) > char_limit:
        for doc_item in payload['document_diff']['modified']:
            if len(doc_item.get('diff_excerpt', '')) > 600:
                doc_item['diff_excerpt'] = doc_item['diff_excerpt'][:600]
                doc_item['truncated'] = True
        payload['truncated'] = True
    return payload


def _collect_project_testpoints(context: ToolContext) -> list[SectionNode]:
    queue: deque[str | None] = deque([None])
    seen_sections: set[str | None] = {None}
    testpoints: list[SectionNode] = []
    while queue:
        section_id = queue.popleft()
        nodes = context.library.get_section_tree(
            context.project_id, section_id
        )
        if not nodes:
            continue
        for node in nodes:
            if node.node_type == 'section':
                if node.node_id not in seen_sections:
                    seen_sections.add(node.node_id)
                    queue.append(node.node_id)
            else:
                testpoints.append(node)
    return testpoints


def _index_revision_coverage(
    detail: RevisionDetail,
    by_req: dict[str, list[dict[str, Any]]],
    req_seen: dict[str, set[str]],
    by_ep: dict[str, list[dict[str, Any]]],
    ep_seen: dict[str, set[str]],
    node_req_keys: set[str],
    node_ep_keys: set[tuple[str | None, str]],
) -> None:
    case_ref = {
        'testpoint_id': detail.testpoint_id,
        'name': detail.name,
        'revision_ver': detail.revision_ver,
        'proj_ver': detail.proj_ver,
    }
    for req in detail.requirements:
        req_id = req.get('req_id')
        if not isinstance(req_id, str) or not req_id.strip():
            continue
        key = req_id.strip().upper()
        node_req_keys.add(key)
        seen = req_seen.setdefault(key, set())
        if detail.testpoint_id not in seen:
            seen.add(detail.testpoint_id)
            by_req.setdefault(key, []).append(case_ref)

    endpoint_text = (
        detail.spec.get('endpoint')
        if isinstance(detail.spec, Mapping)
        else None
    )
    ep_ref = _normalize_endpoint_ref(endpoint_text)
    if ep_ref is not None:
        node_ep_keys.add(ep_ref)
        canonical = _format_endpoint_key(ep_ref)
        seen = ep_seen.setdefault(canonical, set())
        if detail.testpoint_id not in seen:
            seen.add(detail.testpoint_id)
            by_ep.setdefault(canonical, []).append(case_ref)


def _normalize_endpoint_ref(text: object) -> tuple[str | None, str] | None:
    if not isinstance(text, str):
        return None
    stripped = text.strip()
    if not stripped:
        return None
    match = _ENDPOINT_REF_RE.match(stripped)
    if not match:
        return None
    method = match.group(1).upper() if match.group(1) else None
    path = match.group(2).rstrip('/') or '/'
    return (method, path)


def _format_endpoint_key(ref: tuple[str | None, str]) -> str:
    method, path = ref
    return f'{method} {path}' if method else path


def _endpoint_ref_matches(
    left: tuple[str | None, str], right: tuple[str | None, str]
) -> bool:
    if left[1] != right[1]:
        return False
    if left[0] is None or right[0] is None:
        return True
    return left[0] == right[0]


def _lookup_endpoint_cases(
    ref_text: str, by_ep: Mapping[str, list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    target = _normalize_endpoint_ref(ref_text)
    if target is None:
        return []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for key, cases in by_ep.items():
        candidate = _normalize_endpoint_ref(key)
        if candidate is None or not _endpoint_ref_matches(candidate, target):
            continue
        for case in cases:
            tp_id = case['testpoint_id']
            if tp_id not in seen:
                seen.add(tp_id)
                result.append(case)
    return result


def _diff_scopes(
    base_scope: VersionScopeRecord, target_scope: VersionScopeRecord
) -> dict[str, Any]:
    base_in = {
        (item.kind, item.ref.strip().upper()): item
        for item in base_scope.in_scope
    }
    target_in = {
        (item.kind, item.ref.strip().upper()): item
        for item in target_scope.in_scope
    }
    added_in = [
        {
            'kind': target_in[k].kind,
            'ref': target_in[k].ref,
            'title': target_in[k].title,
            'note': target_in[k].note,
        }
        for k in sorted(target_in.keys() - base_in.keys())
    ]
    removed_in = [
        {
            'kind': base_in[k].kind,
            'ref': base_in[k].ref,
            'title': base_in[k].title,
            'note': base_in[k].note,
        }
        for k in sorted(base_in.keys() - target_in.keys())
    ]
    modified_in = []
    for k in sorted(base_in.keys() & target_in.keys()):
        b, t = base_in[k], target_in[k]
        if b.title != t.title or b.note != t.note:
            modified_in.append(
                {
                    'kind': t.kind,
                    'ref': t.ref,
                    'base_title': b.title,
                    'target_title': t.title,
                    'base_note': b.note,
                    'target_note': t.note,
                }
            )

    base_excl = {
        item.target.strip().upper(): item for item in base_scope.exclusions
    }
    target_excl = {
        item.target.strip().upper(): item for item in target_scope.exclusions
    }
    added_excl = [
        {'target': target_excl[k].target, 'reason': target_excl[k].reason}
        for k in sorted(target_excl.keys() - base_excl.keys())
    ]
    removed_excl = [
        {'target': base_excl[k].target, 'reason': base_excl[k].reason}
        for k in sorted(base_excl.keys() - target_excl.keys())
    ]
    modified_excl = []
    for k in sorted(base_excl.keys() & target_excl.keys()):
        b, t = base_excl[k], target_excl[k]
        if b.reason != t.reason:
            modified_excl.append(
                {
                    'target': t.target,
                    'base_reason': b.reason,
                    'target_reason': t.reason,
                }
            )

    return {
        'summary_changed': base_scope.summary != target_scope.summary,
        'base_summary': base_scope.summary,
        'target_summary': target_scope.summary,
        'in_scope': {
            'added': added_in,
            'removed': removed_in,
            'modified': modified_in,
        },
        'exclusions': {
            'added': added_excl,
            'removed': removed_excl,
            'modified': modified_excl,
        },
    }


def _collect_openapi_index(
    docs: tuple[ProjectDocument, ...],
) -> tuple[
    dict[tuple[str, str], tuple[OpenAPIEndpointSummary, OpenAPIEndpointDetail]],
    list[str],
]:
    index: dict[
        tuple[str, str], tuple[OpenAPIEndpointSummary, OpenAPIEndpointDetail]
    ] = {}
    errors: list[str] = []
    for doc in docs:
        if doc.kind != 'openapi':
            continue
        try:
            overview = summarize_openapi(doc.text)
        except InvalidOpenAPISpec as exc:
            errors.append(f'{doc.doc_id}: {exc}')
            continue
        for ep in overview.endpoints:
            detail = get_openapi_endpoint(doc.text, ep.method, ep.path)
            if detail is not None:
                index[(ep.method.upper(), ep.path)] = (ep, detail)
    return index, errors


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _param_names(op: Mapping[str, Any]) -> set[str]:
    names: set[str] = set()
    params = op.get('parameters')
    if isinstance(params, list):
        for param in params:
            if isinstance(param, Mapping) and param.get('name'):
                loc = param.get('in', '')
                names.add(f'{loc}:{param["name"]}' if loc else str(param['name']))
    return names


def _response_codes(op: Mapping[str, Any]) -> set[str]:
    responses = op.get('responses')
    if isinstance(responses, Mapping):
        return {str(code) for code in responses}
    return set()


def _diff_openapi_docs(
    base_docs: tuple[ProjectDocument, ...],
    target_docs: tuple[ProjectDocument, ...],
) -> dict[str, Any]:
    base_index, base_errors = _collect_openapi_index(base_docs)
    target_index, target_errors = _collect_openapi_index(target_docs)

    added = []
    for key in sorted(target_index.keys() - base_index.keys()):
        ep = target_index[key][0]
        added.append(
            {
                'method': ep.method,
                'path': ep.path,
                'summary': ep.summary,
                'tags': list(ep.tags),
                'deprecated': ep.deprecated,
            }
        )

    removed = []
    for key in sorted(base_index.keys() - target_index.keys()):
        ep = base_index[key][0]
        removed.append(
            {
                'method': ep.method,
                'path': ep.path,
                'summary': ep.summary,
                'tags': list(ep.tags),
                'deprecated': ep.deprecated,
            }
        )

    changed = []
    unchanged_count = 0
    for key in sorted(base_index.keys() & target_index.keys()):
        b_ep, b_detail = base_index[key]
        t_ep, t_detail = target_index[key]
        b_op, t_op = b_detail.operation, t_detail.operation
        aspects: list[str] = []
        details: list[str] = []
        if b_ep.summary != t_ep.summary:
            aspects.append('summary')
        if b_ep.deprecated != t_ep.deprecated:
            aspects.append('deprecated')
            details.append(f'deprecated: {b_ep.deprecated} -> {t_ep.deprecated}')
        if _canonical_json(b_op.get('parameters')) != _canonical_json(
            t_op.get('parameters')
        ):
            aspects.append('parameters')
            b_names, t_names = _param_names(b_op), _param_names(t_op)
            if t_names - b_names:
                details.append(f'added params: {sorted(t_names - b_names)}')
            if b_names - t_names:
                details.append(f'removed params: {sorted(b_names - t_names)}')
        if _canonical_json(b_op.get('requestBody')) != _canonical_json(
            t_op.get('requestBody')
        ):
            aspects.append('request_body')
        if _canonical_json(b_op.get('responses')) != _canonical_json(
            t_op.get('responses')
        ):
            aspects.append('responses')
            b_codes, t_codes = _response_codes(b_op), _response_codes(t_op)
            if t_codes - b_codes:
                details.append(f'added responses: {sorted(t_codes - b_codes)}')
            if b_codes - t_codes:
                details.append(f'removed responses: {sorted(b_codes - t_codes)}')
        if _canonical_json(b_detail.effective_security) != _canonical_json(
            t_detail.effective_security
        ):
            aspects.append('security')
        if _canonical_json(b_detail.schemas) != _canonical_json(
            t_detail.schemas
        ):
            aspects.append('schemas')
        if aspects:
            changed.append(
                {
                    'method': t_ep.method,
                    'path': t_ep.path,
                    'summary': t_ep.summary,
                    'changed_aspects': aspects,
                    'details': details,
                }
            )
        else:
            unchanged_count += 1

    result: dict[str, Any] = {
        'added': added,
        'removed': removed,
        'changed': changed,
        'unchanged_count': unchanged_count,
    }
    if base_errors or target_errors:
        result['parse_errors'] = base_errors + target_errors
    return result


def _diff_non_openapi_docs(
    base_docs: tuple[ProjectDocument, ...],
    target_docs: tuple[ProjectDocument, ...],
) -> dict[str, Any]:
    base_list = [d for d in base_docs if d.kind != 'openapi']
    target_list = [d for d in target_docs if d.kind != 'openapi']

    base_by_id = {d.doc_id: d for d in base_list}
    target_by_id = {d.doc_id: d for d in target_list}

    pairs: list[tuple[ProjectDocument, ProjectDocument]] = []
    matched_base: set[str] = set()
    matched_target: set[str] = set()

    for doc_id in sorted(base_by_id.keys() & target_by_id.keys()):
        pairs.append((base_by_id[doc_id], target_by_id[doc_id]))
        matched_base.add(doc_id)
        matched_target.add(doc_id)

    unmatched_target_by_name: dict[tuple[str, str], list[ProjectDocument]] = {}
    for doc in target_list:
        if doc.doc_id not in matched_target:
            unmatched_target_by_name.setdefault((doc.kind, doc.name), []).append(
                doc
            )

    for doc in base_list:
        if doc.doc_id in matched_base:
            continue
        candidates = unmatched_target_by_name.get((doc.kind, doc.name))
        if candidates:
            target_doc = candidates.pop(0)
            pairs.append((doc, target_doc))
            matched_base.add(doc.doc_id)
            matched_target.add(target_doc.doc_id)

    added = [
        {
            'doc_id': d.doc_id,
            'name': d.name,
            'kind': d.kind,
            'char_count': len(d.text),
        }
        for d in target_list
        if d.doc_id not in matched_target
    ]
    removed = [
        {
            'doc_id': d.doc_id,
            'name': d.name,
            'kind': d.kind,
            'char_count': len(d.text),
        }
        for d in base_list
        if d.doc_id not in matched_base
    ]

    modified = []
    unchanged = []
    for base_doc, target_doc in pairs:
        if base_doc.text == target_doc.text:
            unchanged.append(
                {
                    'doc_id': target_doc.doc_id,
                    'name': target_doc.name,
                    'kind': target_doc.kind,
                }
            )
            continue
        diff_lines = list(
            difflib.unified_diff(
                base_doc.text.splitlines(),
                target_doc.text.splitlines(),
                fromfile=f'{base_doc.name} (base)',
                tofile=f'{target_doc.name} (target)',
                lineterm='',
                n=2,
            )
        )
        added_lines = sum(
            1
            for line in diff_lines
            if line.startswith('+') and not line.startswith('+++')
        )
        removed_lines = sum(
            1
            for line in diff_lines
            if line.startswith('-') and not line.startswith('---')
        )
        truncated = len(diff_lines) > _DIFF_LINES_LIMIT
        excerpt = '\n'.join(diff_lines[:_DIFF_LINES_LIMIT])
        if len(excerpt) > _DIFF_CHARS_LIMIT:
            excerpt = excerpt[:_DIFF_CHARS_LIMIT]
            truncated = True
        modified.append(
            {
                'base_doc_id': base_doc.doc_id,
                'target_doc_id': target_doc.doc_id,
                'name': target_doc.name,
                'kind': target_doc.kind,
                'added_lines': added_lines,
                'removed_lines': removed_lines,
                'diff_excerpt': excerpt,
                'truncated': truncated,
            }
        )

    return {
        'added': added,
        'removed': removed,
        'modified': modified,
        'unchanged': unchanged,
    }


def _analyze_testpoint_impact(
    context: ToolContext,
    scope_diff: Mapping[str, Any],
    openapi_diff: Mapping[str, Any],
) -> dict[str, Any]:
    changed_eps = {
        (item['method'].upper(), item['path'].rstrip('/') or '/')
        for item in openapi_diff['changed']
    }
    removed_eps = {
        (item['method'].upper(), item['path'].rstrip('/') or '/')
        for item in openapi_diff['removed']
    }
    added_eps = [
        (item['method'].upper(), item['path'].rstrip('/') or '/')
        for item in openapi_diff['added']
    ]
    modified_reqs = {
        item['ref'].strip().upper()
        for item in scope_diff['in_scope']['modified']
        if item['kind'] == 'requirement'
    }
    removed_reqs = {
        item['ref'].strip().upper()
        for item in scope_diff['in_scope']['removed']
        if item['kind'] == 'requirement'
    }
    added_reqs = [
        item
        for item in scope_diff['in_scope']['added']
        if item['kind'] == 'requirement'
    ]
    added_scope_eps = [
        item
        for item in scope_diff['in_scope']['added']
        if item['kind'] == 'endpoint'
    ]
    added_exclusions = [
        item['target'].strip()
        for item in scope_diff['exclusions']['added']
        if item.get('target')
    ]

    nodes = _collect_project_testpoints(context)
    to_revise: list[dict[str, Any]] = []
    to_deprecate: list[dict[str, Any]] = []
    covered_req_keys: set[str] = set()
    covered_ep_refs: list[tuple[str | None, str]] = []
    unaffected_count = 0

    for node in nodes:
        detail = context.library.get_testpoint_latest(
            context.project_id, node.node_id
        )
        req_keys: set[str] = set()
        if detail is not None:
            for req in detail.requirements:
                req_id = req.get('req_id')
                if isinstance(req_id, str) and req_id.strip():
                    req_keys.add(req_id.strip().upper())
        else:
            req_keys.update(r.strip().upper() for r in node.requirement_ids if r)
        covered_req_keys.update(req_keys)

        ep_text = (
            detail.spec.get('endpoint')
            if detail is not None and isinstance(detail.spec, Mapping)
            else None
        )
        ep_ref = _normalize_endpoint_ref(ep_text)
        if ep_ref is not None:
            covered_ep_refs.append(ep_ref)

        deprecate_reasons: list[str] = []
        revise_reasons: list[str] = []

        for rk in sorted(req_keys & removed_reqs):
            deprecate_reasons.append(f'requirement removed: {rk}')
        for rk in sorted(req_keys & modified_reqs):
            revise_reasons.append(f'requirement modified: {rk}')

        if ep_ref is not None:
            for rem_ep in sorted(removed_eps):
                if _endpoint_ref_matches(ep_ref, rem_ep):
                    deprecate_reasons.append(
                        f'endpoint removed: {rem_ep[0]} {rem_ep[1]}'
                    )
            for chg_ep in sorted(changed_eps):
                if _endpoint_ref_matches(ep_ref, chg_ep):
                    revise_reasons.append(
                        f'endpoint changed: {chg_ep[0]} {chg_ep[1]}'
                    )

        for excl_target in added_exclusions:
            excl_upper = excl_target.upper()
            excl_ep = _normalize_endpoint_ref(excl_target)
            if excl_upper in req_keys:
                deprecate_reasons.append(f'newly excluded: {excl_target}')
            elif (
                ep_ref is not None
                and excl_ep is not None
                and _endpoint_ref_matches(ep_ref, excl_ep)
            ):
                deprecate_reasons.append(f'newly excluded: {excl_target}')

        entry = {
            'testpoint_id': node.node_id,
            'name': node.name,
            'latest_revision_ver': node.latest_revision_ver,
            'latest_revision_status': node.latest_revision_status,
            'proj_ver': detail.proj_ver if detail is not None else '',
        }
        if deprecate_reasons:
            to_deprecate.append({**entry, 'reasons': deprecate_reasons + revise_reasons})
        elif revise_reasons:
            to_revise.append({**entry, 'reasons': revise_reasons})
        else:
            unaffected_count += 1

    uncovered_new: list[dict[str, str]] = []
    seen_uncovered: set[tuple[str, str]] = set()
    for item in added_reqs:
        rk = item['ref'].strip().upper()
        if rk not in covered_req_keys:
            seen_uncovered.add(('requirement', rk))
            uncovered_new.append(
                {
                    'kind': 'requirement',
                    'ref': item['ref'],
                    'title': item['title'],
                }
            )
    for item in added_scope_eps:
        ep_ref = _normalize_endpoint_ref(item['ref'])
        if ep_ref is None:
            continue
        if not any(_endpoint_ref_matches(ep_ref, c) for c in covered_ep_refs):
            key = ('endpoint', _format_endpoint_key(ep_ref))
            if key not in seen_uncovered:
                seen_uncovered.add(key)
                uncovered_new.append(
                    {
                        'kind': 'endpoint',
                        'ref': item['ref'],
                        'title': item['title'],
                    }
                )
    for ep_tuple in added_eps:
        if not any(_endpoint_ref_matches(ep_tuple, c) for c in covered_ep_refs):
            formatted = f'{ep_tuple[0]} {ep_tuple[1]}'
            key = ('endpoint', formatted)
            if key not in seen_uncovered:
                seen_uncovered.add(key)
                uncovered_new.append(
                    {'kind': 'endpoint', 'ref': formatted, 'title': ''}
                )

    return {
        'to_revise': to_revise,
        'to_deprecate_or_review': to_deprecate,
        'uncovered_new_items': uncovered_new,
        'unaffected_count': unaffected_count,
    }
