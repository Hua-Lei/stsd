'''执行器编排。

Executor 只做三件事：把任务放进队列、领取任务并跑完、同步试跑一条修订。
队列状态由 ``ExecutionStore`` 负责，单条修订的执行由 ``RevisionRunner``
负责；这里没有领域聚合。
'''

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import uuid4

from stsd.shared.env_config import (
    EnvironmentConfig,
    HookConfig,
    InvalidEnvironmentConfig,
    ProjectEnvironments,
    canonical_binding_key,
)
from stsd.shared.events import EventPublisher, TaskExecCompleted
from stsd.shared.execution import RevisionResult

from .adapters.hooks import HttpHookCaller
from .errors import (
    AuthResolveFailed,
    BindingUnavailable,
    ExecError,
    ExecutionNotFound,
    HookFailed,
    ImplementationMissing,
    InvalidArgument,
    RevisionNotFound,
    RevisionNotFrozen,
    TaskNotExecutable,
    TaskNotFound,
)
from .ports import (
    AuthResolver,
    BindingLookup,
    HookCaller,
    ResolvedAuth,
    TaskReader,
    TestPointReader,
)
from .records import (
    ExecutionStatus,
    QueueEntry,
    RevisionInput,
    RevisionKey,
    RevisionOutcome,
    TaskDetail,
    TaskItem,
)
from .runner import RevisionRunner
from .store import ExecutionStore, utc_now
from .worker import Clock, TaskQueueWorker

logger = logging.getLogger(__name__)

_USE_REVISION_PROJECT = object()


