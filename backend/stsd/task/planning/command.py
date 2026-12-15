"""规划子模块的命令与读请求对象。

每个写命令携带 ``project_id``：应用装配不绑定项目，项目范围由调用方
按命令提供。服务函数形状是 ``(uow, [dep], command)``。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class CreateTask:
    project_id: str
    project_version: str | int | None
    title: str | None = None
    env_id: str | None = None
    source_task_id: str | None = None
    source_run_id: str | None = None


@dataclass(frozen=True)
class RenameTask:
    project_id: str
    task_id: str
    title: str | None = None


@dataclass(frozen=True)
class SetTaskEnvironment:
    project_id: str
    task_id: str
    env_id: str | None = None


@dataclass(frozen=True)
class AddItems:
    project_id: str
    task_id: str
    testpoint_ids: Sequence[str] | str
    pin_versions: Mapping[str, int] | None = None


@dataclass(frozen=True)
class RemoveItems:
    project_id: str
    task_id: str
    testpoint_ids: Sequence[str] | str


@dataclass(frozen=True)
class LockTask:
    project_id: str
    task_id: str


@dataclass(frozen=True)
class StartTask:
    project_id: str
    task_id: str
    actor_id: str


@dataclass(frozen=True)
class GetTask:
    project_id: str
    task_id: str


@dataclass(frozen=True)
class ListTasks:
    project_id: str
