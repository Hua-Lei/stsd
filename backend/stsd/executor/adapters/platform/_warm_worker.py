'''常驻预热 pytest 子进程池（本地运行时复用）。

把 ``python -m pytest`` 与 ``httpx`` / ``requests`` 的冷启动开销从每次
单条试跑（``trial``）的 2~5s 压到 <0.3s；每次执行仍使用独立工作目录、
恢复环境变量与 ``sys.modules`` 并重置插件状态，超时或崩溃时自动销毁并
按需重建，保证隔离性与可靠性。
'''

from __future__ import annotations

import atexit
import importlib.util
import io
import json
import os
import signal
import subprocess
import sys
import threading
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from stsd.executor.records import CommandResult

_READY_LINE = 'STSD_WORKER_READY'
_DONE_PREFIX = 'STSD_JOB_DONE '
_RESULT_FILE = '_stsd_warm_result.json'
_START_TIMEOUT = 15.0


def _kill_process_tree(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if hasattr(os, 'killpg'):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            pass
    else:
        try:
            subprocess.run(
                ['taskkill', '/F', '/T', '/PID', str(process.pid)],
                capture_output=True,
                check=False,
                timeout=5,
            )
        except OSError:
            pass
    try:
        process.kill()
    except OSError:
        pass
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass


class _WorkerProcess:
    def __init__(self, python: str) -> None:
        self._proc = subprocess.Popen(
            [python, '-u', str(Path(__file__).resolve())],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding='utf-8',
            errors='replace',
            start_new_session=True,
        )
        self.alive = self._wait_for_line(_READY_LINE, timeout=_START_TIMEOUT)
        if not self.alive:
            self.kill()

    def _wait_for_line(self, expected: str, *, timeout: float) -> bool:
        stdout = self._proc.stdout
        if stdout is None:
            return False
        matched = False
        finished = threading.Event()

        def reader() -> None:
            nonlocal matched
            try:
                for line in stdout:
                    if line.strip() == expected:
                        matched = True
                        return
            except Exception:
                pass
            finally:
                finished.set()

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        finished.wait(timeout=timeout)
        return matched

    def execute(
        self,
        *,
        cwd: Path,
        main_file: str,
        env: Mapping[str, str],
        junit: str,
        timeout: float,
    ) -> CommandResult | None:
        if not self.alive or self._proc.poll() is not None:
            self.kill()
            return None
        stdin = self._proc.stdin
        stdout = self._proc.stdout
        if stdin is None or stdout is None:
            self.kill()
            return None

        job_id = uuid.uuid4().hex
        result_path = cwd / _RESULT_FILE
        payload = json.dumps(
            {
                'job_id': job_id,
                'cwd': str(cwd),
                'main_file': main_file,
                'env': {str(k): str(v) for k, v in env.items()},
                'junit': junit,
                'result_file': _RESULT_FILE,
            },
            ensure_ascii=False,
        )
        expected = _DONE_PREFIX + job_id
        matched = False
        finished = threading.Event()

        def reader() -> None:
            nonlocal matched
            try:
                for line in stdout:
                    if line.strip() == expected:
                        matched = True
                        return
            except Exception:
                pass
            finally:
                finished.set()

        thread = threading.Thread(target=reader, daemon=True)
        try:
            stdin.write(payload + '\n')
            stdin.flush()
        except OSError:
            self.kill()
            return None

        thread.start()
        if not finished.wait(timeout=timeout):
            self.kill()
            return CommandResult(
                exit_code=-9, stdout='', stderr='', timed_out=True
            )
        if not matched:
            self.kill()
            return None

        try:
            raw = json.loads(result_path.read_text(encoding='utf-8'))
            result_path.unlink(missing_ok=True)
        except Exception:
            self.kill()
            return None
        return CommandResult(
            exit_code=int(raw.get('exit_code', 3)),
            stdout=str(raw.get('stdout', '')),
            stderr=str(raw.get('stderr', '')),
        )

    def kill(self) -> None:
        self.alive = False
        _kill_process_tree(self._proc)


class WarmWorkerPool:
    def __init__(self, python: str, max_workers: int = 2) -> None:
        self._python = python
        self._max_workers = max(1, max_workers)
        self._lock = threading.Lock()
        self._idle: list[_WorkerProcess] = []
        self._closed = False
        self._warming = False
        atexit.register(self.close)

    def warmup(self) -> None:
        with self._lock:
            if self._closed or self._idle or self._warming:
                return
            self._warming = True

        def _spawn() -> None:
            worker: _WorkerProcess | None = None
            try:
                worker = _WorkerProcess(self._python)
                if not worker.alive:
                    worker = None
            except Exception:
                worker = None
            with self._lock:
                self._warming = False
                if worker is None:
                    return
                if self._closed or len(self._idle) >= self._max_workers:
                    worker.kill()
                else:
                    self._idle.append(worker)

        threading.Thread(
            target=_spawn, name='stsd-pytest-warmup', daemon=True
        ).start()

    def run(
        self,
        *,
        cwd: Path,
        main_file: str,
        env: Mapping[str, str],
        junit: str,
        timeout: float,
    ) -> CommandResult | None:
        worker: _WorkerProcess | None = None
        with self._lock:
            if self._closed:
                return None
            while self._idle:
                candidate = self._idle.pop()
                if candidate.alive:
                    worker = candidate
                    break
        if worker is None:
            try:
                worker = _WorkerProcess(self._python)
            except Exception:
                return None
            if not worker.alive:
                return None

        result = worker.execute(
            cwd=cwd,
            main_file=main_file,
            env=env,
            junit=junit,
            timeout=timeout,
        )
        if result is not None and not result.timed_out and worker.alive:
            with self._lock:
                if not self._closed and len(self._idle) < self._max_workers:
                    self._idle.append(worker)
                    return result
        worker.kill()
        return result

    def close(self) -> None:
        with self._lock:
            self._closed = True
            workers = list(self._idle)
            self._idle.clear()
        for worker in workers:
            worker.kill()


# ---------------------------------------------------------------------------
# 子进程入口
# ---------------------------------------------------------------------------
def _load_trace_plugin() -> Any:
    plugin_path = Path(__file__).with_name('_http_traces_plugin.py')
    spec = importlib.util.spec_from_file_location(
        '_stsd_http_traces', plugin_path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f'failed to load plugin from {plugin_path}')
    module = importlib.util.module_from_spec(spec)
    sys.modules['_stsd_http_traces'] = module
    spec.loader.exec_module(module)
    return module


def _worker_main() -> None:
    proto_out = os.fdopen(os.dup(1), 'w', encoding='utf-8', buffering=1)
    # 避免脚本所在目录遮蔽标准 pytest 包（同目录下有 pytest.py 适配器）。
    script_dir = str(Path(__file__).resolve().parent)
    sys.path[:] = [
        entry for entry in sys.path if str(Path(entry or '.').resolve()) != script_dir
    ]
    import pytest

    for optional in ('httpx', 'requests'):
        try:
            __import__(optional)
        except Exception:
            pass
    plugin = _load_trace_plugin()

    proto_out.write(_READY_LINE + '\n')
    proto_out.flush()

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        job = json.loads(line)
        job_id = str(job['job_id'])
        cwd = str(job['cwd'])
        cwd_resolved = Path(cwd).resolve()
        main_file = str(job['main_file'])
        junit = str(job['junit'])
        result_file = str(job['result_file'])
        job_env = job.get('env') or {}

        orig_cwd = os.getcwd()
        orig_env = os.environ.copy()
        orig_sys_path = list(sys.path)
        orig_modules = set(sys.modules.keys())
        orig_stdout = sys.stdout
        orig_stderr = sys.stderr
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        exit_code = 3

        try:
            plugin.reset_state()
            os.chdir(cwd)
            os.environ.update({str(k): str(v) for k, v in job_env.items()})
            sys.path.insert(0, cwd)
            sys.stdout = out_buf
            sys.stderr = err_buf
            exit_code = int(
                pytest.main(
                    [
                        main_file,
                        '--import-mode=importlib',
                        '--capture=sys',
                        '-p',
                        'no:cacheprovider',
                        '-q',
                        '--tb=line',
                        f'--junitxml={junit}',
                    ],
                    plugins=[plugin],
                )
            )
        except SystemExit as exc:
            exit_code = int(exc.code) if isinstance(exc.code, int) else 1
        except Exception as exc:
            err_buf.write(f'{type(exc).__name__}: {exc}\n')
            exit_code = 3
        finally:
            sys.stdout = orig_stdout
            sys.stderr = orig_stderr
            try:
                os.chdir(orig_cwd)
            except OSError:
                pass
            sys.path[:] = orig_sys_path
            os.environ.clear()
            os.environ.update(orig_env)
            for name in list(sys.modules.keys()):
                if name in orig_modules:
                    continue
                mod = sys.modules.get(name)
                mod_file = getattr(mod, '__file__', None)
                if isinstance(mod_file, str):
                    try:
                        if Path(mod_file).resolve().is_relative_to(cwd_resolved):
                            sys.modules.pop(name, None)
                    except (OSError, ValueError):
                        pass
                elif name == 'tests' or name.startswith('tests.'):
                    sys.modules.pop(name, None)

        Path(cwd, result_file).write_text(
            json.dumps(
                {
                    'exit_code': exit_code,
                    'stdout': out_buf.getvalue(),
                    'stderr': err_buf.getvalue(),
                },
                ensure_ascii=False,
            ),
            encoding='utf-8',
        )
        proto_out.write(f'{_DONE_PREFIX}{job_id}\n')
        proto_out.flush()


if __name__ == '__main__':
    _worker_main()
