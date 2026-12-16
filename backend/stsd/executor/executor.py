'''执行器编排。

Executor 只做三件事：把任务放进队列、领取任务并跑完、同步试跑一条修订。
队列状态由 ``ExecutionStore`` 负责，单条修订的执行由 ``RevisionRunner``
负责；这里没有领域聚合。
'''

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import uuid4

from stsd.shared.env_config import (
    default_environment,
    get_environment,
    normalize_environment,
    normalize_web_config,
    resolve_environment,
    runtime_config,
)
from stsd.shared.events import EventPublisher, TaskExecCompleted
from stsd.shared.execution import RevisionResult

from .adapters.hooks import HttpHookCaller
from .errors import (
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
from .hooks import parse_hook
from .ports import BindingLookup, HookCaller, TaskReader, TestPointReader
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
        clock: Clock = utc_now,
        worker_id: str | None = None,
        poll_interval: float = 1.0,
        lease_seconds: float = 60.0,
    ) -> None:
        self._store = store
        self._task_reader = task_reader
        self._testpoint_reader = testpoint_reader
        self._binding_lookup = binding_lookup
        self._runner = runner
        self._hook_caller = hook_caller or HttpHookCaller()
        self._clock = clock
        self._task_queue_worker = TaskQueueWorker(
            store=store,
            publisher=publisher,
            run_task=self._run_task,
            clock=clock,
            worker_id=worker_id,
            poll_interval=poll_interval,
            lease_seconds=lease_seconds,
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
        return self._store.enqueue(
            task_id=task_id,
            task_run_id=uuid4().hex,
            project_id=task.project_id,
            created_by=actor_id,
            now=self._clock(),
        )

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
        self._task_queue_worker.start()

    def stop(self, timeout: float | None = None) -> None:
        self._task_queue_worker.stop(timeout=timeout)

    def _run_task(self, entry: QueueEntry) -> TaskExecCompleted:
        task = self._task_reader.get_task(entry.task_id)
        if task is None:
            raise TaskNotFound(entry.task_id)
        if task.status != 'LOCKED':
            raise TaskNotExecutable(entry.task_id, task.status)
        web_config, env_name, target_version = self._resolve_task_config(task)
        outcomes = self._execute_task(task, web_config, entry.task_run_id)
        return _build_event(
            task,
            entry.task_run_id,
            outcomes,
            _target_base_url(web_config),
            env_name,
            target_version,
        )

    def _resolve_task_config(
        self, task: TaskDetail
    ) -> tuple[Mapping[str, Any] | None, str, str]:
        '''优先使用任务上冻结的快照；历史任务回落到项目实时配置。'''

        snapshot = task.config_snapshot
        if isinstance(snapshot, Mapping) and snapshot:
            env = normalize_environment(snapshot)
            if env is not None:
                return (
                    runtime_config(env),
                    env['name'],
                    env['target_version'],
                )
        raw = self._binding_lookup.get_web_config(task.project_id)
        if raw is None:
            return None, '', ''
        normalized = normalize_web_config(raw)
        env = resolve_environment(normalized, task.env_id)
        if env is None:
            return None, '', ''
        return runtime_config(env), env['name'], env['target_version']

    # ------------------------------------------------------------------ 执行
    def _execute_task(
        self,
        task: TaskDetail,
        web_config: Mapping[str, Any] | None,
        run_id: str,
    ) -> list[RevisionOutcome]:
        try:
            self._invoke_hook('before_run', web_config, run_id, task.task_id)
        except HookFailed as exc:
            return [_hook_failed_outcome(item, exc) for item in task.items]
        try:
            return self._run_revisions(task, web_config, run_id)
        finally:
            self._invoke_after_run(web_config, run_id, task.task_id)

    def _run_revisions(
        self,
        task: TaskDetail,
        web_config: Mapping[str, Any] | None,
        run_id: str,
    ) -> list[RevisionOutcome]:
        outcomes: dict[RevisionKey, RevisionOutcome] = {}
        inputs: list[RevisionInput] = []

        for item in task.items:
            try:
                revision_input = self._prepare_revision_input(
                    item.testpoint_id,
                    item.revision_ver,
                    require_frozen=True,
                    web_config=web_config,
                    run_id=run_id,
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
        name: str,
        web_config: Mapping[str, Any] | None,
        run_id: str,
        task_id: str,
    ) -> None:
        hook = parse_hook(web_config, name)
        if hook is None:
            return
        self._hook_caller.invoke(
            hook,
            run_id=run_id,
            test_prefix=_test_prefix(run_id),
            task_id=task_id,
        )

    def _invoke_after_run(
        self,
        web_config: Mapping[str, Any] | None,
        run_id: str,
        task_id: str,
    ) -> None:
        try:
            self._invoke_hook('after_run', web_config, run_id, task_id)
        except Exception as exc:  # noqa: BLE001 - 清理失败不能覆盖执行结论
            logger.warning(
                'after_run hook failed for task %s: %s', task_id, exc
            )

    def _prepare_revision_input(
        self,
        testpoint_id: str,
        revision_ver: int,
        *,
        require_frozen: bool,
        run_id: str,
        web_config: Mapping[str, Any] | None | object = _USE_REVISION_PROJECT,
        env_id: str | None = None,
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

        if web_config is _USE_REVISION_PROJECT:
            raw_config = self._binding_lookup.get_web_config(
                revision.project_id
            )
            resolved_config = _resolve_trial_config(raw_config, env_id)
        else:
            resolved_config = web_config  # type: ignore[assignment]
        bindings = {
            **_resolve_bindings(implementation.inputs, resolved_config),
            'run_id': run_id,
            'test_prefix': _test_prefix(run_id),
        }
        return RevisionInput(
            testpoint_id=testpoint_id,
            revision_ver=revision_ver,
            implementation=implementation,
            files=files,
            bindings=bindings,
        )


def _resolve_trial_config(
    raw_config: Mapping[str, Any] | None, env_id: str | None
) -> Mapping[str, Any] | None:
    '''试跑时按显式 env_id 或默认环境解析成执行器认识的原生配置形状。'''

    if raw_config is None:
        return None
    if not isinstance(raw_config, Mapping):
        return raw_config  # type: ignore[return-value]
    normalized = normalize_web_config(raw_config)
    if env_id is not None:
        env = get_environment(normalized, env_id)
        if env is None:
            raise BindingUnavailable(
                f'environment {env_id!r} is missing from project web_config'
            )
    else:
        env = default_environment(normalized)
        if env is None:
            raise BindingUnavailable(
                'project web_config has no environment'
            )
    if not env.get('allow_trial', True):
        raise BindingUnavailable(
            f'environment {env["id"]!r} is not allowed for trial runs'
        )
    return runtime_config(env)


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
            )
            for outcome in outcomes
        ),
        target_base_url=target_base_url,
        env_name=env_name,
        target_version=target_version,
    )


