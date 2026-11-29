'''平台适配器的默认装配。'''

from __future__ import annotations

import sys
from collections.abc import Sequence

from stsd.executor.ports import PlatformAdapter

from .pytest import PytestPlatform

__all__ = ['PytestPlatform', 'default_platforms']


def default_platforms(
    *, runtime: str, image_prefix: str = 'python'
) -> Sequence[PlatformAdapter]:
    '''按运行时给出默认平台；新增平台在这里注册，不动执行器核心。'''
    if runtime == 'docker':
        return (
            PytestPlatform(
                python='python',
                install_pytest=True,
                install_requirements=True,
                image_prefix=image_prefix,
            ),
        )
    return (
        PytestPlatform(
            python=sys.executable,
            install_pytest=False,
            install_requirements=False,
            image_prefix=image_prefix,
        ),
    )
