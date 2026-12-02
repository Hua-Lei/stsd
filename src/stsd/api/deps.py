'''HTTP 入口层的依赖。'''

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request

from stsd.api.errors import ApiError
from stsd.bootstrap import AppContext


def get_context(request: Request) -> AppContext:
    return request.app.state.context


def require_actor(
    x_actor_id: Annotated[str | None, Header(alias='X-Actor-Id')] = None,
) -> str:
    '''取操作者标识；它只用于记录，不做权限校验。'''

    actor_id = (x_actor_id or '').strip()
    if not actor_id:
        raise ApiError(422, 'ACTOR_REQUIRED', 'X-Actor-Id header is required')
    return actor_id


ContextDep = Annotated[AppContext, Depends(get_context)]
ActorDep = Annotated[str, Depends(require_actor)]