def _target_base_url(web_config: Mapping[str, Any] | None) -> str:
    '''执行目标快照：项目绑定里的 base_url，取不到时为空串。'''
    if not isinstance(web_config, Mapping):
        return ''
    value = web_config.get('base_url')
    return value if isinstance(value, str) else ''


def _resolve_bindings(
    names: Sequence[str],
    web_config: Mapping[str, Any] | None,
) -> dict[str, str]:
    if not isinstance(web_config, Mapping):
        raise BindingUnavailable(
            'project web_config is missing or not a mapping'
        )
    bindings: dict[str, str] = {}
    for name in names:
        value = web_config.get(name)
        if not isinstance(value, str) or not value.strip():
            raise BindingUnavailable(
                f'binding {name!r} is missing from project web_config'
            )
        bindings[name] = value
    return bindings


def _test_prefix(run_id: str) -> str:
    '''把运行标识收敛成全小写字母数字加下划线的数据前缀。'''

    cleaned = re.sub(r'[^a-zA-Z0-9]', '', run_id).lower()
    return f'stsd_{cleaned[:8]}'


def _hook_failed_outcome(
    item: TaskItem, error: Exception
) -> RevisionOutcome:
    return RevisionOutcome(
        testpoint_id=item.testpoint_id,
        revision_ver=item.revision_ver,
        status='not_run',
        output=f'before_run hook failed: {error}',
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
