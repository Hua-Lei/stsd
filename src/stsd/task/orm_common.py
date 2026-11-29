"""任务上下文两个子模块共用的 SQLAlchemy 基础设施。

planning 与 results 各自保留表与映射，但 UTC 时间列和枚举取值列表是纯
技术细节，放在这里避免两份实现逐渐漂移。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, TypeDecorator


def enum_values(enum_cls) -> list[str]:
    """把 StrEnum 的取值列表交给 SQLAlchemy Enum。"""

    return [member.value for member in enum_cls]


class UTCDateTime(TypeDecorator):
    """SQLite 不保存时区，读出来补回 UTC，保证与领域层的 aware datetime 一致。"""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        return value.astimezone(timezone.utc) if value is not None else None

    def process_result_value(self, value: datetime | None, dialect):
        return value.replace(tzinfo=timezone.utc) if value is not None else None
