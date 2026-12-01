"""把用例库的 ``get_testpoint_detail`` 适配成规划子模块的只读端口。

规划只关心“某个测试点当前有没有已冻结修订”和“某条引用是否仍然可读”，
并且只接受任务所属项目内的测试点。用例库的异常在这里折叠成端口的返回
形状（缺席），不跨模块抛出。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from stsd.task.planning import RevisionKey

# 真实用例库错误对象只暴露 code；这里按 code 折叠成“该事实不存在”。
_NOT_FOUND_CODES = {"NODE_NOT_FOUND", "NODE_DELETED", "NOT_A_TESTPOINT"}
_NO_FROZEN_CODES = {"REVISION_NOT_FOUND"}


class LibraryTestPointAdapter:
    """用真实用例库读模型实现 ``TestPointCatalog``。"""

    def __init__(
        self,
        get_testpoint_detail: Callable[[str, int | None], Any],
    ) -> None:
        self._get_detail = get_testpoint_detail

    def latest_frozen(
        self, project_id: str, testpoint_ids: Sequence[str]
    ) -> dict[str, int]:
        result: dict[str, int] = {}
        for testpoint_id in dict.fromkeys(testpoint_ids):
            detail = self._load(testpoint_id, None)
            if self._is_frozen(detail) and self._belongs(detail, project_id):
                result[testpoint_id] = int(detail.revision_ver)
        return result

    def frozen_refs(
        self, project_id: str, refs: Sequence[RevisionKey]
    ) -> set[RevisionKey]:
        result: set[RevisionKey] = set()
        for testpoint_id, revision_ver in refs:
            detail = self._load(testpoint_id, revision_ver)
            if (
                self._is_frozen(detail)
                and self._belongs(detail, project_id)
                and int(detail.revision_ver) == int(revision_ver)
            ):
                result.add((testpoint_id, revision_ver))
        return result

    def _load(self, testpoint_id: str, revision_ver: int | None) -> Any | None:
        try:
            return self._get_detail(testpoint_id, revision_ver)
        except Exception as exc:
            code = getattr(exc, "code", None)
            if code in _NOT_FOUND_CODES or code in _NO_FROZEN_CODES:
                return None
            raise

    @staticmethod
    def _is_frozen(detail: Any | None) -> bool:
        return (
            detail is not None
            and not bool(detail.testpoint_deleted)
            and detail.status == "frozen"
        )

    @staticmethod
    def _belongs(detail: Any, project_id: str) -> bool:
        return str(detail.project_id) == project_id
