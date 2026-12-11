"""把用例库的 ``get_testpoint_detail`` 适配成规划子模块的只读端口。

规划只关心“某个测试点当前有没有已冻结修订”和“某条引用是否仍然可读”，
并且只接受任务所属项目内的测试点。用例库的异常在这里折叠成端口的返回
形状（缺席），不跨模块抛出。

加入任务时规划需要冻结修订的修订号和标题快照，因此本适配器提供
``latest_frozen_details``；标题取自该修订的读模型，而不是测试点当前名字。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from stsd.task.planning import FrozenRevision, RevisionKey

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

    def latest_frozen_details(
        self, project_id: str, testpoint_ids: Sequence[str]
    ) -> dict[str, FrozenRevision]:
        """返回最新冻结修订的修订号与该修订的标题快照。"""

        result: dict[str, FrozenRevision] = {}
        for testpoint_id in dict.fromkeys(testpoint_ids):
            detail = self._load(testpoint_id, None)
            if self._is_frozen(detail) and self._belongs(detail, project_id):
                name = getattr(detail, "name", "")
                result[testpoint_id] = FrozenRevision(
                    revision_ver=int(detail.revision_ver),
                    name=name if isinstance(name, str) else "",
                )
        return result

    def frozen_refs(
        self, project_id: str, refs: Sequence[RevisionKey]
    ) -> set[RevisionKey]:
        return set(self.frozen_details(project_id, refs))

    def frozen_details(
        self, project_id: str, refs: Sequence[RevisionKey]
    ) -> dict[RevisionKey, FrozenRevision]:
        """按引用返回冻结修订的修订号与标题快照。"""

        result: dict[RevisionKey, FrozenRevision] = {}
        for testpoint_id, revision_ver in dict.fromkeys(refs):
            detail = self._load(testpoint_id, revision_ver)
            if (
                self._is_frozen(detail)
                and self._belongs(detail, project_id)
                and int(detail.revision_ver) == int(revision_ver)
            ):
                name = getattr(detail, "name", "")
                result[(testpoint_id, revision_ver)] = FrozenRevision(
                    revision_ver=int(detail.revision_ver),
                    name=name if isinstance(name, str) else "",
                )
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
