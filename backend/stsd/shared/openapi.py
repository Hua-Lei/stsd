'''OpenAPI / Swagger 文档的纯函数解析与查询。

本模块只做值到值的转换：把项目版本的接口文档原文解析成只读视图，供
Access 写入校验与 Agent 工具、上下文装配复用。不依赖任何业务模块、不接触
数据库、不做 LLM token 截断。

兼容 OpenAPI 3.x（``openapi`` 字段）与 Swagger 2.0（``swagger`` 字段）。
``$ref`` 只按本地 JSON Pointer 解析并去重收集；外部 URL 或解析不到的本地
``$ref`` 保持原样，不在这里展开。
'''

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import yaml

HTTP_METHODS: tuple[str, ...] = (
    'get',
    'post',
    'put',
    'patch',
    'delete',
    'head',
    'options',
    'trace',
)
'''OpenAPI Path Item 中可作为操作对象的标准 HTTP 方法（小写）。'''

_MISSING = object()


class InvalidOpenAPISpec(ValueError):
    '''文档不是可解析的 OpenAPI / Swagger 对象，或缺少必要骨架。'''


@dataclass(frozen=True)
class OpenAPIEndpointSummary:
    '''接口目录里的一条：只保留检索与浏览需要的字段。'''

    method: str
    path: str
    summary: str
    operation_id: str | None
    tags: tuple[str, ...]
    deprecated: bool


@dataclass(frozen=True)
class OpenAPIOverview:
    '''一份 OpenAPI 文档的概览与接口目录。'''

    spec_version: str
    title: str
    version: str
    servers: tuple[str, ...]
    security_schemes: Mapping[str, Any]
    default_security: tuple[Mapping[str, Any], ...]
    endpoints: tuple[OpenAPIEndpointSummary, ...]


@dataclass(frozen=True)
class OpenAPIEndpointDetail:
    '''单个接口的完整操作定义与按需收集的引用定义。'''

    method: str
    path: str
    servers: tuple[str, ...]
    operation: Mapping[str, Any]
    effective_security: tuple[Mapping[str, Any], ...]
    security_schemes: Mapping[str, Any]
    schemas: Mapping[str, Any]
    '''接口直接或间接引用到的本地定义，键是原始 JSON Pointer。'''


# ---------------------------------------------------------------------------
# 解析与校验
# ---------------------------------------------------------------------------
def parse_openapi(text: str) -> dict[str, Any]:
    '''把 JSON 或 YAML 文本解析成 OpenAPI 根对象。

    只做宽松骨架校验：根节点必须是对象，``paths`` 必须是对象，且带
    ``openapi``（3.x）或 ``swagger``（2.0）字段。不合法时抛
    ``InvalidOpenAPISpec``。
    '''

    if not isinstance(text, str) or not text.strip():
        raise InvalidOpenAPISpec('openapi document must be a non-empty string')
    document = _load_document(text)
    if not isinstance(document, dict):
        raise InvalidOpenAPISpec(
            'openapi document must be an object, got '
            f'{type(document).__name__}'
        )
    if not isinstance(document.get('paths'), dict):
        raise InvalidOpenAPISpec(
            "openapi document must contain a 'paths' object"
        )
    if 'openapi' not in document and 'swagger' not in document:
        raise InvalidOpenAPISpec(
            "openapi document must declare 'openapi' or 'swagger'"
        )
    return document


def validate_openapi_text(text: str) -> None:
    '''Access 写入闸口使用：只校验骨架，不返回解析结果。'''

    parse_openapi(text)


