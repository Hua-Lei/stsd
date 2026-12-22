'''按实现声明的平台选择适配器。'''

from __future__ import annotations

from collections.abc import Sequence

from stsd.shared.implementation import Implementation

from .errors import PlatformNotSupported
from .ports import PlatformAdapter
from .records import EnvironmentSignature


class PlatformRegistry:
    '''把平台标识映射到适配器；没有注册的 kind 抛 PlatformNotSupported。'''

    def __init__(
        self, platforms: Sequence[PlatformAdapter] = ()
    ) -> None:
        self._platforms: dict[str, PlatformAdapter] = {}
        for platform in platforms:
            self.register(platform)

    def register(self, platform: PlatformAdapter) -> None:
        kind = platform.kind
        if not isinstance(kind, str) or not kind.strip():
            raise ValueError('platform kind must not be empty')
        if kind in self._platforms:
            raise ValueError(f'platform {kind!r} is already registered')
        self._platforms[kind] = platform

    def get(self, kind: str) -> PlatformAdapter:
        try:
            return self._platforms[kind]
        except KeyError as exc:
            raise PlatformNotSupported(kind) from exc

    def all(self) -> tuple[PlatformAdapter, ...]:
        return tuple(self._platforms.values())

    def environment_signature(
        self, implementation: Implementation
    ) -> EnvironmentSignature:
        return self.get(implementation.kind).environment_signature(
            implementation
        )
