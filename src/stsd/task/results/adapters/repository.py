"""RunRecord / TestPointResult 仓储。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Mapping, Protocol, Sequence

from sqlalchemy import and_, func, insert, or_, select, update
from sqlalchemy.orm import Session, lazyload

from ..domain.model import (
    FinalizeResult,
    RunRecord,
    RunStatus,
    TestPointResult,
    TestPointStatus,
    utc_now,
)
from ..domain.errors import RunNotFound
from .orm import runs, testpoint_results


class RunRepository(Protocol):
    """结果模块需要的读写接口；具体实现见 SqlAlchemyRunRepository。"""

    @property
    def proj_id(self) -> str: ...

    def get(self, run_id: str) -> RunRecord | None: ...
    def add(self, run: RunRecord) -> None: ...
    def finalize(
        self, run_id: str, *, status: RunStatus, **kw: Any
    ) -> FinalizeResult: ...
    def add_results(
        self, run_id: str, results: Sequence[TestPointResult]
    ) -> None: ...
    def mark_dispatched(self, run_id: str) -> bool: ...
    def heartbeat(self, owner_id: str) -> int: ...
    def heartbeat_run(self, run_id: str, owner_id: str) -> bool: ...
    def begin_execution(self, run_id: str, owner_id: str) -> bool: ...
    def cancel_requested(self, run_id: str) -> bool: ...
    def request_cancel(self, run_id: str) -> bool: ...
    def active_execution(self, task_id: str) -> dict[str, Any] | None: ...
    def close_stale_runs(
        self, message: str, heartbeat_ttl_seconds: float = 60.0
    ) -> int: ...
    def close_timed_out(
        self,
        *,
        heartbeat_ttl_seconds: float,
        stale_seconds: float,
        task_id: str | None = None,
    ) -> int: ...
    def header(self, run_id: str) -> dict[str, Any] | None: ...
    def headers(self, run_ids: Sequence[str]) -> dict[str, dict[str, Any]]: ...
    def result_rows(self, run_ids: Sequence[str]) -> list[dict[str, Any]]: ...
    def task_statuses(self, task_ids: Sequence[str]) -> dict[str, str]: ...
    def task_successes(self, task_ids: Sequence[str]) -> dict[str, str]: ...
    def latest_item_execrec(
        self, task_id: str, revisions: Mapping[str, int]
    ) -> dict[str, dict[str, Any]]: ...
    def list_runs(self, *, task_id: str | None = None, limit: int = 50) -> list[RunRecord]: ...
    def latest_result_details(
        self, testpoint_ids: Sequence[str]
    ) -> dict[str, dict[str, Any]]: ...
    def duration_samples(
        self, testpoint_ids: Sequence[str], *, since: datetime
    ) -> dict[str, list[float]]: ...


class SqlAlchemyRunRepository:
    """RunRecord 仓储；``proj_id=None`` 表示不限定项目（仅维护/按 id 读取）。"""

    def __init__(self, session: Session, proj_id: str | None) -> None:
        self._session = session
        self._proj_id = proj_id

    @property
    def proj_id(self) -> str | None:
        return self._proj_id

    def _project_condition(self):
        return (
            runs.c.proj_id == self._proj_id
            if self._proj_id is not None
            else None
        )

    # ------------------------------------------------------------------ RunRecord
    def get(self, run_id: str) -> RunRecord | None:
        """读取 RunRecord 及完整结果；绑定项目时跨项目视为不存在。"""

        run = self._session.get(RunRecord, run_id)
        if run is None:
            return None
        if self._proj_id is not None and run.proj_id != self._proj_id:
            return None
        return run

    def add(self, run: RunRecord) -> None:
        if self._proj_id is not None and run.proj_id != self._proj_id:
            raise RunNotFound(run.run_id)
        self._session.add(run)
        self._session.flush()

    def list_runs(self, *, task_id: str | None = None, limit: int = 50) -> list[RunRecord]:
        """按开始时间倒序列出 RunRecord；默认不加载逐条结果。"""

        stmt = select(RunRecord)
        condition = self._project_condition()
        if condition is not None:
            stmt = stmt.where(condition)
        if task_id is not None:
            stmt = stmt.where(runs.c.task_id == task_id)
        stmt = stmt.order_by(runs.c.started_at.desc()).limit(max(1, limit))
        # 列表页只读 summary，不主动加载逐条结果和步骤证据。
        stmt = stmt.options(lazyload(RunRecord.results))
        return list(self._session.scalars(stmt))

    # ------------------------------------------------------------ 两段式收尾
    def finalize(
        self,
        run_id: str,
        *,
        status: RunStatus,
        summary: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> FinalizeResult:
        """把 RUNNING 收尾为终态；守卫条件保证只成功一次。

        返回三态，调用方据此决定“正常收尾 / 忽略重复 / 告警”：

        * ``UPDATED``：本次调用赢得了状态转换；
        * ``ALREADY_FINAL``：这条 run 已收过尾（重复投递或已被清理）；
        * ``NOT_FOUND``：项目内根本没有这条记录——调用方漏了 ``reserve``，
          属于接线错误，不能静默忽略。
        """

        values: dict[str, Any] = {
            "status": status,
            "finished_at": utc_now(),
        }
        if summary is not None:
            values["summary"] = summary
        if error_message is not None:
            values["error_message"] = error_message

        conditions = [runs.c.run_id == run_id, runs.c.status == RunStatus.RUNNING]
        project_condition = self._project_condition()
        if project_condition is not None:
            conditions.append(project_condition)
        result = self._session.execute(
            update(runs).where(*conditions).values(**values)
        )
        if result.rowcount == 1:
            return FinalizeResult.UPDATED

        exists_conditions = [runs.c.run_id == run_id]
        if project_condition is not None:
            exists_conditions.append(project_condition)
        exists = self._session.execute(
            select(runs.c.run_id).where(*exists_conditions)
        ).first()
        return (
            FinalizeResult.ALREADY_FINAL
            if exists is not None
            else FinalizeResult.NOT_FOUND
        )

    def add_results(
        self, run_id: str, results: Sequence[TestPointResult]
    ) -> None:
        """证据与收尾同事务写入；调用前必须已经赢得 ``finalize``。

        用 Core INSERT 而不是 ``session.add_all``：``TestPointResult`` 上没有
        ``run_id`` 属性（它由 relationship 维护），单独插入时外键会是 NULL。
        """

        if not results:
            return
        rows = [
            {
                "run_id": run_id,
                "seq": result.seq,
                "testpoint_id": result.testpoint_id,
                "revision_ver": result.revision_ver,
                "content_hash": result.content_hash,
                "title": result.title,
                "status": result.status,
                "error_type": result.error_type,
                "message": result.message,
                "duration_ms": result.duration_ms,
                "testpoint_snapshot": result.testpoint_snapshot,
                "steps": result.steps,
                "started_at": result.started_at,
                "finished_at": result.finished_at,
            }
            for result in results
        ]
        self._session.execute(insert(testpoint_results), rows)

    def mark_dispatched(self, run_id: str) -> bool:
        """记录“事件已经成功入队”；失败不影响执行本身。

        不加 ``status='RUNNING'`` 条件：执行可能很快，事件被消费、run 已经
        收尾之后，这里才执行。同时刷新心跳。
        """

        result = self._session.execute(
            update(runs)
            .where(
                runs.c.run_id == run_id,
                runs.c.proj_id == self._proj_id,
                runs.c.dispatched_at.is_(None),
            )
            .values(dispatched_at=utc_now(), heartbeat_at=utc_now())
        )
        return result.rowcount == 1

    # ------------------------------------------------------------ 归属与心跳
    def heartbeat(self, owner_id: str) -> int:
        """刷新本进程名下所有 RUNNING 的心跳（可跨项目）。"""

        conditions = [
            runs.c.status == RunStatus.RUNNING,
            runs.c.owner_id == owner_id,
        ]
        project_condition = self._project_condition()
        if project_condition is not None:
            conditions.append(project_condition)
        result = self._session.execute(
            update(runs).where(*conditions).values(heartbeat_at=utc_now())
        )
        return result.rowcount

    def heartbeat_run(self, run_id: str, owner_id: str) -> bool:
        """刷新单条执行的心跳；返回 False 表示它已不属于本进程/已结束。"""

        result = self._session.execute(
            update(runs)
            .where(
                runs.c.run_id == run_id,
                runs.c.proj_id == self._proj_id,
                runs.c.owner_id == owner_id,
                runs.c.status == RunStatus.RUNNING,
            )
            .values(heartbeat_at=utc_now())
        )
        return result.rowcount == 1

    def begin_execution(self, run_id: str, owner_id: str) -> bool:
        """执行器真正开始：记录开始时间并刷新心跳。

        返回 False 表示这条 run 已不属于本进程、或已不在 RUNNING（被取消/回收）。
        """

        result = self._session.execute(
            update(runs)
            .where(
                runs.c.run_id == run_id,
                runs.c.proj_id == self._proj_id,
                runs.c.owner_id == owner_id,
                runs.c.status == RunStatus.RUNNING,
            )
            .values(executor_started_at=utc_now(), heartbeat_at=utc_now())
        )
        return result.rowcount == 1

    def cancel_requested(self, run_id: str) -> bool:
        row = self._session.execute(
            select(runs.c.cancel_requested_at).where(
                runs.c.run_id == run_id, runs.c.proj_id == self._proj_id
            )
        ).first()
        return bool(row is not None and row[0] is not None)

    def request_cancel(self, run_id: str) -> bool:
        result = self._session.execute(
            update(runs)
            .where(
                runs.c.run_id == run_id,
                runs.c.proj_id == self._proj_id,
                runs.c.status == RunStatus.RUNNING,
            )
            .values(cancel_requested_at=utc_now())
        )
        return result.rowcount == 1

    def active_execution(self, task_id: str) -> dict[str, Any] | None:
        """当前任务上正在跑/排队的那条执行，用于 TaskBusy 的详细信息。"""

        row = self._session.execute(
            select(
                runs.c.run_id,
                runs.c.started_at,
                runs.c.executor_started_at,
                runs.c.dispatched_at,
            )
            .where(
                runs.c.proj_id == self._proj_id,
                runs.c.task_id == task_id,
                runs.c.status == RunStatus.RUNNING,
            )
            .order_by(runs.c.started_at.desc())
            .limit(1)
        ).mappings().first()
        if row is None:
            return None
        return {
            "run_id": row["run_id"],
            "started_at": row["started_at"].isoformat()
            if row["started_at"] is not None
            else None,
            # 执行器还没开始就属于“排队中”；与派生状态的口径保持一致。
            "queued": row["executor_started_at"] is None,
        }

    def close_stale_runs(
        self, message: str, heartbeat_ttl_seconds: float = 60.0
    ) -> int:
        """启动清理：只回收**所属进程已失联**的 RUNNING。

        判定依据是心跳，而不是“有没有 RUNNING”：多进程部署时，其他存活
        进程正在跑的执行有新鲜心跳，不能被清掉。没有心跳的旧数据
        （迁移前写入）视为失联。
        """

        now = utc_now()
        conditions = [
            runs.c.status == RunStatus.RUNNING,
            or_(
                runs.c.heartbeat_at.is_(None),
                runs.c.heartbeat_at
                <= now - timedelta(seconds=heartbeat_ttl_seconds),
            ),
        ]
        project_condition = self._project_condition()
        if project_condition is not None:
            conditions.append(project_condition)
        result = self._session.execute(
            update(runs)
            .where(*conditions)
            .values(
                status=RunStatus.ABORTED,
                finished_at=now,
                error_message=message,
            )
        )
        return result.rowcount

    def close_timed_out(
        self,
        *,
        heartbeat_ttl_seconds: float,
        stale_seconds: float,
        task_id: str | None = None,
    ) -> int:
        """回收卡住的执行（按项目过滤，可选按任务过滤）。

        1. **失联**：心跳为空或超过 TTL——所属进程已经崩溃/被杀；
        2. **绝对超时**：``started_at`` 超过很长阈值——进程还活着但执行永远
           结束不了，作为兜底。

        阈值不用单请求的 ``timeout_seconds``：它只约束一次 HTTP 请求，
        不是整次执行的预算，用它会误杀正常的长清单。
        """

        now = utc_now()
        scope = [runs.c.status == RunStatus.RUNNING]
        project_condition = self._project_condition()
        if project_condition is not None:
            scope.append(project_condition)
        if task_id is not None:
            scope.append(runs.c.task_id == task_id)

        lost = self._session.execute(
            update(runs)
            .where(
                *scope,
                or_(
                    runs.c.heartbeat_at.is_(None),
                    runs.c.heartbeat_at
                    <= now - timedelta(seconds=heartbeat_ttl_seconds),
                ),
            )
            .values(
                status=RunStatus.ABORTED,
                finished_at=now,
                error_message="所属进程失联，执行被回收",
            )
        ).rowcount

        stale = self._session.execute(
            update(runs)
            .where(
                *scope,
                runs.c.started_at <= now - timedelta(seconds=stale_seconds),
            )
            .values(
                status=RunStatus.ABORTED,
                finished_at=now,
                error_message="执行超时，未在预期时间内结束",
            )
        ).rowcount

        return lost + stale

    # ------------------------------------------------------------ 读模型投影
    def header(self, run_id: str) -> dict[str, Any] | None:
        """只读 run 头部，不加载任何证据。"""

        stmt = select(runs).where(
            runs.c.run_id == run_id, runs.c.proj_id == self._proj_id
        )
        row = self._session.execute(stmt).mappings().first()
        return _header_dict(row) if row is not None else None

    def headers(self, run_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        """批量读 run 头部，供对比做可比性校验。"""

        ids = list(dict.fromkeys(run_ids))
        if not ids:
            return {}
        stmt = select(runs).where(
            runs.c.run_id.in_(ids), runs.c.proj_id == self._proj_id
        )
        return {
            str(row["run_id"]): _header_dict(row)
            for row in self._session.execute(stmt).mappings()
        }

    def result_rows(self, run_ids: Sequence[str]) -> list[dict[str, Any]]:
        """只取比较/列表所需的列，不读 steps 与用例快照。"""

        ids = list(dict.fromkeys(run_ids))
        if not ids:
            return []
        stmt = (
            select(
                testpoint_results.c.run_id,
                testpoint_results.c.seq,
                testpoint_results.c.testpoint_id,
                testpoint_results.c.revision_ver,
                testpoint_results.c.content_hash,
                testpoint_results.c.title,
                testpoint_results.c.status,
                testpoint_results.c.error_type,
                testpoint_results.c.message,
                testpoint_results.c.duration_ms,
            )
            .where(testpoint_results.c.run_id.in_(ids))
            .order_by(testpoint_results.c.run_id, testpoint_results.c.seq)
        )
        return [
            {
                "run_id": row.run_id,
                "seq": row.seq,
                "testpoint_id": row.testpoint_id,
                "revision_ver": row.revision_ver,
                "content_hash": row.content_hash,
                "title": row.title,
                "status": _enum_value(row.status),
                "error_type": row.error_type,
                "message": row.message,
                "duration_ms": row.duration_ms,
            }
            for row in self._session.execute(stmt)
        ]

    def task_statuses(self, task_ids: Sequence[str]) -> dict[str, str]:
        """派生任务执行状态：最近一条 run 的 status。

        已派发但执行器尚未开始的 RUNNING 显示为 ``QUEUED``：总线是串行的，
        任务会先排队，这个状态让用户能看到“已接受、等待执行”。
        """

        ids = list(dict.fromkeys(task_ids))
        if not ids:
            return {}
        rn = func.row_number().over(
            partition_by=runs.c.task_id,
            order_by=(runs.c.started_at.desc(), runs.c.run_id.desc()),
        ).label("rn")
        recent = (
            select(
                runs.c.task_id,
                runs.c.status,
                runs.c.executor_started_at,
                rn,
            )
            .where(runs.c.proj_id == self._proj_id, runs.c.task_id.in_(ids))
            .subquery()
        )
        stmt = select(
            recent.c.task_id,
            recent.c.status,
            recent.c.executor_started_at,
        ).where(recent.c.rn == 1)
        return {
            str(row.task_id): _display_status(
                row.status, row.executor_started_at
            )
            for row in self._session.execute(stmt)
        }

    def task_successes(self, task_ids: Sequence[str]) -> dict[str, str]:
        """每个任务最近一次 ``SUCCEEDED`` 的时间；用于区分“最近执行”与“最近成功”。"""

        ids = list(dict.fromkeys(task_ids))
        if not ids:
            return {}
        rn = func.row_number().over(
            partition_by=runs.c.task_id,
            order_by=(runs.c.started_at.desc(), runs.c.run_id.desc()),
        ).label("rn")
        recent = (
            select(runs.c.task_id, runs.c.started_at, rn)
            .where(
                runs.c.proj_id == self._proj_id,
                runs.c.task_id.in_(ids),
                runs.c.status == RunStatus.SUCCEEDED,
            )
            .subquery()
        )
        stmt = select(recent.c.task_id, recent.c.started_at).where(
            recent.c.rn == 1
        )
        return {
            str(row.task_id): row.started_at.isoformat()
            for row in self._session.execute(stmt)
            if row.started_at is not None
        }

    def latest_item_execrec(
        self, task_id: str, revisions: Mapping[str, int]
    ) -> dict[str, dict[str, Any]]:
        """本任务内、指定修订的最近一次条目执行记录。

        ``revisions`` 是 ``{testpoint_id: revision_ver}``；只匹配对应的
        ``(testpoint_id, revision_ver)`` 组合，避免同任务其它修订的结果混入。
        只统计有条目证据的已完成执行（``SUCCEEDED`` / ``FAILED``）；
        取消或失联回收的 ``ABORTED`` 不产生条目结果，只在任务级体现。
        """

        pairs = [
            (str(testpoint_id), int(revision_ver))
            for testpoint_id, revision_ver in revisions.items()
        ]
        if not pairs:
            return {}
        pair_filter = or_(
            *[
                and_(
                    testpoint_results.c.testpoint_id == testpoint_id,
                    testpoint_results.c.revision_ver == revision_ver,
                )
                for testpoint_id, revision_ver in pairs
            ]
        )

        def _window(*, only_passed: bool):
            partition = testpoint_results.c.testpoint_id
            rn = func.row_number().over(
                partition_by=partition,
                order_by=(runs.c.started_at.desc(), runs.c.run_id.desc()),
            ).label("rn")
            conditions = [
                runs.c.proj_id == self._proj_id,
                runs.c.task_id == task_id,
                runs.c.status.in_(
                    [RunStatus.SUCCEEDED, RunStatus.FAILED]
                ),
                pair_filter,
            ]
            if only_passed:
                conditions.append(
                    testpoint_results.c.status == TestPointStatus.PASSED
                )
            subq = (
                select(
                    testpoint_results.c.testpoint_id,
                    testpoint_results.c.revision_ver,
                    testpoint_results.c.content_hash,
                    testpoint_results.c.status,
                    testpoint_results.c.error_type,
                    testpoint_results.c.duration_ms,
                    runs.c.started_at,
                    rn,
                )
                .join(runs, testpoint_results.c.run_id == runs.c.run_id)
                .where(*conditions)
                .subquery()
            )
            return self._session.execute(
                select(subq).where(subq.c.rn == 1)
            ).all()

        latest = {row.testpoint_id: row for row in _window(only_passed=False)}
        passed = {row.testpoint_id: row for row in _window(only_passed=True)}

        return {
            str(testpoint_id): {
                "status": _enum_value(row.status),
                "error_type": row.error_type,
                "duration_ms": row.duration_ms,
                "run_at": row.started_at.isoformat()
                if row.started_at is not None
                else None,
                "revision_ver": row.revision_ver,
                "content_hash": row.content_hash,
                "last_success_at": (
                    passed[testpoint_id].started_at.isoformat()
                    if testpoint_id in passed
                    and passed[testpoint_id].started_at is not None
                    else None
                ),
            }
            for testpoint_id, row in latest.items()
        }

    # ------------------------------------------------------------ 结果查询
    def latest_result_details(
        self, testpoint_ids: Sequence[str]
    ) -> dict[str, dict[str, Any]]:
        """每个 testpoint_id 在全项目范围内最近一次的结果明细。

        与 ``latest_item_execrec`` 的区别：这里按项目取，跨任务；供 Planning 的
        preview 判断“这条用例最近在项目里被验证成什么样”，包括项目版本。
        """

        ids = list(dict.fromkeys(testpoint_ids))
        if not ids:
            return {}
        stmt = (
            select(
                testpoint_results.c.testpoint_id,
                testpoint_results.c.revision_ver,
                testpoint_results.c.content_hash,
                testpoint_results.c.status,
                testpoint_results.c.duration_ms,
                runs.c.project_version,
                runs.c.started_at,
            )
            .join(runs, testpoint_results.c.run_id == runs.c.run_id)
            .where(
                runs.c.proj_id == self._proj_id,
                testpoint_results.c.testpoint_id.in_(ids),
            )
            .order_by(runs.c.started_at.desc(), runs.c.run_id.desc())
        )
        latest: dict[str, dict[str, Any]] = {}
        for row in self._session.execute(stmt):
            latest.setdefault(
                str(row.testpoint_id),
                {
                    "testpoint_id": str(row.testpoint_id),
                    "revision_ver": row.revision_ver,
                    "content_hash": row.content_hash,
                    "status": _enum_value(row.status),
                    "duration_ms": row.duration_ms,
                    "project_version": row.project_version,
                    "run_at": row.started_at.isoformat()
                    if row.started_at is not None
                    else None,
                },
            )
        return latest

    def duration_samples(
        self, testpoint_ids: Sequence[str], *, since: datetime
    ) -> dict[str, list[float]]:
        """窗口内每个测试点的耗时样本（只有真正跑完的执行才计入）。"""

        ids = list(dict.fromkeys(testpoint_ids))
        if not ids:
            return {}
        stmt = (
            select(
                testpoint_results.c.testpoint_id,
                testpoint_results.c.duration_ms,
            )
            .join(runs, testpoint_results.c.run_id == runs.c.run_id)
            .where(
                runs.c.proj_id == self._proj_id,
                runs.c.status.in_([RunStatus.SUCCEEDED, RunStatus.FAILED]),
                runs.c.started_at >= since,
                testpoint_results.c.testpoint_id.in_(ids),
            )
        )
        samples: dict[str, list[float]] = {}
        for row in self._session.execute(stmt):
            samples.setdefault(str(row.testpoint_id), []).append(
                float(row.duration_ms)
            )
        return samples


def _enum_value(value: Any) -> str:
    """枚举列读出后统一转成字符串，读模型里不出现 Python 枚举。"""

    return value.value if hasattr(value, "value") else str(value)


def _display_status(status: Any, executor_started_at: Any) -> str:
    """RUNNING 但执行器还没开始 → QUEUED（已接受，等待执行）。"""

    value = _enum_value(status)
    if value == RunStatus.RUNNING.value and executor_started_at is None:
        return "QUEUED"
    return value


def _header_dict(row: Any) -> dict[str, Any]:
    """把 runs 行转成 read model；时间是 ISO 字符串。"""

    return {
        "run_id": row["run_id"],
        "proj_id": row["proj_id"],
        "task_id": row["task_id"],
        "plan_rev": row["plan_rev"],
        "plan_content_hash": row["plan_content_hash"],
        "project_version": row["project_version"],
        "kind": _enum_value(row["kind"]),
        "status": _enum_value(row["status"]),
        "environment_name": row["environment_name"],
        "base_url": row["base_url"],
        "timeout_seconds": row["timeout_seconds"],
        "executor_version": row["executor_version"],
        "source_run_id": row["source_run_id"],
        "started_at": row["started_at"].isoformat()
        if row["started_at"] is not None
        else None,
        "finished_at": row["finished_at"].isoformat()
        if row["finished_at"] is not None
        else None,
        "dispatched_at": row["dispatched_at"].isoformat()
        if row["dispatched_at"] is not None
        else None,
        "executor_started_at": row["executor_started_at"].isoformat()
        if row["executor_started_at"] is not None
        else None,
        "cancel_requested_at": row["cancel_requested_at"].isoformat()
        if row["cancel_requested_at"] is not None
        else None,
        "owner_id": row["owner_id"],
        "summary": dict(row["summary"]) if row["summary"] else {},
        "error_message": row["error_message"],
    }
