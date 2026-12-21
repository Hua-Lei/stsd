'''Anthropic Messages API 的流式模型适配器。

``AnthropicCompatibleClient`` 把平台的 ``LLMMessage``/``LLMToolSpec`` 翻译成
Messages API 的 content blocks 与 ``input_schema``，再把 SSE 事件折叠成
``LLMEvent``。只依赖 ``httpx``，不引入额外的 SDK；``base_url`` 可指向官方
服务或 Anthropic 兼容网关，未带路径时自动补 ``/v1/messages``。
'''

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any

import httpx

from stsd.agent.errors import LLMProviderError
from stsd.agent.ports import (
    LLMCompleted,
    LLMEvent,
    LLMMessage,
    LLMRequest,
    LLMTextDelta,
    LLMThinkingDelta,
    LLMToolCall,
    LLMToolSpec,
)

ANTHROPIC_VERSION = '2023-06-01'
_DEFAULT_BASE_URL = 'https://api.anthropic.com'
_PLACEHOLDER_API_KEY = 'EMPTY'
_ERROR_SNIPPET = 300


class AnthropicCompatibleClient:
    '''基于 Messages 流式接口的 ``LLMClient`` 实现。'''

    def __init__(
        self,
        *,
        model: str,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 30.0,
        max_tokens: int = 4096,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._model = model
        self._base_url = base_url
        self._api_key = api_key
        self._timeout = timeout
        self._max_tokens = max_tokens
        self._client_factory = client_factory
        self._client: Any = None

    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        '''未配置立即抛错；否则返回读取 SSE 流的迭代器。'''

        self._require_configured()
        return self._stream(request)

    def _require_configured(self) -> None:
        if not self._model or not self._model.strip():
            raise LLMProviderError(
                'LLM model is not configured; set it in model settings or '
                'STSD_LLM_MODEL'
            )
        if not self._api_key and not self._base_url:
            raise LLMProviderError(
                'LLM API key is not configured; set it in model settings or '
                'STSD_LLM_API_KEY'
            )

    def _stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        text_parts: list[str] = []
        pending: dict[int, dict[str, str]] = {}
        response_model: str | None = None
        payload = _request_payload(
            request, model=self._model, max_tokens=self._max_tokens
        )
        try:
            with self._get_client().stream(
                'POST',
                _messages_url(self._base_url),
                headers=self._headers(),
                content=json.dumps(payload, ensure_ascii=False),
            ) as response:
                if response.status_code >= 400:
                    response.read()
                    raise LLMProviderError(
                        'LLM provider returned HTTP '
                        f'{response.status_code}: {_snippet(response.text)}'
                    )
                for data in _sse_data(response.iter_lines()):
                    event = _parse_event(data)
                    kind = event.get('type')
                    if kind == 'message_start':
                        msg = event.get('message') or {}
                        msg_model = msg.get('model')
                        if isinstance(msg_model, str) and msg_model.strip():
                            response_model = msg_model.strip()
                    elif kind == 'content_block_start':
                        block = event.get('content_block') or {}
                        if block.get('type') == 'text' and block.get('text'):
                            text = block['text']
                            text_parts.append(text)
                            yield LLMTextDelta(delta=text)
                        elif (
                            block.get('type') == 'thinking'
                            and block.get('thinking')
                        ):
                            yield LLMThinkingDelta(delta=block['thinking'])
                        _handle_block_start(pending, event)
                    elif kind == 'content_block_delta':
                        delta = event.get('delta') or {}
                        if delta.get('type') == 'text_delta':
                            text = delta.get('text') or ''
                            if text:
                                text_parts.append(text)
                                yield LLMTextDelta(delta=text)
                        elif delta.get('type') == 'thinking_delta':
                            thinking = delta.get('thinking') or ''
                            if thinking:
                                yield LLMThinkingDelta(delta=thinking)
                        elif delta.get('type') == 'input_json_delta':
                            slot = _tool_slot(pending, event.get('index'))
                            slot['arguments'] += delta.get('partial_json') or ''
                    elif kind == 'error':
                        error = event.get('error') or {}
                        raise LLMProviderError(
                            'LLM stream failed: '
                            + str(
                                error.get('message')
                                or error.get('type')
                                or 'provider error'
                            )
                        )
                    elif kind == 'message_stop':
                        break
        except LLMProviderError:
            raise
        except Exception as exc:
            if _timed_out(exc):
                raise LLMProviderError(
                    f'LLM request timed out after {self._timeout:g}s; '
                    'increase the request timeout'
                ) from exc
            raise LLMProviderError(f'LLM stream failed: {exc}') from exc
        yield LLMCompleted(
            text=''.join(text_parts),
            tool_calls=_tool_calls(pending),
            model=response_model or self._model,
        )

    def _get_client(self) -> Any:
        if self._client is None:
            if self._client_factory is None:
                self._client = httpx.Client(
                    timeout=httpx.Timeout(
                        connect=5.0,
                        read=self._timeout,
                        write=10.0,
                        pool=5.0,
                    )
                )
            else:
                self._client = self._client_factory(timeout=self._timeout)
        return self._client

    def _headers(self) -> dict[str, str]:
        return {
            'x-api-key': self._api_key or _PLACEHOLDER_API_KEY,
            'anthropic-version': ANTHROPIC_VERSION,
            'content-type': 'application/json',
            'accept': 'text/event-stream',
        }


# ---------------------------------------------------------------------------
# 请求翻译
# ---------------------------------------------------------------------------
def _request_payload(
    request: LLMRequest, *, model: str, max_tokens: int
) -> dict[str, Any]:
    system_parts: list[str] = []
    messages: list[dict[str, Any]] = []
    for message in request.messages:
        if message.role == 'system':
            if message.content:
                system_parts.append(message.content)
            continue
        role, blocks = _message_blocks(message)
        if not blocks:
            continue
        if messages and messages[-1]['role'] == role:
            messages[-1]['content'].extend(blocks)
        else:
            messages.append({'role': role, 'content': blocks})

    payload: dict[str, Any] = {
        'model': model,
        'max_tokens': max_tokens,
        'messages': messages,
        'stream': True,
    }
    if system_parts:
        payload['system'] = '\n\n'.join(system_parts)
    if request.tools:
        payload['tools'] = [_tool_payload(tool) for tool in request.tools]
    return payload


def _message_blocks(
    message: LLMMessage,
) -> tuple[str, list[dict[str, Any]]]:
    if message.role == 'tool':
        return 'user', [
            {
                'type': 'tool_result',
                'tool_use_id': message.tool_call_id or '',
                'content': message.content,
            }
        ]
    if message.role == 'assistant':
        blocks: list[dict[str, Any]] = []
        if message.content:
            blocks.append({'type': 'text', 'text': message.content})
        for call in message.tool_calls:
            blocks.append(
                {
                    'type': 'tool_use',
                    'id': call.call_id,
                    'name': call.name,
                    'input': _tool_input(call.arguments),
                }
            )
        return 'assistant', blocks
    if not message.content:
        return 'user', []
    return 'user', [{'type': 'text', 'text': message.content}]


def _tool_payload(tool: LLMToolSpec) -> dict[str, Any]:
    return {
        'name': tool.name,
        'description': tool.description,
        'input_schema': dict(tool.parameters),
    }


def _tool_input(raw: str) -> dict[str, Any]:
    text = raw.strip() if isinstance(raw, str) else ''
    if not text:
        return {}
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, Mapping) else {}