class Executor:
    def __init__(
        self,
        *,
        store: ExecutionStore,
        task_reader: TaskReader,
        testpoint_reader: TestPointReader,
        binding_lookup: BindingLookup,
        runner: RevisionRunner,
        publisher: EventPublisher,
        hook_caller: HookCaller | None = None,
        auth_resolver: AuthResolver | None = None,
        clock: Clock = utc_now,
        worker_id: str | None = None,
        poll_interval: float = 0.2,
        lease_seconds: float = 600.0,
        worker_concurrency: int = 1,
    ) -> None:
        self._store = store
        self._task_reader = task_reader
        self._testpoint_reader = testpoint_reader
        self._binding_lookup = binding_lookup
        self._runner = runner
        self._hook_caller = hook_caller or HttpHookCaller()
        self._auth_resolver = auth_resolver
        self._clock = clock
        self._task_queue_worker = TaskQueueWorker(
            store=store,
            publisher=publisher,
            run_task=self._run_task,
            clock=clock,
            worker_id=worker_id,
            poll_interval=poll_interval,
            lease_seconds=lease_seconds,
            concurrency=worker_concurrency,
        )

    # ------------------------------------------------------------------ 入队
    def exec_task(self, actor_id: str, task_id: str) -> QueueEntry:
        '''把已锁定的任务排入队列，不等它执行。'''
        _require_text(actor_id, 'actor_id')
        _require_text(task_id, 'task_id')
        task = self._task_reader.get_task(task_id)
        if task is None:
            raise TaskNotFound(task_id)
        if task.status != 'LOCKED':
            raise TaskNotExecutable(task_id, task.status)
        entry = self._store.enqueue(
            task_id=task_id,
            task_run_id=uuid4().hex,
            project_id=task.project_id,
            created_by=actor_id,
            now=self._clock(),
        )
        self._task_queue_worker.wake()
        return entry

    def get_task_execution(
        self, project_id: str, task_id: str
    ) -> ExecutionStatus:
        '''读取任务最近一次执行的状态；没有记录时报执行不存在。'''

        _require_text(project_id, 'project_id')
        _require_text(task_id, 'task_id')
        entry = self._store.get_latest_for_task(task_id)
        if entry is None or entry.project_id != project_id:
            raise ExecutionNotFound(task_id)
        return ExecutionStatus.from_entry(entry)

    # ------------------------------------------------------------------ 同步试跑
    def exec_testcase_for_test(
        self,
        actor_id: str,
        testpoint_id: str,
        revision_ver: int,
        env_id: str | None = None,
    ) -> RevisionOutcome:
        '''同步试跑一条修订；不入队、不写队列、不发事件。

        ``env_id`` 显式指定环境配置；省略时回落到项目默认环境。
        '''
        _require_text(actor_id, 'actor_id')
        _require_text(testpoint_id, 'testpoint_id')
        _require_revision_ver(revision_ver)
        if env_id is not None:
            env_id = _require_text(env_id, 'env_id')
        run_id = f'trial-{uuid4().hex[:12]}'

        try:
            revision_input = self._prepare_revision_input(
                testpoint_id,
                revision_ver,
                require_frozen=False,
                run_id=run_id,
                env_id=env_id,
            )
        except AuthResolveFailed as exc:
            return RevisionOutcome(
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
                status='not_run',
                output=f'auth resolve failed: {exc}',
            )
        except BindingUnavailable as exc:
            return RevisionOutcome(
                testpoint_id=testpoint_id,
                revision_ver=revision_ver,
                status='not_run',
                output=str(exc),
            )
        return self._runner.run_one(revision_input)

    # ------------------------------------------------------------------ Worker
    def run_once(self) -> bool:
        '''领取并执行一条任务；没有可领取的任务时返回 False。'''
        return self._task_queue_worker.run_once()

    def start(self) -> None:
        '''启动后台轮询线程；重复调用安全。'''
        self._runner.warmup()
        self._task_queue_worker.start()

    def stop(self, timeout: float | None = None) -> None:
        self._task_queue_worker.stop(timeout=timeout)
        self._runner.close()

    def _run_task(self, entry: QueueEntry) -> TaskExecCompleted:
        task = self._task_reader.get_task(entry.task_id)
        if task is None:
            raise TaskNotFound(entry.task_id)
        if task.status != 'LOCKED':
            raise TaskNotExecutable(entry.task_id, task.status)
        try:
            environment, env_name, target_version = self._resolve_task_config(
                task
            )
        except InvalidEnvironmentConfig as exc:
            outcomes = [
                _not_run_outcome(item, exc) for item in task.items
            ]
            return _build_event(
                task, entry.task_run_id, outcomes, '', '', ''
            )
        if environment is None:
            raw = self._binding_lookup.get_web_config(task.project_id)
            if raw is not None:
                try:
                    ProjectEnvironments.from_dict(raw)
                except InvalidEnvironmentConfig as exc:
                    outcomes = [
                        _not_run_outcome(item, exc)
                        for item in task.items
                    ]
                    return _build_event(
                        task, entry.task_run_id, outcomes, '', '', ''
                    )
        outcomes = self._execute_task(task, environment, entry.task_run_id)
        return _build_event(
            task,
            entry.task_run_id,
            outcomes,
            _target_base_url(environment),
            env_name,
            target_version,
        )

    def _resolve_task_config(
        self, task: TaskDetail
    ) -> tuple[EnvironmentConfig | None, str, str]:
        '''优先使用任务上冻结的快照；历史任务回落到项目实时配置。'''

        snapshot = task.config_snapshot
        if isinstance(snapshot, Mapping) and snapshot:
            try:
                env = EnvironmentConfig.from_dict(snapshot)
                return env, env.name, env.target_version
            except InvalidEnvironmentConfig as exc:
                logger.warning(
                    'ignoring invalid task config snapshot for task %s: %s',
                    task.task_id,
                    exc,
                )
        raw = self._binding_lookup.get_web_config(task.project_id)
        if raw is None:
            return None, '', ''
        try:
            environments = ProjectEnvironments.from_dict(
                raw, strict=False
            )
        except InvalidEnvironmentConfig as exc:
            logger.warning(
                'ignoring invalid project web_config for project %s: %s',
                task.project_id,
                exc,
            )
            return None, '', ''
        env = environments.resolve(task.env_id)
        if env is None:
            return None, '', ''
        return env, env.name, env.target_version

    # ------------------------------------------------------------------ 执行
    def _execute_task(
        self,
        task: TaskDetail,
        environment: EnvironmentConfig | None,
        run_id: str,
    ) -> list[RevisionOutcome]:
        before = environment.hooks.before_run if environment else None
        try:
            self._invoke_hook(
                before, run_id, task.task_id, environment=environment
            )
        except HookFailed as exc:
            return [_hook_failed_outcome(item, exc) for item in task.items]
        resolved_auth: ResolvedAuth | None = None
        try:
            try:
                resolved_auth = self._resolve_auth(environment, run_id)
            except AuthResolveFailed as exc:
                return [
                    _auth_failed_outcome(item, exc)
                    for item in task.items
                ]
            return self._run_revisions(
                task, environment, run_id, resolved_auth
            )
        finally:
            after = environment.hooks.after_run if environment else None
            self._invoke_after_run(
                after,
                run_id,
                task.task_id,
                environment=environment,
                resolved_auth=resolved_auth,
            )

    def _resolve_auth(
        self,
        environment: EnvironmentConfig | None,
        run_id: str,
    ) -> ResolvedAuth | None:
        if (
            environment is None
            or self._auth_resolver is None
            or not environment.auth_profiles
        ):
            return None
        return self._auth_resolver.resolve(environment, run_id=run_id)

    def _run_revisions(
        self,
        task: TaskDetail,
        environment: EnvironmentConfig | None,
        run_id: str,
        resolved_auth: ResolvedAuth | None = None,
    ) -> list[RevisionOutcome]:
        outcomes: dict[RevisionKey, RevisionOutcome] = {}
        inputs: list[RevisionInput] = []

        for item in task.items:
            try:
                revision_input = self._prepare_revision_input(
                    item.testpoint_id,
                    item.revision_ver,
                    require_frozen=True,
                    environment=environment,
                    run_id=run_id,
                    resolved_auth=resolved_auth,
                )
            except BindingUnavailable as exc:
                outcomes[item.key] = _not_run_outcome(item, exc)
                continue
            except ExecError as exc:
                outcomes[item.key] = _error_outcome(item, exc)
                continue
            inputs.append(revision_input)

        for outcome in self._runner.run(inputs):
            outcomes[outcome.key] = outcome

        for item in task.items:
            outcomes.setdefault(
                item.key,
                _error_outcome(
                    item,
                    ExecError('execution produced no result for this revision'),
                ),
            )
        return [outcomes[item.key] for item in task.items]

    def _invoke_hook(
        self,
        hook: HookConfig | None,
        run_id: str,
        task_id: str,
        *,
        environment: EnvironmentConfig | None = None,
        auth_roles: Sequence[str] = (),
    ) -> None:
        if hook is None:
            return
        resolved_url = _resolve_hook_url(hook, environment)
        target = (
            hook
            if resolved_url == hook.url
            else HookConfig(
                url=resolved_url,
                method=hook.method,
                headers=hook.headers,
                timeout=hook.timeout,
                auth_role=hook.auth_role,
            )
        )
        self._call_hook_caller(
            target,
            run_id=run_id,
            test_prefix=_test_prefix(run_id),
            task_id=task_id,
            auth_roles=auth_roles,
        )

    def _call_hook_caller(
        self,
        hook: HookConfig,
        *,
        run_id: str,
        test_prefix: str,
        task_id: str,
        auth_roles: Sequence[str] = (),
    ) -> None:
        kwargs: dict[str, Any] = {
            'run_id': run_id,
            'test_prefix': test_prefix,
            'task_id': task_id,
        }
        if auth_roles and _accepts_kwarg(
            self._hook_caller.invoke, 'auth_roles'
        ):
            kwargs['auth_roles'] = tuple(auth_roles)
        self._hook_caller.invoke(hook, **kwargs)

    def _invoke_after_run(
        self,
        hook: HookConfig | None,
        run_id: str,
        task_id: str,
        *,
        environment: EnvironmentConfig | None = None,
        resolved_auth: ResolvedAuth | None = None,
    ) -> None:
        if hook is None:
            return
        try:
            resolved_url = _resolve_hook_url(hook, environment)
        except Exception as exc:  # noqa: BLE001 - 清理失败不能覆盖执行结论
            logger.warning(
                'after_run hook failed for task %s: %s', task_id, exc
            )
            return

        all_roles = (
            tuple(sorted(environment.auth_profiles))
            if environment and environment.auth_profiles
            else ()
        )
        test_prefix = _test_prefix(run_id)
        if not hook.auth_role:
            target = (
                hook
                if resolved_url == hook.url
                else HookConfig(
                    url=resolved_url,
                    method=hook.method,
                    headers=hook.headers,
                    timeout=hook.timeout,
                )
            )
            try:
                self._call_hook_caller(
                    target,
                    run_id=run_id,
                    test_prefix=test_prefix,
                    task_id=task_id,
                    auth_roles=all_roles,
                )
            except Exception as exc:  # noqa: BLE001 - 清理失败不能覆盖执行结论
                logger.warning(
                    'after_run hook failed for task %s: %s', task_id, exc
                )
            return

        role_headers_map = (
            resolved_auth.role_headers if resolved_auth is not None else {}
        )
        if hook.auth_role == '*':
            if not role_headers_map:
                logger.warning(
                    "after_run hook requires auth_role='*' for task %s "
                    'but no auth roles were resolved',
                    task_id,
                )
                return
            for role in sorted(role_headers_map):
                target = HookConfig(
                    url=resolved_url,
                    method=hook.method,
                    headers=_merge_hook_headers(
                        role_headers_map[role], hook.headers
                    ),
                    timeout=hook.timeout,
                    auth_role=role,
                )
                try:
                    self._call_hook_caller(
                        target,
                        run_id=run_id,
                        test_prefix=test_prefix,
                        task_id=task_id,
                        auth_roles=(role,),
                    )
                except Exception as exc:  # noqa: BLE001 - 单角色失败不阻塞其他角色
                    logger.warning(
                        'after_run hook failed for task %s role %s: %s',
                        task_id,
                        role,
                        exc,
                    )
            return

        role = hook.auth_role
        role_headers = role_headers_map.get(role)
        if role_headers is None:
            logger.warning(
                'after_run hook requires auth_role=%r for task %s '
                'but that role was not resolved',
                role,
                task_id,
            )
            return
        target = HookConfig(
            url=resolved_url,
            method=hook.method,
            headers=_merge_hook_headers(role_headers, hook.headers),
            timeout=hook.timeout,
            auth_role=role,
        )
        try:
            self._call_hook_caller(
                target,
                run_id=run_id,
                test_prefix=test_prefix,
                task_id=task_id,
                auth_roles=(role,),
            )
        except Exception as exc:  # noqa: BLE001 - 清理失败不能覆盖执行结论
            logger.warning(
                'after_run hook failed for task %s role %s: %s',
                task_id,
                role,
                exc,
            )

    def _prepare_revision_input(
        self,
        testpoint_id: str,
        revision_ver: int,
        *,
        require_frozen: bool,
        run_id: str,
        environment: EnvironmentConfig | None | object = (
            _USE_REVISION_PROJECT
        ),
        env_id: str | None = None,
        resolved_auth: ResolvedAuth | None = None,
    ) -> RevisionInput:
        revision = self._testpoint_reader.get_revision(
            testpoint_id, revision_ver
        )
        if revision is None:
            raise RevisionNotFound(testpoint_id, revision_ver)
        if require_frozen and revision.status != 'frozen':
            raise RevisionNotFrozen(testpoint_id, revision_ver)
        implementation = revision.implementation
        if implementation is None:
            raise ImplementationMissing(testpoint_id, revision_ver)
        files = self._testpoint_reader.get_files(
            testpoint_id, revision_ver
        )
        if files is None:
            raise ImplementationMissing(testpoint_id, revision_ver)

        resolved: EnvironmentConfig | None
        auth = resolved_auth
        if environment is _USE_REVISION_PROJECT:
            raw_config = self._binding_lookup.get_web_config(
                revision.project_id
            )
            resolved = _resolve_trial_config(raw_config, env_id)
            if resolved is not None:
                auth = self._resolve_auth(resolved, run_id)
        else:
            resolved = environment  # type: ignore[assignment]
        if resolved is None:
            raise BindingUnavailable(
                'project web_config is missing or has no environment'
            )
        try:
            bindings = resolved.resolve_bindings(implementation.inputs)
        except InvalidEnvironmentConfig as exc:
            raise BindingUnavailable(str(exc)) from exc
        reserved = {'STSD_RUN_ID', 'STSD_TEST_PREFIX', 'STSD_AUTH_ROLES'}
        if auth is not None:
            reserved.update(
                canonical_binding_key(key) for key in auth.env_vars
            )
        bindings = {
            key: value
            for key, value in bindings.items()
            if canonical_binding_key(key) not in reserved
        }
        bindings['run_id'] = run_id
        bindings['test_prefix'] = _test_prefix(run_id)
        if auth is not None:
            bindings.update(auth.env_vars)
        return RevisionInput(
            testpoint_id=testpoint_id,
            revision_ver=revision_ver,
            implementation=implementation,
            files=files,
            bindings=bindings,
        )


