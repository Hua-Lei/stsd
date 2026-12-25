'''执行器依赖的端口。

Task、用例库、Access 的读取各是一个只读端口，由集成层实现；沙箱和平台
适配器是执行器自己的基础设施接缝。端口定义在这里，具体实现不反向进入
执行器的编排逻辑。
'''

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Protocol

from stsd.shared.env_config import EnvironmentConfig, HookConfig
from stsd.shared.implementation import Implementation

from .records import (
    CommandResult,
    EnvironmentSignature,
    PlatformResult,
    RevisionDetail,
    TaskDetail,
)


class TaskReader(Protocol):
    def get_task(self, task_id: str) -> TaskDetail | None:
        '''读任务清单；不存在或不可读时返回 None。'''
        ...


class TestPointReader(Protocol):
    def get_revision(
        self, testpoint_id: str, revision_ver: int
    ) -> RevisionDetail | None:
        '''读一条修订及其实现声明。'''
        ...

    def get_files(
        self, testpoint_id: str, revision_ver: int
    ) -> Mapping[str, str] | None:
        '''读实现文件内容；声明或文件不存在时返回 None。'''
        ...


class BindingLookup(Protocol):
    def get_web_config(self, project_id: str) -> Mapping[str, Any] | None:
        '''读项目上的绑定配置；项目不存在时返回 None。'''
        ...


@dataclass(frozen=True)
class ResolvedAuth:
    '''一次 Run 解析出的角色凭据与注入沙箱的环境变量。'''

    env_vars: Mapping[str, str]
    secret_values: tuple[str, ...]
    role_headers: Mapping[str, Mapping[str, str]] = field(
        default_factory=lambda: MappingProxyType({})
    )


class AuthResolver(Protocol):
    def resolve(
        self,
        environment: EnvironmentConfig,
        *,
        run_id: str,
    ) -> ResolvedAuth:
        '''解析该环境下所有 auth_profiles；失败时抛 AuthResolveFailed。'''
        ...


HookSpec = HookConfig


class HookCaller(Protocol):
    def invoke(
        self,
        hook: HookSpec,
        *,
        run_id: str,
        test_prefix: str,
        task_id: str,
        auth_roles: Sequence[str] = (),
    ) -> None:
        '''调用钩子；网络异常、超时或非 2xx 响应时抛 HookFailed。'''
        ...


class Workspace(Protocol):
    def write_file(self, path: str, content: str) -> None: ...

    def read_file(self, path: str) -> str: ...

    def run(
        self,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> CommandResult: ...

    def cleanup(self) -> None: ...


class Sandbox(Protocol):
    def write_file(self, path: str, content: str) -> None: ...

    def read_file(self, path: str) -> str: ...

    def run(
        self,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> CommandResult: ...

    def new_workspace(self, name: str) -> Workspace: ...

    def workspace(self, name: str) -> AbstractContextManager[Workspace]:
        '''创建独立工作目录，退出上下文时自动清理。'''
        ...

    @property
    def is_healthy(self) -> bool:
        '''沙箱是否仍可继续执行；为 False 时调用方应丢弃并重建。'''
        ...

    def close(self) -> None: ...


class SandboxFactory(Protocol):
    def create(self, environment: EnvironmentSignature) -> Sandbox:
        '''创建一个能运行该环境的沙箱；建不起来时抛异常。'''
        ...


class PlatformAdapter(Protocol):
    kind: str

    def environment_signature(
        self, implementation: Implementation
    ) -> EnvironmentSignature: ...

    def prepare(
        self, sandbox: Sandbox, implementation: Implementation
    ) -> None:
        '''在沙箱里装好该环境需要的工具和依赖。'''
        ...

    def run(
        self,
        workspace: Workspace,
        implementation: Implementation,
        files: Mapping[str, str],
        bindings: Mapping[str, str],
        timeout: float,
    ) -> PlatformResult:
        '''在独立工作目录里执行一条修订并解析结论。'''
        ...
