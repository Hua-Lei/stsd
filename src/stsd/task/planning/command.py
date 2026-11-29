"""任务清单服务层的命令与读请求对象。

所有写操作使用 ``...Command`` 语义的命令类；读接口也使用同类请求对象。
每个命令都携带 ``project_id``：应用装配不再绑定项目，项目范围由调用方
按命令提供。服务函数形状是 ``(uow, command)``。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .domain.model import CopyMode


# ---------------------------------------------------------------------------
# 写命令
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CreateTask:
    project_id: str
    project_version: str | int | None
    task_title: str | None = None


@dataclass(frozen=True)
class CopyTask:
    project_id: str
    source_task_id: str
    project_version: str | int | None
    mode: str | CopyMode = CopyMode.RERESOLVE


@dataclass(frozen=True)
class LockTask:
    project_id: str
    task_id: str


@dataclass(frozen=True)
class StartTask:
    project_id: str
    task_id: str
    environment_name: str
    base_url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    variables: Mapping[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 6.0
    kind: str = "MANUAL"
    source_run_id: str | None = None


@dataclass(frozen=True)
class AddItems:
    project_id: str
    task_id: str
    testpoint_ids: Sequence[str] | str
    pin_versions: dict[str, int] | None = None


@dataclass(frozen=True)
class RemoveItems:
    project_id: str
    task_id: str
    testpoint_ids: Sequence[str] | str


@dataclass(frozen=True)
class RenameTask:
    project_id: str
    task_id: str
    task_title: str | None = None


# ---------------------------------------------------------------------------
# 读请求
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GetTask:
    project_id: str
    task_id: str


@dataclass(frozen=True)
class PreviewTask:
    project_id: str
    task_id: str
    view: str = "full"
    page: int = 1
    page_size: int | None = None


@dataclass(frozen=True)
class ListTasks:
    project_id: str
    status: str | None = None
    exec_status: str | None = None


@dataclass(frozen=True)
class ExportTestPoints:
    project_id: str
    task_id: str
