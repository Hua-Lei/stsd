'''服务层注入给状态机与引擎的“当前时间”和“新标识”。'''

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4


def now_utc() -> datetime:
    '''当前 aware UTC 时间。'''

    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    '''生成 ``<prefix>_<16 位十六进制>`` 形式的标识。'''

    return f'{prefix}_{uuid4().hex[:16]}'
