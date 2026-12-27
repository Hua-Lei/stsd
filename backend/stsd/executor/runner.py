'''单条修订的执行逻辑。

Runner 只负责“给定声明、文件、绑定，建沙箱并跑出结论”。它不读数据库、
不写队列、不发事件，队列 Worker 和同步试跑共用这一段。
'''

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor

from stsd.shared.execution import OutcomeKind
from stsd.shared.implementation import Implementation

from .errors import (
    ExecutionTimeout,
    PlatformNotSupported,
    SandboxBroken,
)
from .ordering import group_by_environment
from .platforms import PlatformRegistry
from .ports import PlatformAdapter, Sandbox, SandboxFactory
from .records import (
    EnvironmentSignature,
    RevisionInput,
    RevisionKey,
    RevisionOutcome,
)

logger = logging.getLogger(__name__)


class RevisionRunner:
    def __init__(
        self,
        sandbox_factory: SandboxFactory,
        platform: PlatformAdapter | PlatformRegistry,
        *,
        revision_timeout: float = 300.0,
        batch_size: int = 25,
        batch_workers: int = 4,
    ) -> None:
        self._sandbox_factory = sandbox_factory
        if isinstance(platform, PlatformRegistry):
            self._platforms = platform
        else:
            self._platforms = PlatformRegistry([platform])
        self._revision_timeout = revision_timeout
        self._batch_size = max(1, batch_size)
        self._batch_workers = max(1, batch_workers)

    def run(
        self, inputs: Sequence[RevisionInput]
    ) -> list[RevisionOutcome]:
        '''按环境签名排序执行，返回与输入同序的结论列表。'''
        if not inputs:
            return []

        outcomes: dict[RevisionKey, RevisionOutcome] = {}
        runnable: list[RevisionInput] = []
        for item in inputs:
            try:
                self._platforms.get(item.implementation.kind)
            except PlatformNotSupported as exc:
                outcomes[item.key] = _not_run_outcome(item, exc)
            else:
                runnable.append(item)

        for signature, group in group_by_environment(
            runnable, self._platforms
        ):
            self._run_group(signature, group, outcomes)
        return [outcomes[item.key] for item in inputs]

    def run_one(self, item: RevisionInput) -> RevisionOutcome:
        return self.run([item])[0]

    def warmup(self) -> None:
        for platform in self._platforms.all():
            warmup = getattr(platform, 'warmup', None)
            if callable(warmup):
                warmup()

    def close(self) -> None:
        for platform in self._platforms.all():
            close = getattr(platform, 'close', None)
            if callable(close):
                close()

    # ------------------------------------------------------------------ 分组
    def _run_group(
        self,
        signature: EnvironmentSignature,
        group: list[RevisionInput],
        outcomes: dict[RevisionKey, RevisionOutcome],
    ) -> None:
        try:
            sandbox = self._create_prepared(
                signature, group[0].implementation
            )
        except Exception as exc:  # noqa: BLE001 - 建不起来一律记 not_run
            self._mark_not_run(group, outcomes, exc)
            return

        try:
            platform = self._platforms.get(group[0].implementation.kind)
            fallback: list[RevisionInput] = []
            if (
                len(group) > 1
                and hasattr(platform, 'run_batch')
                and not getattr(platform, 'exclusive', False)
            ):
                chunks: list[list[RevisionInput]] = []
                by_bindings: dict[tuple[tuple[str, str], ...], list[RevisionInput]] = {}
                for item in group:
                    if len(item.files) == 1:
                        key = tuple(sorted(item.bindings.items()))
                        by_bindings.setdefault(key, []).append(item)
                    else:
                        fallback.append(item)
                for bound_items in by_bindings.values():
                    for i in range(0, len(bound_items), self._batch_size):
                        chunk = bound_items[i : i + self._batch_size]
                        if len(chunk) > 1:
                            chunks.append(chunk)
                        else:
                            fallback.extend(chunk)
                if chunks:
                    fallback.extend(
                        self._run_chunks(sandbox, platform, chunks, outcomes)
                    )
            else:
                fallback = group

            for index, item in enumerate(fallback):
                if sandbox is None:
                    try:
                        sandbox = self._create_prepared(
                            signature, item.implementation
                        )
                    except Exception as exc:  # noqa: BLE001
                        self._mark_not_run(fallback[index:], outcomes, exc)
                        return
                completed = self._run_one(sandbox, item, outcomes)
                if not completed or not sandbox.is_healthy:
                    self._close(sandbox)
                    sandbox = None
        finally:
            if sandbox is not None:
                self._close(sandbox)

    def _run_chunks(
        self,
        sandbox: Sandbox,
        platform: PlatformAdapter,
        chunks: list[list[RevisionInput]],
        outcomes: dict[RevisionKey, RevisionOutcome],
    ) -> list[RevisionInput]:
        def run_chunk(
            chunk_idx: int, chunk: list[RevisionInput]
        ) -> tuple[list[RevisionInput], list[object] | None, float]:
            started = time.perf_counter()
            try:
                with sandbox.workspace(f'batch-{chunk_idx}') as workspace:
                    results = platform.run_batch(  # type: ignore[attr-defined]
                        workspace,
                        [(item.implementation, item.files) for item in chunk],
                        chunk[0].bindings,
                        self._revision_timeout,
                    )
                return chunk, results, _elapsed_ms(started)
            except Exception:
                logger.warning(
                    'batch pytest chunk %d failed; falling back to single runs',
                    chunk_idx,
                    exc_info=True,
                )
                return chunk, None, _elapsed_ms(started)

        fallback: list[RevisionInput] = []
        max_workers = min(self._batch_workers, len(chunks))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [
                pool.submit(run_chunk, idx, chunk)
                for idx, chunk in enumerate(chunks)
            ]
            for future in futures:
                chunk, results, chunk_ms = future.result()
                if results is None or len(results) != len(chunk):
                    fallback.extend(chunk)
                    continue
                per_item_fallback = round(chunk_ms / len(chunk), 1)
                for item, result in zip(chunk, results):
                    if result is None:
                        fallback.append(item)
                        continue
                    duration_ms = round(
                        sum(c.duration_ms for c in result.checks), 1
                    )
                    outcomes[item.key] = RevisionOutcome(
                        testpoint_id=item.testpoint_id,
                        revision_ver=item.revision_ver,
                        status=result.status,
                        output=result.output,
                        duration_ms=duration_ms or per_item_fallback,
                        checks=result.checks,
                        http_traces=result.http_traces,
                        perf_metrics=result.perf_metrics,
                    )
        return fallback

    def _create_prepared(
        self,
        signature: EnvironmentSignature,
        implementation: Implementation,
    ) -> Sandbox:
        platform = self._platforms.get(implementation.kind)
        sandbox = self._sandbox_factory.create(signature)
        try:
            platform.prepare(sandbox, implementation)
        except Exception:
            self._close(sandbox)
            raise
        return sandbox

    # ------------------------------------------------------------------ 单条
    def _run_one(
        self,
        sandbox: Sandbox,
        item: RevisionInput,
        outcomes: dict[RevisionKey, RevisionOutcome],
    ) -> bool:
        '''执行一条修订；返回执行过程本身是否完成（沙箱健康另查）。'''
        started = time.perf_counter()
        try:
            with sandbox.workspace(
                f'{item.testpoint_id}-{item.revision_ver}'
            ) as workspace:
                platform = self._platforms.get(item.implementation.kind)
                result = platform.run(
                    workspace,
                    item.implementation,
                    item.files,
                    item.bindings,
                    self._revision_timeout,
                )
            outcomes[item.key] = RevisionOutcome(
                testpoint_id=item.testpoint_id,
                revision_ver=item.revision_ver,
                status=result.status,
                output=result.output,
                duration_ms=_elapsed_ms(started),
                checks=result.checks,
                http_traces=result.http_traces,
                perf_metrics=result.perf_metrics,
            )
        except SandboxBroken as exc:
            outcomes[item.key] = _error_outcome(item, exc, started)
            return False
        except ExecutionTimeout as exc:
            outcomes[item.key] = _error_outcome(
                item, exc, started, outcome_kind='timeout'
            )
        except Exception as exc:  # noqa: BLE001 - 平台错误也要落成结论
            outcomes[item.key] = _error_outcome(item, exc, started)
        return True

    def _mark_not_run(
        self,
        group: Sequence[RevisionInput],
        outcomes: dict[RevisionKey, RevisionOutcome],
        error: Exception,
    ) -> None:
        for item in group:
            outcomes[item.key] = _not_run_outcome(item, error)

    def _close(self, sandbox: Sandbox) -> None:
        try:
            sandbox.close()
        except Exception:
            logger.warning('failed to close sandbox', exc_info=True)


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


def _not_run_outcome(
    item: RevisionInput, error: Exception
) -> RevisionOutcome:
    return RevisionOutcome(
        testpoint_id=item.testpoint_id,
        revision_ver=item.revision_ver,
        status='not_run',
        output=str(error),
        outcome_kind='not_run',
    )


def _error_outcome(
    item: RevisionInput,
    error: Exception,
    started: float,
    *,
    outcome_kind: OutcomeKind | None = None,
) -> RevisionOutcome:
    return RevisionOutcome(
        testpoint_id=item.testpoint_id,
        revision_ver=item.revision_ver,
        status='error',
        output=str(error),
        duration_ms=_elapsed_ms(started),
        outcome_kind=outcome_kind,
    )
