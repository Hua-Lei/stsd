"""结果系统的执行完成事件订阅。"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any, TypeVar

from stsd.shared.events import TaskExecCompleted

from .command import (
    CloseRun,
    RecordAbortedExecution,
    RecordExecution,
)
from .domain.errors import ResultError
from .service_layer.ledger import close_run
from .service_layer.service import record_aborted_execution, record_execution
from .service_layer.unit_of_work import AbstractUnitOfWork

logger = logging.getLogger(__name__)

T = TypeVar("T")

# 只对“可能瞬时恢复”的失败重试（数据库锁、连接抖动）。
# ResultError 是业务结论，重试也不会改变结果，直接放弃。
_RETRY_DELAYS = (0.0, 0.2, 0.5)


class ResultRecordingSubscriber:
    """收到 TaskExecCompleted 后收尾已登记的 run。

    收尾是这条链路上唯一允许改变 run 状态的地方；失败时必须把 run 标记为
    ABORTED，不能让它永远停在 RUNNING（那会把任务锁死）。

    收尾是幂等的（守卫 UPDATE），因此可以在订阅者内部做有限次重试，
    不需要改动总线。
    """

    def __init__(
        self, uow_factory: Callable[[str], AbstractUnitOfWork]
    ) -> None:
        self._uow_factory = uow_factory

    def handle(self, event: TaskExecCompleted) -> None:
        project_id = event.project_id
        try:
            if event.error_message is not None:
                self._with_retry(
                    lambda: record_aborted_execution(
                        self._uow_factory(project_id),
                        RecordAbortedExecution(
                            project_id=project_id,
                            run_id=event.execution_id,
                            snapshot=event.snapshot,
                            error_message=event.error_message,
                            environment_name=event.environment_name,
                            base_url=event.base_url,
                            timeout_seconds=event.timeout_seconds,
                            kind=event.kind,
                            source_run_id=event.source_run_id,
                        ),
                    )
                )
                return

            if event.outcome is None:
                raise ValueError("TaskExecCompleted 缺少 outcome 和 error_message")

            self._with_retry(
                lambda: record_execution(
                    self._uow_factory(project_id),
                    RecordExecution(
                        project_id=project_id,
                        run_id=event.execution_id,
                        snapshot=event.snapshot,
                        outcome=event.outcome,
                        environment_name=event.environment_name,
                        base_url=event.base_url,
                        timeout_seconds=event.timeout_seconds,
                        kind=event.kind,
                        source_run_id=event.source_run_id,
                    ),
                )
            )
        except Exception as exc:
            logger.exception(
                "记录执行结果失败，标记为 ABORTED: %s", event.execution_id
            )
            try:
                close_run(
                    self._uow_factory(project_id),
                    CloseRun(
                        project_id=project_id,
                        run_id=event.execution_id,
                        status="ABORTED",
                        error_message=f"结果写入失败: {exc}",
                    ),
                )
            except Exception:  # 兜底失败时不要吞掉原始异常
                logger.exception("标记 ABORTED 也失败: %s", event.execution_id)
            raise

    @staticmethod
    def _with_retry(action: Callable[[], Any]) -> Any:
        last: Exception | None = None
        for delay in _RETRY_DELAYS:
            if delay:
                time.sleep(delay)
            try:
                return action()
            except ResultError:
                raise
            except Exception as exc:  # 数据库锁、连接抖动等
                last = exc
                logger.warning("收尾失败，准备重试: %s", exc)
        if last is not None:
            raise last
