"""规划子模块依赖的外部只读端口。

规划不引用用例库或 Access 的实现，只认这两个接口。端口回答的都是
不可变事实：项目版本是否存在、某测试点当前可用哪条已冻结修订。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

RevisionKey = tuple[str, int]


@dataclass(frozen=True)
class FrozenRevision:
    """可加入任务的冻结修订：修订号与冻结时的标题。"""

    revision_ver: int
    name: str = ""


class ProjectVersionLookup(Protocol):
    def project_version_exists(self, project_id: str, proj_ver: str) -> bool:
        """项目版本存在返回 True，否则返回 False。"""
        ...


class ProjectConfigLookup(Protocol):
    """内部明文读端口：取项目 ``web_config`` 用于锁定时冻结快照。"""

    def get_web_config(
        self, project_id: str
    ) -> Mapping[str, Any] | None:
        """项目不存在时返回 None。"""
        ...


class TestPointCatalog(Protocol):
    """用例库中“可供任务引用”的修订。

    ``latest_frozen_details`` 只返回该项目下有已冻结修订的测试点，并带
    冻结时的标题；``frozen_refs`` 只返回该项目中确实存在且仍处于冻结
    状态的引用。调用方据此判断加入或锁定是否成立，并保证任务不会引用
    其他项目的测试点。
    """

    def latest_frozen_details(
        self, project_id: str, testpoint_ids: Sequence[str]
    ) -> dict[str, FrozenRevision]:
        """返回 ``{testpoint_id: 最新冻结修订}``；不属于该项目的测试点
        不出现。"""
        ...

    def frozen_refs(
        self, project_id: str, refs: Sequence[RevisionKey]
    ) -> set[RevisionKey]:
        """返回 ``refs`` 中属于该项目、仍存在且已冻结的那些引用。"""
        ...

    def frozen_details(
        self, project_id: str, refs: Sequence[RevisionKey]
    ) -> dict[RevisionKey, FrozenRevision]:
        """按引用返回冻结修订的修订号与标题；不可用的引用不出现。"""
        ...
