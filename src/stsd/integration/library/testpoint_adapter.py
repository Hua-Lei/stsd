"""把真实用例库的 ``get_testpoint_detail`` 适配成 TaskList 的端口。

真实用例库和 TaskList 使用同一套术语：``testpoint_id``、``revision_ver``。
本适配器不再做字段改名，只把读模型折叠成 TaskList 的 DTO。

用法（在组合根中）：

    from stsd.library import GetTestPointDetail

    adapter = LibraryTestPointAdapter(
        lambda testpoint_id, revision_ver: app.library.get_testpoint_detail(
            GetTestPointDetail(
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
            )
        )
    )

适配器不 import 真实用例库；调用方负责把 LibraryApp 的方法包装成
``get_testpoint_detail(testpoint_id, revision_ver)``。
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Sequence
from typing import Any

from stsd.task.planning import (
    RevisionKey,
    RevisionOutcome,
    RevisionRecord,
    TestPointBrief,
)

# 真实用例库错误对象只暴露 code；这里按 code 折叠成 TaskList 的错误语义。
_NOT_FOUND_CODES = {"NODE_NOT_FOUND", "NODE_DELETED", "NOT_A_TESTPOINT"}
_NO_FROZEN_CODES = {"REVISION_NOT_FOUND"}


class LibraryTestPointAdapter:
    """用真实用例库读模型实现 ``TestPointLibraryPort``。"""

    def __init__(
        self,
        get_testpoint_detail: Callable[[str, int | None], Any],
    ) -> None:
        self._get_detail = get_testpoint_detail

    # ------------------------------------------------------------------ Port
    def get_testpoint_briefs(
        self, testpoint_ids: Sequence[str]
    ) -> dict[str, TestPointBrief]:
        """只为“存在且未删除、且有已冻结修订”的测试点返回 brief。"""

        briefs: dict[str, TestPointBrief] = {}
        for testpoint_id in dict.fromkeys(testpoint_ids):
            detail, _ = self._load(testpoint_id, None)
            if (
                detail is None
                or detail.testpoint_deleted
                or detail.status != "frozen"
            ):
                continue
            briefs[testpoint_id] = TestPointBrief(
                testpoint_id=testpoint_id,
                title=str(detail.name),
            )
        return briefs

    def resolve_revisions(
        self, testpoint_ids: Sequence[str], project_version: str
    ) -> dict[str, RevisionOutcome]:
        """解析到该测试点最新的已冻结修订。

        真实用例库的 ``proj_ver`` 是描述性字段，不参与修订标识；Task 规格
        规定任务的目标版本与所加入修订不要求一致，因此这里不使用
        ``project_version`` 过滤修订。
        """

        outcomes: dict[str, RevisionOutcome] = {}
        for testpoint_id in dict.fromkeys(testpoint_ids):
            detail, code = self._load(testpoint_id, None)
            if detail is None:
                outcomes[testpoint_id] = RevisionOutcome(
                    code=code or "TESTPOINT_NOT_FOUND"
                )
            elif detail.testpoint_deleted:
                outcomes[testpoint_id] = RevisionOutcome(code="TESTPOINT_NOT_FOUND")
            elif detail.status != "frozen":
                outcomes[testpoint_id] = RevisionOutcome(
                    code="NO_APPLICABLE_REVISION"
                )
            else:
                outcomes[testpoint_id] = RevisionOutcome(
                    revision=self._revision_from_detail(detail)
                )
        return outcomes

    def get_revisions(
        self, refs: Sequence[RevisionKey]
    ) -> dict[RevisionKey, RevisionRecord | None]:
        """精确查找已冻结修订；草稿、删除或不存在都返回 None。"""

        result: dict[RevisionKey, RevisionRecord | None] = {}
        for ref in refs:
            detail, _ = self._load(ref[0], ref[1])
            if (
                detail is None
                or detail.testpoint_deleted
                or detail.status != "frozen"
            ):
                result[ref] = None
            else:
                result[ref] = self._revision_from_detail(detail)
        return result

    def get_testpoint_payload(
        self, testpoint_id: str, revision_ver: int
    ) -> Any | None:
        """返回真实用例库保存的实现正文。

        实现格式尚未约定，因此这里原样返回 ``implementation``；
        TaskList 只用它计算内容指纹，执行器能否执行由执行器适配层决定。
        """

        detail, _ = self._load(testpoint_id, revision_ver)
        if (
            detail is None
            or detail.testpoint_deleted
            or detail.status != "frozen"
        ):
            return None
        return copy.deepcopy(getattr(detail, "implementation", None))

    # ---------------------------------------------------------------- 内部
    def _load(
        self, testpoint_id: str, revision_ver: int | None
    ) -> tuple[Any | None, str | None]:
        try:
            return self._get_detail(testpoint_id, revision_ver), None
        except Exception as exc:
            code = getattr(exc, "code", None)
            if code in _NOT_FOUND_CODES:
                return None, "TESTPOINT_NOT_FOUND"
            if code in _NO_FROZEN_CODES:
                return None, "NO_APPLICABLE_REVISION"
            raise

    @staticmethod
    def _revision_from_detail(detail: Any) -> RevisionRecord:
        return RevisionRecord(
            testpoint_id=str(detail.testpoint_id),
            revision_ver=int(detail.revision_ver),
            title=str(detail.name),
        )
