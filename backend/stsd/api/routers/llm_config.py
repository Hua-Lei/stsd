'''模型连接配置的 HTTP 路由。

读取接口不返回密钥正文，只给出是否设置与末四位；写入接口支持 OpenAI 与
Anthropic 两种协议，保存后下一轮 Agent 对话生效。
'''

from __future__ import annotations

from fastapi import APIRouter

from stsd.agent import LLMConfigView, UpdateLLMConfig
from stsd.api.deps import ContextDep
from stsd.api.schemas import ERROR_RESPONSES, UpdateLLMConfigRequest

router = APIRouter(
    prefix='/api', tags=['llm-config'], responses=ERROR_RESPONSES
)


@router.get('/llm/config')
def get_llm_config(context: ContextDep) -> LLMConfigView:
    return context.agent.get_llm_config()


@router.put('/llm/config')
def update_llm_config(
    payload: UpdateLLMConfigRequest, context: ContextDep
) -> LLMConfigView:
    return context.agent.update_llm_config(
        UpdateLLMConfig(
            protocol=payload.protocol,
            model=payload.model,
            base_url=payload.base_url,
            api_key=payload.api_key,
            max_tokens=payload.max_tokens,
        )
    )
