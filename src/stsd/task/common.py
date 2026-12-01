"""任务上下文共享的纯工具：UTC 时间与带前缀的 id。"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4


def utc_now() -> datetime:
    """统一使用 aware UTC 时间。"""

    return datetime.now(timezone.utc)


def to_iso(value: datetime | None) -> str | None:
    """转成毫秒精度的 UTC ISO 字符串；None 原样返回。"""

    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def new_id(prefix: str) -> str:
    """生成 ``<prefix>_<16 位十六进制>`` 形式的标识。"""

    return f"{prefix}_{uuid4().hex[:16]}"