def _messages_url(base_url: str | None) -> str:
    base = (base_url or _DEFAULT_BASE_URL).strip().rstrip('/')
    if not base:
        base = _DEFAULT_BASE_URL
    if base.endswith('/messages'):
        return base
    if base.endswith('/v1'):
        return f'{base}/messages'
    return f'{base}/v1/messages'


# ---------------------------------------------------------------------------
# SSE 与工具调用累积
# ---------------------------------------------------------------------------
def _sse_data(lines: Iterable[str]) -> Iterator[str]:
    data: list[str] = []
    for line in lines:
        if line == '':
            if data:
                yield '\n'.join(data)
                data = []
            continue
        if line.startswith(':'):
            continue
        name, _, value = line.partition(':')
        if name == 'data':
            data.append(value[1:] if value.startswith(' ') else value)
    if data:
        yield '\n'.join(data)


def _parse_event(data: str) -> dict[str, Any]:
    try:
        value = json.loads(data)
    except ValueError as exc:
        raise LLMProviderError(
            f'LLM stream returned invalid JSON: {exc}'
        ) from exc
    if not isinstance(value, dict):
        raise LLMProviderError('LLM stream returned a non-object event')
    return value


def _handle_block_start(
    pending: dict[int, dict[str, str]], event: Mapping[str, Any]
) -> None:
    block = event.get('content_block') or {}
    if block.get('type') != 'tool_use':
        return
    slot = _tool_slot(pending, event.get('index'))
    slot['id'] = block.get('id') or ''
    slot['name'] = block.get('name') or ''
    initial = block.get('input')
    if isinstance(initial, Mapping) and initial:
        slot['arguments'] = json.dumps(initial, ensure_ascii=False)


def _tool_slot(
    pending: dict[int, dict[str, str]], index: object
) -> dict[str, str]:
    key = index if isinstance(index, int) else 0
    return pending.setdefault(
        key, {'id': '', 'name': '', 'arguments': ''}
    )


def _tool_calls(
    pending: dict[int, dict[str, str]],
) -> tuple[LLMToolCall, ...]:
    return tuple(
        LLMToolCall(
            call_id=slot['id'],
            name=slot['name'],
            arguments=slot['arguments'],
        )
        for _, slot in sorted(pending.items())
    )


def _snippet(text: str) -> str:
    compact = (text or '').strip().replace('\n', ' ')
    return compact[:_ERROR_SNIPPET] if compact else '(empty response)'


def _timed_out(exc: Exception) -> bool:
    return isinstance(exc, TimeoutError) or 'Timeout' in type(exc).__name__
