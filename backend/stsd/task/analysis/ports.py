"""失败研判所需的只读端口。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ResultSnapshot:
    """一条执行结果在研判时需要的展示字段。"""

    run_id: str
    task_id: str
    task_name: str
    project_version: str
    target_base_url: str
    testpoint_id: str
    revision_ver: int
    testpoint_name: str
    status: str


class RunEvidenceReader(Protocol):
    """从结果系统读取执行结果；只返回属于指定项目的结果。"""

    def get_result(
        self,
        project_id: str,
        run_id: str,
        testpoint_id: str,
        revision_ver: int,
    ) -> ResultSnapshot | None: ...

    def get_results(
        self, project_id: str, run_id: str
    ) -> tuple[ResultSnapshot, ...] | None: ...
