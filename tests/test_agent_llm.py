'''Agent LLM 适配器的契约测试。

tests/ 被 .gitignore 忽略，本文件用于开发期验证，不属于交付代码。
'''

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

from stsd.agent.adapters import OpenAICompatibleClient
from stsd.agent.errors import LLMProviderError
from stsd.agent.ports import (
    LLMCompleted,
    LLMMessage,
    LLMRequest,
    LLMTextDelta,
    LLMThinkingDelta,
    LLMToolCall,
    LLMToolSpec,
)


def _chunk(
    *,
    content: str | None = None,
    reasoning: str | None = None,
    tool_calls: list[Any] | None = None,
    model_extra: dict[str, Any] | None = None,
) -> SimpleNamespace:
    delta = SimpleNamespace(content=content, tool_calls=tool_calls)
    if reasoning is not None:
        delta.reasoning_content = reasoning
    if model_extra is not None:
        delta.model_extra = model_extra
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])


def _tool_piece(
    index: int,
    *,
    call_id: str | None = None,
    name: str | None = None,
    arguments: str | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        index=index,
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _request(*, include_tools: bool = True) -> LLMRequest:
    tools = (
        (
            LLMToolSpec(
                name='get_doc',
                description='读取项目文档',
                parameters={'type': 'object', 'properties': {}},
            ),
        )
        if include_tools
        else ()
    )
    return LLMRequest(
        messages=(
            LLMMessage(role='system', content='系统提示'),
            LLMMessage(role='user', content='你好'),
            LLMMessage(
                role='assistant',
                content='',
                tool_calls=(
                    LLMToolCall(
                        call_id='call_1',
                        name='get_doc',
                        arguments='{"path": "a.md"}',
                    ),
                ),
            ),
            LLMMessage(
                role='tool',
                content='{"ok": true}',
                tool_call_id='call_1',
            ),
            LLMMessage(role='assistant', content='先看文档'),
        ),
        tools=tools,
    )


class _FakeCompletions:
    '''记录 create 入参并返回预设 chunk 的名流。'''

    def __init__(self, chunks: Any = (), error: Exception | None = None) -> None:
        self.chunks = chunks
        self.error = error
        self.kwargs: dict[str, Any] | None = None

    def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if self.error is not None:
            raise self.error
        return iter(self.chunks)


class _FakeFactory:
    '''返回 openai.OpenAI 兼容对象的工厂，同时记录构造入参。'''

    def __init__(self, completions: _FakeCompletions) -> None:
        self.completions = completions
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        return SimpleNamespace(
            chat=SimpleNamespace(completions=self.completions)
        )


def _broken_factory(**kwargs: Any) -> Any:
    raise RuntimeError('cannot build client')


def _broken_chunks() -> Any:
    yield _chunk(content='a')
    raise RuntimeError('stream broke')


class OpenAICompatibleClientTest(unittest.TestCase):
    def test_blank_model_raises_without_calling_factory(self) -> None:
        factory = _FakeFactory(_FakeCompletions())
        client = OpenAICompatibleClient(
            model='   ', api_key='key', client_factory=factory
        )
        with self.assertRaises(LLMProviderError) as raised:
            client.stream(_request())
        self.assertIn('STSD_LLM_MODEL', raised.exception.message)
        self.assertEqual(factory.calls, [])

    def test_missing_credentials_raises(self) -> None:
        client = OpenAICompatibleClient(model='model-x')
        with self.assertRaises(LLMProviderError) as raised:
            client.stream(_request())
        self.assertIn('STSD_LLM_API_KEY', raised.exception.message)

    def test_local_base_url_uses_placeholder_key(self) -> None:
        completions = _FakeCompletions([])
        factory = _FakeFactory(completions)
        client = OpenAICompatibleClient(
            model='model-x',
            base_url='http://127.0.0.1:8000/v1',
            client_factory=factory,
        )
        list(client.stream(_request()))
        self.assertEqual(
            factory.calls,
            [
                {
                    'base_url': 'http://127.0.0.1:8000/v1',
                    'api_key': 'EMPTY',
                    'timeout': 30.0,
                }
            ],
        )

    def test_client_is_built_lazily_and_reused(self) -> None:
        completions = _FakeCompletions([_chunk(content='hi')])
        factory = _FakeFactory(completions)
        client = OpenAICompatibleClient(
            model='model-x',
            api_key='key',
            timeout=30.0,
            client_factory=factory,
        )
        self.assertEqual(factory.calls, [])
        list(client.stream(_request()))
        list(client.stream(_request()))
        self.assertEqual(len(factory.calls), 1)
        self.assertEqual(factory.calls[0]['timeout'], 30.0)

    def test_request_conversion(self) -> None:
        completions = _FakeCompletions([])
        factory = _FakeFactory(completions)
        client = OpenAICompatibleClient(
            model='model-x',
            api_key='key',
            timeout=12.5,
            client_factory=factory,
        )
        list(client.stream(_request()))
        self.assertIsNotNone(completions.kwargs)
        kwargs = completions.kwargs or {}
        self.assertEqual(kwargs['model'], 'model-x')
        self.assertIs(kwargs['stream'], True)
        self.assertEqual(kwargs['timeout'], 12.5)
        self.assertEqual(
            kwargs['messages'],
            [
                {'role': 'system', 'content': '系统提示'},
                {'role': 'user', 'content': '你好'},
                {
                    'role': 'assistant',
                    'content': None,
                    'tool_calls': [
                        {
                            'id': 'call_1',
                            'type': 'function',
                            'function': {
                                'name': 'get_doc',
                                'arguments': '{"path": "a.md"}',
                            },
                        }
                    ],
                },
                {
                    'role': 'tool',
                    'tool_call_id': 'call_1',
                    'content': '{"ok": true}',
                },
                {'role': 'assistant', 'content': '先看文档'},
            ],
        )
        self.assertEqual(
            kwargs['tools'],
            [
                {
                    'type': 'function',
                    'function': {
                        'name': 'get_doc',
                        'description': '读取项目文档',
                        'parameters': {'type': 'object', 'properties': {}},
                    },
                }
            ],
        )

    def test_empty_tools_are_omitted(self) -> None:
        completions = _FakeCompletions([])
        client = OpenAICompatibleClient(
            model='model-x',
            api_key='key',
            client_factory=_FakeFactory(completions),
        )
        list(client.stream(_request(include_tools=False)))
        self.assertNotIn('tools', completions.kwargs or {})

    def test_stream_events_accumulate(self) -> None:
        chunks = [
            _chunk(content='你'),
            _chunk(reasoning='想'),
            _chunk(model_extra={'reasoning_content': '考'}),
            SimpleNamespace(choices=[]),
            SimpleNamespace(choices=[SimpleNamespace()]),
            _chunk(content='好'),
            _chunk(
                tool_calls=[
                    _tool_piece(
                        1,
                        call_id='call_b',
                        name='list_runs',
                        arguments='{"limit":',
                    )
                ]
            ),
            _chunk(
                tool_calls=[
                    _tool_piece(
                        0,
                        call_id='call_a',
                        name='get_doc',
                        arguments='{"path":',
                    )
                ]
            ),
            _chunk(
                tool_calls=[
                    _tool_piece(1, arguments=' 5}'),
                    _tool_piece(0, arguments=' "a.md"}'),
                ]
            ),
        ]
        client = OpenAICompatibleClient(
            model='model-x',
            api_key='key',
            client_factory=_FakeFactory(_FakeCompletions(chunks)),
        )
        self.assertEqual(
            list(client.stream(_request())),
            [
                LLMTextDelta(delta='你'),
                LLMThinkingDelta(delta='想'),
                LLMThinkingDelta(delta='考'),
                LLMTextDelta(delta='好'),
                LLMCompleted(
                    text='你好',
                    tool_calls=(
                        LLMToolCall(
                            call_id='call_a',
                            name='get_doc',
                            arguments='{"path": "a.md"}',
                        ),
                        LLMToolCall(
                            call_id='call_b',
                            name='list_runs',
                            arguments='{"limit": 5}',
                        ),
                    ),
                    model='model-x',
                ),
            ],
        )

    def test_create_failure_is_folded(self) -> None:
        client = OpenAICompatibleClient(
            model='model-x',
            api_key='key',
            client_factory=_FakeFactory(
                _FakeCompletions(error=RuntimeError('upstream down'))
            ),
        )
        with self.assertRaises(LLMProviderError) as raised:
            list(client.stream(_request()))
        self.assertIsInstance(raised.exception.__cause__, RuntimeError)
        self.assertEqual(raised.exception.code, 'LLM_PROVIDER_ERROR')

    def test_construction_failure_is_folded(self) -> None:
        client = OpenAICompatibleClient(
            model='model-x',
            api_key='key',
            client_factory=_broken_factory,
        )
        with self.assertRaises(LLMProviderError) as raised:
            list(client.stream(_request()))
        self.assertIsInstance(raised.exception.__cause__, RuntimeError)

    def test_mid_stream_failure_is_folded(self) -> None:
        client = OpenAICompatibleClient(
            model='model-x',
            api_key='key',
            client_factory=_FakeFactory(_FakeCompletions(_broken_chunks())),
        )
        events = client.stream(_request())
        self.assertEqual(next(events), LLMTextDelta(delta='a'))
        with self.assertRaises(LLMProviderError) as raised:
            next(events)
        self.assertIsInstance(raised.exception.__cause__, RuntimeError)

    def test_default_openai_client_disables_retries(self) -> None:
        from unittest.mock import patch

        client = OpenAICompatibleClient(
            model='model-x', api_key='key', timeout=30.0
        )
        with patch('stsd.agent.adapters.llm.OpenAI') as mock_openai:
            client._get_client()
        kwargs = mock_openai.call_args.kwargs
        self.assertEqual(kwargs['max_retries'], 0)
        self.assertEqual(kwargs['timeout'].read, 30.0)


if __name__ == '__main__':
    unittest.main()
