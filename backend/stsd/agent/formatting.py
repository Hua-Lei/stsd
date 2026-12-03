'''纯格式化工具：UTC 时间串与长文本截断。

只做值到值的变化，不读时钟、不生成标识、不做 I/O；需要当前时间或新标识
的地方由外壳注入值。
'''

from __future__ import annotations

from datetime import UTC, datetime


def to_iso(value: datetime | None) -> str | None:
    '''转成毫秒精度的 UTC ISO 字符串；``None`` 原样返回。'''

    if value is None:
        return None
    return (
        value.astimezone(UTC)
        .isoformat(timespec='milliseconds')
        .replace('+00:00', 'Z')
    )


def truncate_text(text: str, limit: int) -> str:
    '''按字符数截断长文本，并留下能看出被截断的标记。'''

    if len(text) <= limit:
        return text
    return f'{text[:limit]}\n...[truncated {len(text) - limit} chars]'
