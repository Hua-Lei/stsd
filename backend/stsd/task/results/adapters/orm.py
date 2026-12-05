"""SQLAlchemy 映射：runs / run_results。

一次执行一行 ``runs``；每条修订结论一行 ``run_results``。表里只保存事件
交回的事实，不保存计划快照、环境或执行器版本。
"""

from __future__ import annotations

from sqlalchemy import (
    Column,
    Enum,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import registry, relationship

from ...orm_common import UTCDateTime, enum_values
from ..domain.model import ResultStatus, RevisionResultRecord, RunRecord

metadata = MetaData()
mapper_registry = registry(metadata=metadata)

runs = Table(
    "runs",
    metadata,
    Column("run_id", String, primary_key=True),
    Column("task_id", String, nullable=False, index=True),
    Column("task_name", String, nullable=False, default=""),
    Column("project_version", String, nullable=False, default=""),
    Column("received_at", UTCDateTime, nullable=False),
)

run_results = Table(
    "run_results",
    metadata,
    Column(
        "run_id",
        String,
        ForeignKey("runs.run_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("position", Integer, nullable=False),
    Column("testpoint_id", String, nullable=False),
    Column("revision_ver", Integer, nullable=False),
    Column("testpoint_name", String, nullable=False, default=""),
    Column(
        "status",
        Enum(
            ResultStatus,
            values_callable=enum_values,
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
            name="revision_result_status",
        ),
        nullable=False,
    ),
    Column("output", Text, nullable=False, default=""),
    Column("duration_ms", Float, nullable=False, default=0.0),
    PrimaryKeyConstraint(
        "run_id", "testpoint_id", "revision_ver", name="pk_run_results"
    ),
    UniqueConstraint("run_id", "position", name="uq_run_results_position"),
)


def start_mappers() -> None:
    """装配映射。重复调用安全：已装配时直接返回。"""

    if mapper_registry.mappers:
        return
    mapper_registry.map_imperatively(RevisionResultRecord, run_results)
    mapper_registry.map_imperatively(
        RunRecord,
        runs,
        properties={
            "results": relationship(
                RevisionResultRecord,
                order_by=run_results.c.position,
                cascade="all, delete-orphan",
                lazy="selectin",
            ),
        },
    )
