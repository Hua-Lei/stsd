'''平台适配器的默认装配。'''

from __future__ import annotations

import sys
from collections.abc import Sequence

from stsd.executor.ports import PlatformAdapter

from .k6 import K6Platform
from .pytest import PytestPlatform

__all__ = ['K6Platform', 'PytestPlatform', 'default_platforms']


def default_platforms(
    *,
    runtime: str,
    http_timeout: float | None = 4.0,
    k6_bin: str = 'k6',
    k6_max_vus: int = 100,
    k6_max_duration_seconds: float = 120.0,
    k6_auto_download: bool = True,
    k6_cache_dir: str = '.stsd/tools/k6',
    k6_download_base_url: str = 'https://github.com/grafana/k6/releases/download',
) -> Sequence[PlatformAdapter]:
    '''按运行时给出默认平台；新增平台在这里注册，不动执行器核心。'''
    is_docker = runtime == 'docker'
    k6 = K6Platform(
        k6_bin='k6' if is_docker else k6_bin,
        max_vus=k6_max_vus,
        max_duration_seconds=k6_max_duration_seconds,
        auto_download=False if is_docker else k6_auto_download,
        cache_dir=k6_cache_dir,
        download_base_url=k6_download_base_url,
    )
    if is_docker:
        return (
            PytestPlatform(
                python='python',
                install_pytest=True,
                install_requirements=True,
                http_timeout=http_timeout,
                warm_worker=False,
            ),
            k6,
        )
    return (
        PytestPlatform(
            python=sys.executable,
            install_pytest=False,
            install_requirements=False,
            http_timeout=http_timeout,
            warm_worker=True,
        ),
        k6,
    )