def _resolve_trial_config(
    raw_config: Mapping[str, Any] | None, env_id: str | None
) -> EnvironmentConfig | None:
    '''试跑时按显式 env_id 或默认环境解析出强类型环境配置。'''

    if raw_config is None:
        return None
    if not isinstance(raw_config, Mapping):
        raise BindingUnavailable(
            'project web_config is missing or not a mapping'
        )
    try:
        environments = ProjectEnvironments.from_dict(raw_config)
    except InvalidEnvironmentConfig as exc:
        raise BindingUnavailable(str(exc)) from exc
    if env_id is not None:
        env = environments.get(env_id)
        if env is None:
            raise BindingUnavailable(
                f'environment {env_id!r} is missing from project web_config'
            )
    else:
        env = environments.default()
        if env is None:
            raise BindingUnavailable(
                'project web_config has no environment'
            )
    if not env.allow_trial:
        raise BindingUnavailable(
            f'environment {env.id!r} is not allowed for trial runs'
        )
    return env


def _build_event(
    task: TaskDetail,
    task_run_id: str,
    outcomes: Sequence[RevisionOutcome],
    target_base_url: str,
    env_name: str = '',
    target_version: str = '',
) -> TaskExecCompleted:
    return TaskExecCompleted(
        task_id=task.task_id,
        task_run_id=task_run_id,
        results=tuple(
            RevisionResult(
                testpoint_id=outcome.testpoint_id,
                revision_ver=outcome.revision_ver,
                status=outcome.status,
                output=outcome.output,
                duration_ms=outcome.duration_ms,
                checks=outcome.checks,
                http_traces=outcome.http_traces,
                outcome_kind=outcome.outcome_kind,
                outcome_reason=outcome.outcome_reason,
                perf_metrics=outcome.perf_metrics,
            )
            for outcome in outcomes
        ),
        target_base_url=target_base_url,
        env_name=env_name,
        target_version=target_version,
    )


