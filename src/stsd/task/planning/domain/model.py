"""任务上下文领域模型：Task（身份/元数据）与 Planning（计划）。

- ``Task``：任务的稳定身份与元数据（项目、版本、标题、来源、复制模式）；
- ``Planning``：计划的执行状态与条目（DRAFT/LOCKED、rev、内容指纹、items）；
- ``PlanItem`` / ``TestPointRef``：计划内条目与冻结的用例引用；
- 一次执行的记录不在这里，见 ``task/results``。

两个聚合共享 ``task_id``，但各自有独立的状态机与事务边界；Task 不持有
Planning 的证据或执行历史。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Self

from ...common import new_id, to_iso, utc_now

from .errors import (
    DuplicateItem,
    EmptyPlan,
    InvalidArgument,
    TaskLocked,
    ProjectVersionMissing,
)
from .hashing import compute_plan_content_hash
from .versioning import normalize_software_version


class Status(StrEnum):
    DRAFT = "DRAFT"
    LOCKED = "LOCKED"


class CopyMode(StrEnum):
    RERESOLVE = "RERESOLVE"
    PINNED = "PINNED"


def new_execution_id() -> str:
    """发起执行时生成幂等键；同时作为结果库里 run 的主键。"""

    return new_id("run")


def validate_project_version(value: object) -> str:
    """项目版本必填，规范化为 ``v0.1`` 形式的字符串。"""

    if value is None:
        raise ProjectVersionMissing()
    try:
        return normalize_software_version(value)
    except ValueError as exc:
        raise InvalidArgument(
            "项目版本必须形如 v0.1、v0.9 或 v0.10"
        ) from exc


def normalize_title(value: object) -> str | None:
    """标题是元数据：允许 None，去掉首尾空白后为空则视为 None。"""

    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidArgument("任务名称必须是字符串")
    stripped = value.strip()
    return stripped or None


@dataclass(frozen=True)
class TestPointRef:
    """计划条目里冻结的用例引用（值对象）。

    完整标识是 ``(testpoint_id, revision_ver)``；用例修订号在用例库中
    全局唯一。这里还保存 ``content_hash`` 供锁定校验，以及 ``title`` /
    ``pinned`` 供审核展示。
    """

    testpoint_id: str
    revision_ver: int
    content_hash: str
    pinned: bool = False
    title: str | None = None

    def as_key(self) -> tuple[str, int]:
        """完整测试点标识：(testpoint_id, revision_ver)。"""

        return (self.testpoint_id, self.revision_ver)

    def as_tuple(self) -> tuple[str, int, str]:
        """用于计划内容指纹的引用元组。"""

        return (self.testpoint_id, self.revision_ver, self.content_hash)

    def to_dict(self) -> dict[str, object]:
        """条目参考视图：只给标识信息，不带用例正文。"""

        return {
            "testpoint_id": self.testpoint_id,
            "revision_ver": self.revision_ver,
            "title": self.title,
            "content_hash": self.content_hash,
            "pinned": self.pinned,
        }


@dataclass
class PlanItem:
    """计划条目：Planning 聚合内实体，``seq`` 决定执行顺序。"""

    seq: int
    testpoint_ref: TestPointRef

    @property
    def testpoint_id(self) -> str:
        return self.testpoint_ref.testpoint_id

    @property
    def revision_ver(self) -> int:
        return self.testpoint_ref.revision_ver

    @property
    def content_hash(self) -> str:
        return self.testpoint_ref.content_hash

    @property
    def revision_key(self) -> tuple[str, int]:
        return self.testpoint_ref.as_key()

    def to_dict(self) -> dict[str, object]:
        return {"seq": self.seq, "testpoint_ref": self.testpoint_ref.to_dict()}


@dataclass
class Task:
    """任务身份与元数据（Task 上下文的根）。

    Planning 与每次执行都只引用 ``task_id``；Task 不持有条目、指纹或执行证据。
    复制任务只复制这里与 Planning，不复制任何执行记录。
    """

    task_id: str
    proj_id: str
    project_version: str
    task_title: str | None
    source_task_id: str | None
    copy_mode: CopyMode | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def create(
        cls,
        proj_id: str,
        project_version: object,
        task_title: object = None,
        *,
        source_task_id: str | None = None,
        copy_mode: CopyMode | None = None,
        task_id: str | None = None,
    ) -> Self:
        if not isinstance(proj_id, str) or not proj_id:
            raise InvalidArgument("proj_id 必须是非空字符串")
        target = validate_project_version(project_version)
        now = utc_now()
        return cls(
            task_id=task_id or new_id("task"),
            proj_id=proj_id,
            project_version=target,
            task_title=normalize_title(task_title),
            source_task_id=source_task_id,
            copy_mode=copy_mode,
            created_at=now,
            updated_at=now,
        )

    def rename(self, task_title: object) -> None:
        """标题是任务元数据：锁定后仍可改，不影响计划指纹与 rev。"""

        self.task_title = normalize_title(task_title)
        self.touch()

    def touch(self) -> None:
        self.updated_at = utc_now()

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "proj_id": self.proj_id,
            "project_version": self.project_version,
            "task_title": self.task_title,
            "source_task_id": self.source_task_id,
            "copy_mode": self.copy_mode.value if self.copy_mode else None,
            "created_at": to_iso(self.created_at),
            "updated_at": to_iso(self.updated_at),
        }


@dataclass
class Planning:
    """任务计划聚合根：标题、状态、修订号、内容指纹与有序条目。

    不变量（都写在这个类里，而不是散落在服务层）：

    1. ``status`` 只能 DRAFT → LOCKED 单向变化；
    2. 同一计划内 ``testpoint_id`` 唯一；
    3. 条目在加入那一刻固定版本，之后不再改写；
    4. ``rev`` 只在成功的编辑（有实际条目变化）时 +1；
    5. 锁定后内容字段与条目不再更新，``content_hash`` 在锁定时固化；
    5. 锁定后内容字段与条目不再更新，``content_hash`` 在锁定时固化。
    """

    task_id: str
    status: Status
    rev: int
    content_hash: str | None
    updated_at: datetime
    items: list[PlanItem] = field(default_factory=list)

    # ------------------------------------------------------------------ 工厂
    @classmethod
    def create(
        cls,
        task_id: str,
        *,
        testpoint_refs: tuple[TestPointRef, ...] | list[TestPointRef] = (),
    ) -> Self:
        """创建 DRAFT 计划。

        ``testpoint_refs`` 只给复制任务使用：复制是在“构造一份新计划”，
        不是一次编辑，因此 ``rev`` 仍为 0。
        """

        if not isinstance(task_id, str) or not task_id:
            raise InvalidArgument("task_id 必须是非空字符串")
        return cls(
            task_id=task_id,
            status=Status.DRAFT,
            rev=0,
            content_hash=None,
            updated_at=utc_now(),
            items=_build_items(testpoint_refs),
        )

    # ------------------------------------------------------------------ 查询
    @property
    def is_editable(self) -> bool:
        return self.status is Status.DRAFT

    @property
    def item_count(self) -> int:
        return len(self.items)

    @property
    def testpoint_refs(self) -> list[TestPointRef]:
        return [item.testpoint_ref for item in self.items]

    def to_dict(self) -> dict[str, object]:
        """计划的展示视图；任务元数据见 ``Task.to_dict``。"""

        return {
            "task_id": self.task_id,
            "status": self.status.value,
            "rev": self.rev,
            "content_hash": self.content_hash,
        }

    # ------------------------------------------------------------------ 不变量
    def ensure_draft(
        self, message: str = "任务已锁定，不能编辑条目"
    ) -> None:
        if not self.is_editable:
            raise TaskLocked(message, task_id=self.task_id)

    # ------------------------------------------------------------------ 行为
    def add_testpoint_refs(
        self, testpoint_refs: list[TestPointRef]
    ) -> list[TestPointRef]:
        """批量追加条目；分配连续的 seq，整批只让 rev +1 一次。"""

        self.ensure_draft()
        refs = list(testpoint_refs)
        if not refs:
            return []

        known = {item.testpoint_id for item in self.items}
        for ref in refs:
            if ref.testpoint_id in known:
                raise DuplicateItem(ref.testpoint_id)
            known.add(ref.testpoint_id)

        next_seq = max((item.seq for item in self.items), default=0) + 1
        for offset, ref in enumerate(refs):
            self.items.append(
                PlanItem(seq=next_seq + offset, testpoint_ref=ref)
            )
        self._bump_rev()
        return refs

    def remove_testpoint_refs(self, testpoint_ids: list[str]) -> list[str]:
        """按 testpoint_id 删除；不重排 seq，返回真正被删掉的 id。"""

        self.ensure_draft()
        wanted = list(dict.fromkeys(testpoint_ids))
        present = {item.testpoint_id for item in self.items}
        removed = [
            testpoint_id for testpoint_id in wanted if testpoint_id in present
        ]
        if not removed:
            return []

        gone = set(removed)
        self.items = [
            item for item in self.items if item.testpoint_id not in gone
        ]
        self._bump_rev()
        return removed

    def lock(self, project_version: str) -> str:
        """DRAFT → LOCKED，并固化 content_hash；锁定不是内容编辑，rev 不变。"""

        self.ensure_draft("任务已锁定，不能重复锁定")
        if not self.items:
            raise EmptyPlan(task_id=self.task_id)

        self.content_hash = compute_plan_content_hash(
            project_version,
            [item.testpoint_ref.as_tuple() for item in self.items],
        )
        self.status = Status.LOCKED
        self.updated_at = utc_now()
        return self.content_hash

    # ------------------------------------------------------------------ 内部
    def _bump_rev(self) -> None:
        self.rev += 1
        self.updated_at = utc_now()


def _build_items(
    testpoint_refs: list[TestPointRef] | tuple[TestPointRef, ...],
) -> list[PlanItem]:
    items: list[PlanItem] = []
    known: set[str] = set()
    for seq, ref in enumerate(testpoint_refs, 1):
        if ref.testpoint_id in known:
            raise DuplicateItem(ref.testpoint_id)
        known.add(ref.testpoint_id)
        items.append(PlanItem(seq=seq, testpoint_ref=ref))
    return items
