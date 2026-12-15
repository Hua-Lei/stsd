"""执行完成事件的订阅：把事件内容交给结果服务保存。

订阅者不做重试、不写兜底状态；保存失败就让异常冒泡，由总线记录。结果
模块不负责判断执行是否成功，只负责把执行器交回的事实落库。
"""

from __future__ import annotations

from stsd.shared.events import TaskExecCompleted

from .app import ResultsApp
from .command import RecordTaskResults


class ResultRecordingSubscriber:
    def __init__(self, results: ResultsApp) -> None:
        self._results = results

    def handle(self, event: TaskExecCompleted) -> None:
        self._results.record_task_results(
            RecordTaskResults(
                task_id=event.task_id,
                run_id=event.task_run_id,
                results=event.results,
                task_name=_text(getattr(event, "task_name", "")),
                project_version=_text(
                    getattr(event, "project_version", "")
                ),
                target_base_url=_text(
                    getattr(event, "target_base_url", "")
                ),
                env_name=_text(getattr(event, "env_name", "")),
                target_version=_text(
                    getattr(event, "target_version", "")
                ),
                testpoint_names={
                    (result.testpoint_id, result.revision_ver): name
                    for result in event.results
                    if (
                        name := _text(
                            getattr(result, "testpoint_name", "")
                        )
                    )
                },
            )
        )


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""