def _target_base_url(environment: EnvironmentConfig | None) -> str:
    '''执行目标快照：项目绑定里的 base_url，取不到时为空串。'''
    return environment.base_url if environment is not None else ''


def _test_prefix(run_id: str) -> str:
    '''把运行标识收敛成全小写字母数字加下划线的数据前缀。'''

    cleaned = re.sub(r'[^a-zA-Z0-9]', '', run_id).lower()
    return f'stsd_{cleaned[:8]}'


def _resolve_hook_url(
    hook: HookConfig, environment: EnvironmentConfig | None
) -> str:
    if not hook.url.startswith('/'):
        return hook.url
    base_url = environment.base_url.strip() if environment is not None else ''
    if not base_url:
        raise HookFailed(
            'hook url is relative but environment base_url is empty'
        )
    return base_url.rstrip('/') + hook.url


def _merge_hook_headers(
    role_headers: Mapping[str, str], configured: Mapping[str, str]
) -> dict[str, str]:
    configured_lower = {name.lower() for name in configured}
    merged = {
        name: value
        for name, value in role_headers.items()
        if name.lower() not in configured_lower
    }
    merged.update(configured)
    return merged


def _accepts_kwarg(func: Any, name: str) -> bool:
    try:
        sig = inspect.signature(func)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if param.name == name:
            return True
    return False


def _hook_failed_outcome(
    item: TaskItem, error: Exception
) -> RevisionOutcome:
    return RevisionOutcome(
        testpoint_id=item.testpoint_id,
        revision_ver=item.revision_ver,
        status='not_run',
        output=f'before_run hook failed: {error}',
    )


def _auth_failed_outcome(
    item: TaskItem, error: AuthResolveFailed
) -> RevisionOutcome:
    return RevisionOutcome(
        testpoint_id=item.testpoint_id,
        revision_ver=item.revision_ver,
        status='not_run',
        output=f'auth resolve failed: {error}',
    )


def _not_run_outcome(
    item: TaskItem, error: Exception
) -> RevisionOutcome:
    return RevisionOutcome(
        testpoint_id=item.testpoint_id,
        revision_ver=item.revision_ver,
        status='not_run',
        output=str(error),
    )


def _error_outcome(
    item: TaskItem, error: Exception
) -> RevisionOutcome:
    return RevisionOutcome(
        testpoint_id=item.testpoint_id,
        revision_ver=item.revision_ver,
        status='error',
        output=str(error),
    )


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidArgument(f'{field} must not be empty')
    return value


def _require_revision_ver(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise InvalidArgument('revision_ver must be a positive integer')
    return value
