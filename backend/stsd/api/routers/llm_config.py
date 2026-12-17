'''模型连接配置的 HTTP 路由。

配置以项目成员为作用域：``(project_id, actor_id)``，读取与写入都要求
有效的项目成员令牌。读取接口不返回密钥正文，只给出是否设置与末四位；保存后
该成员在该项目的下一轮 Agent 对话生效。
'''

from __future__ import annotations

from fastapi import APIRouter

from stsd.agent import GetLLMConfig, LLMConfigView, UpdateLLMConfig
from stsd.api.deps import ContextDep, ProjectMemberDep
from stsd.api.schemas import ERROR_RESPONSES, UpdateLLMConfigRequest

router = APIRouter(
    prefix='/api', tags=['llm-config'], responses=ERROR_RESPONSES
)


@router.get('/projects/{project_id}/llm/config')
def get_llm_config(
    project_id: str, context: ContextDep, actor: ProjectMemberDep
) -> LLMConfigView:
    return context.agent.get_llm_config(
        GetLLMConfig(project_id=project_id, actor_id=actor)
    )


@router.put('/projects/{project_id}/llm/config')
def update_llm_config(
    project_id: str,
    payload: UpdateLLMConfigRequest,
    context: ContextDep,
    actor: ProjectMemberDep,
) -> LLMConfigView:
    return context.agent.update_llm_config(
        UpdateLLMConfig(
            project_id=project_id,
            actor_id=actor,
            protocol=payload.protocol,
            model=payload.model,
            base_url=payload.base_url,
            api_key=payload.api_key,
            max_tokens=payload.max_tokens,
            timeout=payload.timeout,
        )
    )
