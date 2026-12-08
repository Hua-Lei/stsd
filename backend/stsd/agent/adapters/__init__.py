'''Agent 的基础设施适配器。

模型客户端只依赖 ``stsd.agent.ports`` 里的模型形状，不引用领域聚合或服务层。
组装根从本包取 ``ConfigurableLLMClient``（或测试注入的 ``LLMClient``）注入；
``LLMConfigStore`` 负责运行时配置的读写。
'''

from stsd.agent.adapters.anthropic import AnthropicCompatibleClient
from stsd.agent.adapters.config import (
    ConfigurableLLMClient,
    LLMConfigStore,
    LLMConnectionConfig,
    build_llm_client,
    normalize_config,
)
from stsd.agent.adapters.llm import OpenAICompatibleClient

__all__ = [
    'AnthropicCompatibleClient',
    'ConfigurableLLMClient',
    'LLMConfigStore',
    'LLMConnectionConfig',
    'OpenAICompatibleClient',
    'build_llm_client',
    'normalize_config',
]
