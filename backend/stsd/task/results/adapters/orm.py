"""SQLAlchemy 映射：runs / run_results / run_result_evidence。

一次执行一行 ``runs``；每条修订结论一行 ``run_results``，只保存轻量结论
（含检查项与 trace 数量）；HTTP 现场证据单独一行 ``run_result_evidence``，
按 ``(run_id, testpoint_id, revision_ver)`` 按需读取，不参与列表与概览查询。
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from sqlalchemy import (
    Column,
    Connection,
    Engine,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    TypeDecorator,
    UniqueConstraint,
    delete,
    inspect,
    select,
    text,
)
from sqlalchemy.orm import registry, relationship

from stsd.shared.execution import CheckResult, HttpTrace, PerformanceMetrics

from ...orm_common import UTCDateTime, enum_values
from ..domain.model import ResultStatus, RevisionResultRecord, RunRecord

metadata = MetaData()
mapper_registry = registry(metadata=metadata)


class ChecksJSON(TypeDecorator):
    """把子检查项明细列表序列化成 TEXT；读出时还原成 CheckResult 元组。"""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        items = () if value is None else value
        return json.dumps(
            [check.to_dict() for check in items],
            ensure_ascii=False,
            separators=(',', ':'),
        )

    def process_result_value(self, value, dialect):
        if value is None:
            return ()
        return tuple(
            CheckResult.from_dict(item) for item in json.loads(value)
        )


class TracesJSON(TypeDecorator):
    """把 HTTP 现场证据序列化成 TEXT；读出时还原成 HttpTrace 元组。"""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        items = () if value is None else value
        return json.dumps(
            [trace.to_dict() for trace in items],
            ensure_ascii=False,
            separators=(',', ':'),
        )

    def process_result_value(self, value, dialect):
        if value is None:
            return ()
        return tuple(
            HttpTrace.from_dict(item) for item in json.loads(value)
        )


class PerfMetricsJSON(TypeDecorator):
    """把性能测试聚合指标序列化成 TEXT；未提供时为 NULL。"""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return json.dumps(
            value.to_dict(),
            ensure_ascii=False,
            separators=(',', ':'),
        )

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        parsed = json.loads(value)
        if not isinstance(parsed, dict):
            return None
        return PerformanceMetrics.from_dict(parsed)


runs = Table(
    "runs",
    metadata,
    Column("run_id", String, primary_key=True),
    Column("task_id", String, nullable=False, index=True),
    Column("task_name", String, nullable=False, default=""),
    Column("project_version", String, nullable=False, default=""),
    Column(
        "target_base_url",
        String,
        nullable=False,
        default="",
        server_default=text("''"),
    ),
    Column(
        "env_name",
        String,
        nullable=False,
        default="",
        server_default=text("''"),
    ),
    Column(
        "target_version",
        String,
        nullable=False,
        default="",
        server_default=text("''"),
    ),
    Column("received_at", UTCDateTime, nullable=False),
    Index("ix_runs_task_received", "task_id", "received_at"),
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
    Column(
        "checks_json",
        ChecksJSON,
        nullable=False,
        default=(),
        server_default=text("'[]'"),
    ),
    Column("trace_count", Integer, nullable=False, default=0),
    Column(
        "outcome_kind",
        String,
        nullable=False,
        default="",
        server_default=text("''"),
    ),
    Column(
        "outcome_reason",
        Text,
        nullable=False,
        default="",
        server_default=text("''"),
    ),
    Column(
        "perf_metrics_json",
        PerfMetricsJSON,
        nullable=True,
        default=None,
    ),
    PrimaryKeyConstraint(
        "run_id", "testpoint_id", "revision_ver", name="pk_run_results"
    ),
    UniqueConstraint("run_id", "position", name="uq_run_results_position"),
)

run_result_evidence = Table(
    "run_result_evidence",
    metadata,
    Column(
        "run_id",
        String,
        ForeignKey("runs.run_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("testpoint_id", String, nullable=False),
    Column("revision_ver", Integer, nullable=False),
    Column(
        "http_traces_json",
        TracesJSON,
        nullable=False,
        default=(),
        server_default=text("'[]'"),
    ),
    PrimaryKeyConstraint(
        "run_id",
        "testpoint_id",
        "revision_ver",
        name="pk_run_result_evidence",
    ),
)


def start_mappers() -> None:
    """装配映射。重复调用安全：已装配时直接返回。"""

    if mapper_registry.mappers:
        return
    mapper_registry.map_imperatively(
        RevisionResultRecord,
        run_results,
        properties={
            "checks": run_results.c.checks_json,
            "trace_count": run_results.c.trace_count,
            "perf_metrics": run_results.c.perf_metrics_json,
        },
    )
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


def upgrade_schema(engine: Engine) -> None:
    """给旧版库补上结果证据相关列。

    ``create_all`` 只建缺失的表，不会修改已存在的 ``runs`` / ``run_results``；
    旧库因此在 ORM 查询时缺列。这里按缺列补 ``ALTER TABLE``，重复执行安全。
    """

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if 'runs' not in tables or 'run_results' not in tables:
        return
    with engine.begin() as connection:
        connection.execute(
            text(
                'CREATE INDEX IF NOT EXISTS ix_runs_task_received '
                'ON runs (task_id, received_at)'
            )
        )
    run_columns = {column['name'] for column in inspector.get_columns('runs')}
    result_columns = {
        column['name'] for column in inspector.get_columns('run_results')
    }
    statements: list[str] = []
    if 'target_base_url' not in run_columns:
        statements.append(
            "ALTER TABLE runs ADD COLUMN target_base_url VARCHAR NOT NULL "
            "DEFAULT ''"
        )
    if 'env_name' not in run_columns:
        statements.append(
            "ALTER TABLE runs ADD COLUMN env_name VARCHAR NOT NULL "
            "DEFAULT ''"
        )
    if 'target_version' not in run_columns:
        statements.append(
            "ALTER TABLE runs ADD COLUMN target_version VARCHAR NOT NULL "
            "DEFAULT ''"
        )
    if 'checks_json' not in result_columns:
        statements.append(
            "ALTER TABLE run_results ADD COLUMN checks_json TEXT NOT NULL "
            "DEFAULT '[]'"
        )
    if 'trace_count' not in result_columns:
        statements.append(
            'ALTER TABLE run_results ADD COLUMN trace_count INTEGER NOT NULL '
            'DEFAULT 0'
        )
    if 'outcome_kind' not in result_columns:
        statements.append(
            "ALTER TABLE run_results ADD COLUMN outcome_kind VARCHAR NOT NULL "
            "DEFAULT ''"
        )
    if 'outcome_reason' not in result_columns:
        statements.append(
            "ALTER TABLE run_results ADD COLUMN outcome_reason TEXT NOT NULL "
            "DEFAULT ''"
        )
    if 'perf_metrics_json' not in result_columns:
        statements.append(
            'ALTER TABLE run_results ADD COLUMN perf_metrics_json TEXT'
        )
    if not statements:
        return
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


def purge_tasks(
    connection: Connection, task_ids: Sequence[str]
) -> None:
    '''按任务集合清理执行记录、结果与证据；不自行提交事务。'''

    if not task_ids:
        return
    run_ids = list(
        connection.scalars(
            select(runs.c.run_id).where(runs.c.task_id.in_(task_ids))
        )
    )
    if run_ids:
        connection.execute(
            delete(run_result_evidence).where(
                run_result_evidence.c.run_id.in_(run_ids)
            )
        )
        connection.execute(
            delete(run_results).where(
                run_results.c.run_id.in_(run_ids)
            )
        )
    connection.execute(
        delete(runs).where(runs.c.task_id.in_(task_ids))
    )
