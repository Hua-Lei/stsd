'''Agent 的基础设施适配器。

目前只有模型客户端；它只依赖 ``stsd.agent.ports`` 里的模型形状，不引用
领域聚合或服务层。组装根从本包取 ``OpenAICompatibleClient`` 注入。
'''

from stsd.agent.adapters.llm import OpenAICompatibleClient

__all__ = ['OpenAICompatibleClient']

