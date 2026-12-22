'''Agent 的 OpenAI 兼容模型客户端适配器。

``OpenAICompatibleClient`` 把 ``stsd.agent.ports.LLMClient`` 接到 OpenAI Chat
Completions 的流式接口，兼容同协议的网关与本地服务。底层客户端延迟到首次
``stream()`` 时才构造，应用装配不依赖模型配置；模型或密钥未配置时
``stream()`` 抛 ``LLMProviderError``，并指出缺失的环境变量。上游 SDK 的
构造失败、调用失败与流中途异常同样折叠成 ``LLMProviderError``。
'''

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import httpx
from openai import OpenAI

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

_PLACEHOLDER_API_KEY = 'EMPTY'


class OpenAICompatibleClient:
    '''基于 Chat Completions 流式接口的 ``LLMClient`` 实现。'''

    def __init__(
        self,
        *,
        model: str,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 30.0,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._model = model
        self._base_url = base_url
        self._api_key = api_key
        self._timeout = timeout
        self._client_factory = client_factory
        self._client: Any = None

    def stream(self, request: LLMRequest) -> Iterator[LLMEvent]:
        '''未配置立即抛错；否则返回惰性构造客户端并读取流的迭代器。'''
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
        stream = None
        try:
            stream = self._get_client().chat.completions.create(
                **self._create_kwargs(request)
            )
            for chunk in stream:
                chunk_model = getattr(chunk, 'model', None)
                if isinstance(chunk_model, str) and chunk_model.strip():
                    response_model = chunk_model.strip()
                delta = _first_delta(chunk)
                if delta is None:
                    continue
                content = getattr(delta, 'content', None)
                if content:
                    text_parts.append(content)
                    yield LLMTextDelta(delta=content)
                thinking = _thinking_content(delta)
                if thinking:
                    yield LLMThinkingDelta(delta=thinking)
                for piece in getattr(delta, 'tool_calls', None) or ():
                    _accumulate_tool_call(pending, piece)
        except Exception as exc:
            if _timed_out(exc):
                raise LLMProviderError(
                    f'LLM request timed out after {self._timeout:g}s; '
                    'increase the request timeout'
                ) from exc
            raise LLMProviderError(f'LLM stream failed: {exc}') from exc
        finally:
            if stream is not None and hasattr(stream, 'close'):
                try:
                    stream.close()
                except Exception:
                    pass
        yield LLMCompleted(
            text=''.join(text_parts),
            tool_calls=_tool_calls(pending),
            model=response_model or self._model,
        )

    def _get_client(self) -> Any:
        if self._client is None:
            if self._client_factory is None:
                self._client = OpenAI(
                    base_url=self._base_url,
                    api_key=self._api_key or _PLACEHOLDER_API_KEY,
                    timeout=httpx.Timeout(
                        connect=5.0,
                        read=self._timeout,
                        write=10.0,
                        pool=5.0,
                    ),
                    max_retries=0,
                )
            else:
                self._client = self._client_factory(
                    base_url=self._base_url,
                    api_key=self._api_key or _PLACEHOLDER_API_KEY,
                    timeout=self._timeout,
                )
        return self._client

    def _create_kwargs(self, request: LLMRequest) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            'model': self._model,
            'messages': [_message_payload(m) for m in request.messages],
            'stream': True,
            'timeout': self._timeout,
        }
        if request.tools:
            kwargs['tools'] = [_tool_payload(tool) for tool in request.tools]
        return kwargs


def _message_payload(message: LLMMessage) -> dict[str, Any]:
    if message.role == 'assistant':
        payload: dict[str, Any] = {
            'role': 'assistant',
            'content': message.content or None,
        }
        if message.tool_calls:
            payload['tool_calls'] = [
                _tool_call_payload(call) for call in message.tool_calls
            ]
        return payload
    if message.role == 'tool':
        return {
            'role': 'tool',
            'tool_call_id': message.tool_call_id,
            'content': message.content,
        }
    return {'role': message.role, 'content': message.content}


def _tool_call_payload(call: LLMToolCall) -> dict[str, Any]:
    return {
        'id': call.call_id,
        'type': 'function',
        'function': {
            'name': call.name,
            'arguments': call.arguments,
        },
    }


def _tool_payload(tool: LLMToolSpec) -> dict[str, Any]:
    return {
        'type': 'function',
        'function': {
            'name': tool.name,
            'description': tool.description,
            'parameters': dict(tool.parameters),
        },
    }


def _timed_out(exc: Exception) -> bool:
    return isinstance(exc, TimeoutError) or 'Timeout' in type(exc).__name__


def _first_delta(chunk: Any) -> Any | None:
    choices = getattr(chunk, 'choices', None)
    if not choices:
        return None
    return getattr(choices[0], 'delta', None)


def _thinking_content(delta: Any) -> str:
    content = getattr(delta, 'reasoning_content', None)
    if content is None:
        extra = getattr(delta, 'model_extra', None) or {}
        content = extra.get('reasoning_content')
    return content or ''


def _accumulate_tool_call(
    pending: dict[int, dict[str, str]], piece: Any
) -> None:
    index = getattr(piece, 'index', None)
    if index is None:
        index = 0
    slot = pending.setdefault(index, {'id': '', 'name': '', 'arguments': ''})
    call_id = getattr(piece, 'id', None)
    if call_id:
        slot['id'] += call_id
    function = getattr(piece, 'function', None)
    if function is None:
        return
    name = getattr(function, 'name', None)
    if name:
        slot['name'] += name
    arguments = getattr(function, 'arguments', None)
    if arguments:
        slot['arguments'] += arguments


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