def _load_document(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        pass
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise InvalidOpenAPISpec(
            'openapi document is neither valid JSON nor valid YAML: '
            f'{exc}'
        ) from exc


def _spec_version(document: Mapping[str, Any]) -> str:
    if 'openapi' in document:
        openapi = document.get('openapi')
        return openapi.strip() if isinstance(openapi, str) else str(openapi)
    swagger = document.get('swagger')
    return swagger.strip() if isinstance(swagger, str) else str(swagger)


# ---------------------------------------------------------------------------
# 概览与接口目录
# ---------------------------------------------------------------------------
def summarize_openapi(
    text: str,
    *,
    tag: str | None = None,
    keyword: str | None = None,
) -> OpenAPIOverview:
    '''解析文档并返回概览与接口目录。

    ``tag`` 忽略大小写精确匹配；``keyword`` 对 path、summary、
    operationId、description 做忽略大小写的子串匹配。结果按
    ``(path, method)`` 升序排列。
    '''

    document = parse_openapi(text)
    spec_version = _spec_version(document)
    info = _mapping(document.get('info'))
    return OpenAPIOverview(
        spec_version=spec_version,
        title=_optional_text(info.get('title')) or '',
        version=_optional_text(info.get('version')) or '',
        servers=_servers(document, spec_version),
        security_schemes=_security_schemes(document, spec_version),
        default_security=_security_requirements(document.get('security')),
        endpoints=_endpoint_summaries(document, tag=tag, keyword=keyword),
    )


def _endpoint_summaries(
    document: Mapping[str, Any],
    *,
    tag: str | None,
    keyword: str | None,
) -> tuple[OpenAPIEndpointSummary, ...]:
    tag_filter = _filter_text(tag)
    keyword_filter = _filter_text(keyword)
    endpoints: list[OpenAPIEndpointSummary] = []
    for path, path_item in (document.get('paths') or {}).items():
        if not isinstance(path, str) or not isinstance(path_item, Mapping):
            continue
        for method in HTTP_METHODS:
            operation = path_item.get(method)
            if not isinstance(operation, Mapping):
                continue
            entry = _endpoint_summary(path, method, operation)
            if tag_filter is not None and tag_filter not in {
                item.lower() for item in entry.tags
            }:
                continue
            if keyword_filter is not None and not _matches_keyword(
                operation, entry, keyword_filter
            ):
                continue
            endpoints.append(entry)
    endpoints.sort(key=lambda item: (item.path, item.method))
    return tuple(endpoints)


def _endpoint_summary(
    path: str, method: str, operation: Mapping[str, Any]
) -> OpenAPIEndpointSummary:
    return OpenAPIEndpointSummary(
        method=method.upper(),
        path=path,
        summary=_optional_text(operation.get('summary')) or '',
        operation_id=_optional_text(operation.get('operationId')),
        tags=_string_tuple(operation.get('tags')),
        deprecated=operation.get('deprecated') is True,
    )


def _matches_keyword(
    operation: Mapping[str, Any],
    entry: OpenAPIEndpointSummary,
    keyword: str,
) -> bool:
    fields = [
        entry.path,
        entry.summary,
        entry.operation_id or '',
        _optional_text(operation.get('description')) or '',
    ]
    return any(keyword in field.lower() for field in fields)


def _servers(
    document: Mapping[str, Any], spec_version: str
) -> tuple[str, ...]:
    if not _is_swagger(spec_version):
        raw = document.get('servers')
        if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
            return ()
        urls = [
            url
            for server in raw
            if isinstance(server, Mapping)
            and (url := _optional_text(server.get('url')))
        ]
        return tuple(urls)
    host = _optional_text(document.get('host'))
    if host is None:
        return ()
    base_path = _optional_text(document.get('basePath')) or ''
    schemes = _string_tuple(document.get('schemes')) or ('http',)
    return tuple(f'{scheme}://{host}{base_path}' for scheme in schemes)


def _security_schemes(
    document: Mapping[str, Any], spec_version: str
) -> Mapping[str, Any]:
    if _is_swagger(spec_version):
        raw = document.get('securityDefinitions')
    else:
        components = _mapping(document.get('components'))
        raw = components.get('securitySchemes')
    return {str(name): value for name, value in _mapping(raw).items()}


def _security_requirements(value: object) -> tuple[Mapping[str, Any], ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        return ()
    return tuple(dict(item) for item in value if isinstance(item, Mapping))


def _is_swagger(spec_version: str) -> bool:
    return spec_version.strip().startswith('2')


# ---------------------------------------------------------------------------
# 单接口查询
# ---------------------------------------------------------------------------
def get_openapi_endpoint(
    text: str, method: str, path: str
) -> OpenAPIEndpointDetail | None:
    '''返回指定接口的完整操作定义；找不到返回 ``None``。'''

    document = parse_openapi(text)
    spec_version = _spec_version(document)
    path_item = (document.get('paths') or {}).get(path)
    if not isinstance(path_item, Mapping):
        return None
    operation = path_item.get(_method_name(method))
    if not isinstance(operation, Mapping):
        return None

    merged = _merge_operation(path_item, operation)
    effective = _effective_security(document, operation)
    all_schemes = _security_schemes(document, spec_version)
    return OpenAPIEndpointDetail(
        method=_method_name(method).upper(),
        path=path,
        servers=_servers(document, spec_version),
        operation=merged,
        effective_security=effective,
        security_schemes=_referenced_security_schemes(effective, all_schemes),
        schemas=_collect_local_refs(document, merged),
    )


def _method_name(method: str) -> str:
    return method.strip().lower() if isinstance(method, str) else ''


def _merge_operation(
    path_item: Mapping[str, Any], operation: Mapping[str, Any]
) -> Mapping[str, Any]:
    '''复制 operation，并把 path 级 parameters 合并进去。'''

    merged = dict(operation)
    parameters = _merge_parameters(
        path_item.get('parameters'), operation.get('parameters')
    )
    if parameters or 'parameters' in path_item or 'parameters' in operation:
        merged['parameters'] = parameters
    return merged


def _merge_parameters(
    path_parameters: object, operation_parameters: object
) -> list[dict[str, Any]]:
    '''按 ``(name, in)`` 去重；operation 级覆盖 path 级，保留首次出现位置。'''

    merged: list[dict[str, Any]] = []
    index: dict[object, int] = {}
    for source in (path_parameters, operation_parameters):
        if not isinstance(source, Sequence) or isinstance(source, (str, bytes)):
            continue
        for parameter in source:
            if not isinstance(parameter, Mapping):
                continue
            copied = dict(parameter)
            key = _parameter_key(copied)
            if key in index:
                merged[index[key]] = copied
            else:
                index[key] = len(merged)
                merged.append(copied)
    return merged


def _parameter_key(parameter: Mapping[str, Any]) -> object:
    ref = parameter.get('$ref')
    if isinstance(ref, str):
        return ('$ref', ref)
    return (parameter.get('name'), parameter.get('in'))


def _effective_security(
    document: Mapping[str, Any], operation: Mapping[str, Any]
) -> tuple[Mapping[str, Any], ...]:
    if 'security' in operation:
        return _security_requirements(operation.get('security'))
    return _security_requirements(document.get('security'))


def _referenced_security_schemes(
    effective: Sequence[Mapping[str, Any]],
    all_schemes: Mapping[str, Any],
) -> Mapping[str, Any]:
    names: list[str] = []
    for requirement in effective:
        for name in requirement:
            if isinstance(name, str) and name not in names:
                names.append(name)
    return {
        name: all_schemes[name] for name in names if name in all_schemes
    }


# ---------------------------------------------------------------------------
# 本地 $ref 收集
# ---------------------------------------------------------------------------
def _collect_local_refs(
    document: Mapping[str, Any], value: object
) -> Mapping[str, Any]:
    '''递归收集 value 可达的本地引用定义，按 JSON Pointer 去重。'''

    collected: dict[str, Any] = {}
    visited: set[str] = set()
    pending = list(_iter_refs(value))
    while pending:
        ref = pending.pop()
        if ref in visited or not ref.startswith('#/'):
            continue
        visited.add(ref)
        target = _resolve_pointer(document, ref)
        if target is _MISSING:
            continue
        collected[ref] = target
        pending.extend(_iter_refs(target))
    return collected


def _iter_refs(value: object) -> list[str]:
    '''遍历任意嵌套结构收集 ``$ref``；按对象身份去重，防止 YAML 锚点成环。'''

    refs: list[str] = []
    stack = [value]
    seen: set[int] = set()
    while stack:
        current = stack.pop()
        if not isinstance(current, (Mapping, Sequence)) or isinstance(
            current, (str, bytes)
        ):
            continue
        identity = id(current)
        if identity in seen:
            continue
        seen.add(identity)
        if isinstance(current, Mapping):
            ref = current.get('$ref')
            if isinstance(ref, str):
                refs.append(ref)
            stack.extend(current.values())
        else:
            stack.extend(current)
    return refs


def _resolve_pointer(
    document: Mapping[str, Any], ref: str
) -> object:
    current: object = document
    for raw in ref[2:].split('/'):
        token = raw.replace('~1', '/').replace('~0', '~')
        if isinstance(current, Mapping):
            if token not in current:
                return _MISSING
            current = current[token]
        elif isinstance(current, Sequence) and not isinstance(
            current, (str, bytes)
        ):
            if not token.isdigit() or int(token) >= len(current):
                return _MISSING
            current = current[int(token)]
        else:
            return _MISSING
    return current


# ---------------------------------------------------------------------------
# 小型取值辅助
# ---------------------------------------------------------------------------
def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _optional_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _filter_text(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    return text or None
