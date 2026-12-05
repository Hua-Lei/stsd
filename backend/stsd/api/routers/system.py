'''进程与文档入口。'''

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix='/api', tags=['system'])


@router.get('/health')
def health() -> dict[str, str]:
    return {'status': 'ok'}
