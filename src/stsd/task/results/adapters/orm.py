"""SQLAlchemy 映射：runs / testpoint_results。

与 tasklist、library 使用同一套 imperative mapping 约定。步骤证据是只读快照，
整体存 JSON；RunRecord 与 TestPointResult 的汇总字段单独列，列表查询不必加载全部步骤。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import (Column, Enum, Float, ForeignKey, Index, Integer, JSON,
                        MetaData, String, Table, Text, TypeDecorator,
                        UniqueConstraint, text)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import registry, relationship

from ...orm_common import UTCDateTime, enum_values
from ..domain.model import (
    RunKind,
    RunRecord,
    RunStatus,
    StepResult,
    TestPointResult,
    TestPointStatus,
)

metadata = MetaData()
mapper_registry = registry(metadata=metadata)


class StepResultsJSON(TypeDecorator):
    """把 tuple[StepResult] 存成 JSON 列表，读回时还原为值对象。"""

    impl = JSON
    cache_ok = True

    def process_bind_param(self, value: tuple[StepResult, ...] | None, dialect):
        if value is None:
            return []
        return [step.to_dict() if isinstance(step, StepResult) else step for step in value]

    def process_result_value(self, value: list[dict[str, Any]] | None, dialect):
        return tuple(StepResult.from_dict(item) for item in (value or []))


runs = Table(
    'runs', metadata,
    Column('run_id', String, primary_key=True),
    Column('proj_id', String, nullable=False, index=True),
    Column('task_id', String, nullable=False, index=True),
    Column('plan_rev', Integer, nullable=False),
    Column('plan_content_hash', String),
    Column('project_version', String, nullable=False),
    Column('kind', Enum(RunKind, values_callable=enum_values, native_enum=False,
                        validate_strings=True, create_constraint=True,
                        name='run_kind'), nullable=False),
    Column('status', Enum(RunStatus, values_callable=enum_values, native_enum=False,
                          validate_strings=True, create_constraint=True,
                          name='run_status'), nullable=False),
    Column('environment_name', String, nullable=False),
    Column('base_url', String, nullable=False),
    Column('timeout_seconds', Float, nullable=False),
    Column('executor_version', String, nullable=False),
    Column('source_run_id', String),
    Column('started_at', UTCDateTime, nullable=False),
    Column('finished_at', UTCDateTime),
    # 事件成功入队的时刻；NULL 表示登记后事件还没派发出去。
    Column('dispatched_at', UTCDateTime),
    # 执行归属与心跳；多进程部署时用来判断所属进程是否失联。
    Column('owner_id', String),
    Column('heartbeat_at', UTCDateTime),
    # 执行器真正开始执行的时刻；NULL 且已派发表示“排队中”。
    Column('executor_started_at', UTCDateTime),
    # 用户请求取消的时刻；执行器在测试点之间检查。
    Column('cancel_requested_at', UTCDateTime),
    Column('summary', JSON, nullable=False),
    Column('error_message', Text),
)

testpoint_results = Table(
    'testpoint_results', metadata,
    Column('run_id', String, ForeignKey('runs.run_id', ondelete='CASCADE'),
           primary_key=True),
    Column('seq', Integer, primary_key=True),
    Column('testpoint_id', String, nullable=False),
    Column('revision_ver', Integer, nullable=False),
    Column('content_hash', String, nullable=False),
    Column('title', String, nullable=False),
    Column('status', Enum(TestPointStatus, values_callable=enum_values, native_enum=False,
                          validate_strings=True, create_constraint=True,
                          name='testpoint_status'), nullable=False),
    Column('error_type', String),
    Column('message', Text),
    Column('duration_ms', Float, nullable=False),
    Column('testpoint_snapshot', JSON, nullable=False),
    Column('steps', StepResultsJSON, nullable=False),
    Column('started_at', UTCDateTime, nullable=False),
    Column('finished_at', UTCDateTime, nullable=False),
    UniqueConstraint('run_id', 'testpoint_id', name='uq_testpoint_results_run_testpoint'),
    UniqueConstraint('run_id', 'seq', name='uq_testpoint_results_run_seq'),
)

# 同一任务在任一时刻最多一条 RUNNING。判定与写入是同一条 INSERT，
# 不存在“先查再写”的时间窗口；并发冲突时数据库直接拒绝。
running_index = Index(
    'uq_runs_running_per_task',
    runs.c.task_id,
    unique=True,
    sqlite_where=text("status = 'RUNNING'"),
    postgresql_where=text("status = 'RUNNING'"),
)

# 派生“最近一次执行状态”和按时间取最近结果都依赖这个顺序。
Index('ix_runs_tasklist_started', runs.c.task_id, runs.c.started_at)

# 心跳扫描按状态与心跳时间过滤。
Index('ix_runs_status_heartbeat', runs.c.status, runs.c.heartbeat_at)


def start_mappers() -> None:
    """建立 RunRecord / TestPointResult 的 imperative mapping。

    步骤证据以 JSON 整体存入 testpoint_results.steps；列表查询只需 summary。
    """

    global _mappers_started
    if _mappers_started:
        return
    mapper_registry.map_imperatively(TestPointResult, testpoint_results)
    mapper_registry.map_imperatively(
        RunRecord, runs,
        properties={
            'results': relationship(
                TestPointResult,
                order_by=testpoint_results.c.seq,
                cascade='all, delete-orphan',
                lazy='selectin',
            ),
        },
    )
    _mappers_started = True


def init_db(engine: Engine) -> None:
    """建表；旧库不会自动迁移，需要删除重建或手工加列。

    ``metadata.create_all`` 只为新表建索引，不会给已存在的表补建；
    因此这里对 ``runs`` 的索引再显式 ``checkfirst`` 一次。
    """

    metadata.create_all(engine)
    for index in runs.indexes:
        index.create(engine, checkfirst=True)


_mappers_started = False
