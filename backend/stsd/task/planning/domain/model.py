"""任务计划聚合。

Task 只管理一件事：一份任务属于哪个项目与项目版本、标题、状态、修订号，
以及按 ``seq`` 排列的测试点修订引用。引用是
``(testpoint_id, revision_ver)``；条目另外保存冻结修订的标题快照供展示。
实现正文与执行状态不属于这里。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Self

from ...common import new_id, utc_now
from .errors import DuplicateItem, EmptyTask, InvalidArgument, TaskLocked


class Status(StrEnum):
    DRAFT = "DRAFT"
    LOCKED = "LOCKED"


def require_project_version(value: object) -> str:
    """项目版本必填，原样使用 Access 保存的版本标识。"""

    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise InvalidArgument("项目版本必须是字符串或整数")
    text = str(value).strip()
    if not text:
        raise InvalidArgument("项目版本不能为空")
    return text


def normalize_title(value: object) -> str | None:
    """标题是元数据：允许 None，去掉首尾空白后为空则视为 None。"""

    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidArgument("任务标题必须是字符串")
    stripped = value.strip()
    return stripped or None


def normalize_env_id(value: object) -> str | None:
    """环境 id 是可选字符串；空串视为未选择。"""

    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidArgument("环境 id 必须是字符串")
    stripped = value.strip()
    return stripped or None


def normalize_source_id(value: object, field_name: str) -> str | None:
    """来源追溯标识是可选非空字符串。"""

    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidArgument(f"{field_name} 必须是字符串")
    stripped = value.strip()
    return stripped or None


@dataclass
class TaskItem:
    """计划中的一条修订引用；``seq`` 决定执行顺序。

    ``name`` 是加入任务时该冻结修订的标题快照，只用于展示；修订本身
    改名不会回写这里。
    """

    seq: int
    testpoint_id: str
    revision_ver: int
    name: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.testpoint_id, str) or not self.testpoint_id:
            raise InvalidArgument("testpoint_id 必须是非空字符串")
        if (
            isinstance(self.revision_ver, bool)
            or not isinstance(self.revision_ver, int)
            or self.revision_ver < 1
        ):
            raise InvalidArgument("revision_ver 必须是正整数")
        if not isinstance(self.name, str):
            raise InvalidArgument("name 必须是字符串")

    @property
    def key(self) -> tuple[str, int]:
        return (self.testpoint_id, self.revision_ver)


@dataclass
class Task:
    """任务计划聚合根：元数据、状态、修订号与有序引用。"""

    task_id: str
    project_id: str
    project_version: str
    title: str | None
    status: Status
    rev: int
    items: list[TaskItem]
    created_at: datetime
    updated_at: datetime
    # 草稿阶段选择的环境配置 id；锁定时解析并固化快照。
    env_id: str | None = None
    # 锁定时冻结的完整环境配置副本；执行器只读快照，不再读实时配置。
    config_snapshot: dict[str, object] | None = None
    # 回归任务来源追溯：复制自哪条任务 / 哪次执行。
    source_task_id: str | None = None
    source_run_id: str | None = None

    @classmethod
    def create(
        cls,
        project_id: str,
        project_version: object,
        title: object = None,
        *,
        task_id: str | None = None,
        env_id: object = None,
        source_task_id: object = None,
        source_run_id: object = None,
    ) -> Self:
        if not isinstance(project_id, str) or not project_id:
            raise InvalidArgument("project_id 必须是非空字符串")
        now = utc_now()
        return cls(
            task_id=task_id or new_id("task"),
            project_id=project_id,
            project_version=require_project_version(project_version),
            title=normalize_title(title),
            status=Status.DRAFT,
            rev=0,
            items=[],
            created_at=now,
            updated_at=now,
            env_id=normalize_env_id(env_id),
            source_task_id=normalize_source_id(
                source_task_id, "source_task_id"
            ),
            source_run_id=normalize_source_id(source_run_id, "source_run_id"),
        )

    @property
    def is_editable(self) -> bool:
        return self.status is Status.DRAFT

    @property
    def item_count(self) -> int:
        return len(self.items)

    def ensure_draft(self, message: str = "task is locked") -> None:
        if not self.is_editable:
            raise TaskLocked(message, task_id=self.task_id)

    def rename(self, title: object) -> None:
        """改名是一次可见的清单编辑：锁定后仍可改，``rev`` 加一。"""

        self.title = normalize_title(title)
        self.updated_at = utc_now()
        self._bump_rev()

    def add_items(
        self, refs: Sequence[tuple[str, int, str]]
    ) -> list[TaskItem]:
        """批量追加引用；分配连续的 ``seq``，整批只让 ``rev`` 加一。"""

        self.ensure_draft()
        if not refs:
            return []

        known = {item.testpoint_id for item in self.items}
        for testpoint_id, _, _ in refs:
            if testpoint_id in known:
                raise DuplicateItem(testpoint_id)
            known.add(testpoint_id)

        next_seq = max((item.seq for item in self.items), default=0) + 1
        added: list[TaskItem] = []
        for offset, (testpoint_id, revision_ver, name) in enumerate(refs):
            item = TaskItem(
                seq=next_seq + offset,
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
                name=name,
            )
            self.items.append(item)
            added.append(item)
        self._bump_rev()
        return added

    def remove_items(self, testpoint_ids: Sequence[str]) -> list[str]:
        """按 ``testpoint_id`` 删除；不重排 ``seq``，返回真正被删掉的 id。"""

        self.ensure_draft()
        wanted = list(dict.fromkeys(testpoint_ids))
        present = {item.testpoint_id for item in self.items}
        removed = [tid for tid in wanted if tid in present]
        if not removed:
            return []

        gone = set(removed)
        self.items = [
            item for item in self.items if item.testpoint_id not in gone
        ]
        self._bump_rev()
        return removed

    def set_environment(self, env_id: object) -> None:
        """草稿阶段选择环境配置；锁定后不可改。"""

        self.ensure_draft()
        self.env_id = normalize_env_id(env_id)
        self.updated_at = utc_now()
        self._bump_rev()

    def lock(
        self,
        *,
        env_id: str | None = None,
        config_snapshot: object = None,
    ) -> None:
        """DRAFT → LOCKED；锁定时固化环境快照，``rev`` 不变。"""

        self.ensure_draft("task is already locked")
        if not self.items:
            raise EmptyTask(task_id=self.task_id)
        if env_id is not None:
            self.env_id = normalize_env_id(env_id)
        if config_snapshot is not None:
            self.config_snapshot = json.loads(json.dumps(config_snapshot))
        self.status = Status.LOCKED
        self.updated_at = utc_now()

    def _bump_rev(self) -> None:
        self.rev += 1
        self.updated_at = utc_now()
