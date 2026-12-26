"""测试点实现声明。

一条实现声明说明它跑在哪个平台、由哪些文件构成、需要什么环境、执行时
要填入哪些绑定。声明只保存包内路径和内容哈希，文件内容由用例库的
``get_implementation_files`` 读取，形状见 docs/contracts/implementation-spec.md。

声明按平台选择一个自校验的数据类；平台特有的运行字段与平台字段放在同一个
类里，不再拆成独立的形状对象。
"""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar, Self

PYTEST_KIND = 'pytest'
PYTEST_BASE_URL = 'base_url'
K6_KIND = 'k6'
K6_BASE_URL = 'base_url'
K6_DEFAULT_VERSION = '0.54'

_HASH_RE = re.compile(r'^sha256:[0-9a-f]{64}$')
_PYTHON_VERSION_RE = re.compile(r'^\d+\.\d+(?:\.\d+)?$')
_K6_VERSION_RE = re.compile(r'^(?:\d+\.\d+(?:\.\d+)?|latest|\*)$')
_K6_DURATION_PART_RE = re.compile(r'(\d+)(ms|s|m|h)')
_K6_DURATION_RE = re.compile(r'^(?:\d+(?:ms|s|m|h))+$')
_INPUT_NAME_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')


class InvalidImplementation(ValueError):
    """实现声明的形状或取值不合法。"""


def hash_content(content: str) -> str:
    """返回 ``sha256:<hex>`` 形式的内容哈希。"""
    if not isinstance(content, str):
        raise InvalidImplementation('file content must be a string')
    return 'sha256:' + hashlib.sha256(content.encode('utf-8')).hexdigest()


def is_content_hash(value: object) -> bool:
    return isinstance(value, str) and bool(_HASH_RE.fullmatch(value))


def _validate_content_hash(value: object) -> str:
    if not is_content_hash(value):
        raise InvalidImplementation(
            'content_hash must look like sha256:<64 hex characters>'
        )
    return value


def _validate_path(value: object, field: str = 'path') -> str:
    if not isinstance(value, str) or not value:
        raise InvalidImplementation(f'{field} must not be empty')
    if value.startswith('/') or '\\' in value or '\x00' in value:
        raise InvalidImplementation(
            f'{field} must be a relative POSIX path'
        )
    if any(part in ('', '.', '..') for part in value.split('/')):
        raise InvalidImplementation(
            f'{field} must not contain empty, "." or ".." segments'
        )
    return value


def _as_mapping(value: object, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise InvalidImplementation(f'{field} must be an object')
    return value


def _validate_inputs(value: object) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise InvalidImplementation('inputs must be a list of names')
    names = tuple(value)
    if not names:
        raise InvalidImplementation('inputs must not be empty')
    for name in names:
        if not isinstance(name, str) or not _INPUT_NAME_RE.fullmatch(name):
            raise InvalidImplementation(
                f'invalid input name {name!r}; expected a variable name'
            )
    if len(set(names)) != len(names):
        raise InvalidImplementation('inputs must not contain duplicates')
    return names


def _validate_python_version(value: object) -> str:
    if not isinstance(value, str) or not _PYTHON_VERSION_RE.fullmatch(value):
        raise InvalidImplementation('python_version must look like "3.14"')
    return value


def _normalize_pip(value: object) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise InvalidImplementation('pip must be a list of strings')
    lines: list[str] = []
    for line in value:
        if not isinstance(line, str):
            raise InvalidImplementation('pip must be a list of strings')
        stripped = line.strip()
        if not stripped:
            continue
        if '\n' in stripped or '\r' in stripped:
            raise InvalidImplementation(
                'each pip requirement must be a single line'
            )
        if stripped.startswith('-'):
            raise InvalidImplementation(
                'pip requirement lines must not start with "-"'
            )
        lines.append(stripped)
    return tuple(sorted(set(lines)))


@dataclass(frozen=True)
class File:
    """实现包里的一个文件，身份是包内路径，内容由哈希定位。"""

    path: str
    content_hash: str

    def __post_init__(self) -> None:
        _validate_path(self.path)
        _validate_content_hash(self.content_hash)

    def to_dict(self) -> dict[str, str]:
        return {'path': self.path, 'content_hash': self.content_hash}

    @classmethod
    def from_dict(cls, data: object) -> File:
        raw = _as_mapping(data, 'file')
        try:
            path = raw['path']
            content_hash = raw['content_hash']
        except KeyError as exc:
            raise InvalidImplementation(
                f'file is missing {exc.args[0]!r}'
            ) from exc
        return cls(path=path, content_hash=content_hash)


@dataclass(frozen=True)
class Package:
    """一份实现携带的文件集合；按路径排序，路径唯一。"""

    files: tuple[File, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.files, tuple) or not self.files:
            raise InvalidImplementation(
                'package must contain at least one file'
            )
        if not all(isinstance(item, File) for item in self.files):
            raise InvalidImplementation('package files must be File objects')
        paths = [item.path for item in self.files]
        if len(set(paths)) != len(paths):
            raise InvalidImplementation('package has duplicate file paths')
        object.__setattr__(
            self, 'files', tuple(sorted(self.files, key=lambda item: item.path))
        )

    def paths(self) -> frozenset[str]:
        return frozenset(item.path for item in self.files)

    def to_dict(self) -> dict[str, list[dict[str, str]]]:
        return {'files': [item.to_dict() for item in self.files]}

    @classmethod
    def from_dict(cls, data: object) -> Package:
        raw = _as_mapping(data, 'source')
        files = raw.get('files')
        if not isinstance(files, Sequence) or isinstance(files, (str, bytes)):
            raise InvalidImplementation('source.files must be a list')
        return cls(tuple(File.from_dict(item) for item in files))

    @classmethod
    def from_files(cls, files: Mapping[str, str]) -> Package:
        """按 ``{路径: 内容}`` 建立包，并计算每个文件的内容哈希。"""
        if not isinstance(files, Mapping) or not files:
            raise InvalidImplementation('files must be a non-empty mapping')
        entries: list[File] = []
        for path, content in files.items():
            _validate_path(path)
            if not isinstance(content, str):
                raise InvalidImplementation(
                    f'file content for {path!r} must be a string'
                )
            entries.append(File(path=path, content_hash=hash_content(content)))
        return cls(tuple(entries))


def package_from_files(files: Mapping[str, str]) -> Package:
    return Package.from_files(files)


class Implementation(ABC):
    """所有平台实现声明的抽象基类；子类声明 ``kind`` 即自动注册。

    下游模块只依赖这个抽象边界，按 ``kind`` 通过 ``parse_implementation``
    取到具体平台数据类；新增平台不需要改任何解析分支。
    """

    kind: ClassVar[str]
    source: Package
    inputs: tuple[str, ...]

    _registry: ClassVar[dict[str, type[Implementation]]] = {}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        kind = cls.__dict__.get('kind')
        if kind is None:
            return
        if not isinstance(kind, str) or not kind:
            raise ValueError('implementation kind must be a non-empty string')
        if kind in Implementation._registry:
            raise ValueError(f'duplicate implementation kind {kind!r}')
        Implementation._registry[kind] = cls

    def _validate_common(self) -> None:
        if not isinstance(self.source, Package):
            raise InvalidImplementation('source must be a Package')
        object.__setattr__(self, 'inputs', _validate_inputs(self.inputs))

    @abstractmethod
    def to_dict(self) -> dict[str, Any]: ...

    @classmethod
    @abstractmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self: ...


@dataclass(frozen=True)
class PytestImplementation(Implementation):
    """pytest 平台的实现声明。

    通用字段是 ``kind``、``source``、``inputs``；``python_version``、``pip``
    与 ``main_file`` 由 pytest 平台自己校验。``to_dict`` 仍输出历史形状
    （``requirements`` + ``runtime_spec``），已有库记录、HTTP 返回和前端
    编辑器不必跟着改；``from_dict`` 同时接受历史形状、平铺形状与 ``spec``
    形状。
    """

    kind: ClassVar[str] = PYTEST_KIND
    source: Package
    python_version: str
    main_file: str
    inputs: tuple[str, ...] = (PYTEST_BASE_URL,)
    pip: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        self._validate_common()
        _validate_python_version(self.python_version)
        _validate_path(self.main_file, 'main_file')
        object.__setattr__(self, 'pip', _normalize_pip(self.pip))
        if self.main_file not in self.source.paths():
            raise InvalidImplementation(
                'main_file must be one of the source files'
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            'kind': self.kind,
            'source': self.source.to_dict(),
            'requirements': {
                'python_version': self.python_version,
                'pip': list(self.pip),
            },
            'runtime_spec': {'main_file': self.main_file},
            'inputs': list(self.inputs),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        raw = _as_mapping(data, 'implementation')
        if 'source' not in raw:
            raise InvalidImplementation('implementation is missing "source"')
        source = Package.from_dict(raw['source'])

        if 'spec' in raw:
            platform = _as_mapping(raw['spec'], 'spec')
        elif 'requirements' in raw or 'runtime_spec' in raw:
            requirements = _as_mapping(
                raw.get('requirements', {}), 'requirements'
            )
            runtime_spec = _as_mapping(
                raw.get('runtime_spec', {}), 'runtime_spec'
            )
            platform = {**requirements, **runtime_spec}
        else:
            platform = raw
        try:
            python_version = platform['python_version']
            main_file = platform['main_file']
        except KeyError as exc:
            raise InvalidImplementation(
                f'implementation is missing {exc.args[0]!r}'
            ) from exc

        return cls(
            source=source,
            python_version=python_version,
            main_file=main_file,
            inputs=tuple(raw.get('inputs', (PYTEST_BASE_URL,))),
            pip=tuple(platform.get('pip', ())),
        )


def _validate_k6_version(value: object) -> str:
    if not isinstance(value, str) or not _K6_VERSION_RE.fullmatch(
        value.strip()
    ):
        raise InvalidImplementation(
            'k6_version must look like "0.54", "latest" or "*"'
        )
    return value.strip()


def _validate_optional_positive_int(value: object, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise InvalidImplementation(f'{field} must be a positive integer')
    return value


def parse_k6_duration_seconds(value: str) -> float:
    '''把 k6 时长字符串（如 "10s"、"1m30s"、"500ms"）换算成秒。'''

    cleaned = value.strip()
    if not _K6_DURATION_RE.fullmatch(cleaned):
        raise InvalidImplementation(
            f'invalid k6 duration {value!r}; expected forms like "10s" or "1m30s"'
        )
    total = 0.0
    for amount_text, unit in _K6_DURATION_PART_RE.findall(cleaned):
        amount = int(amount_text)
        if unit == 'ms':
            total += amount / 1000.0
        elif unit == 's':
            total += amount
        elif unit == 'm':
            total += amount * 60.0
        elif unit == 'h':
            total += amount * 3600.0
    if total <= 0:
        raise InvalidImplementation('duration must be greater than zero')
    return total


def _validate_optional_k6_duration(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise InvalidImplementation(
            'duration must be a non-empty k6 duration string (e.g. "10s")'
        )
    cleaned = value.strip()
    parse_k6_duration_seconds(cleaned)
    return cleaned


@dataclass(frozen=True)
class K6Implementation(Implementation):
    '''k6 性能测试平台的实现声明。

    ``main_file`` 为 k6 JS 入口脚本；``vus``、``duration`` 与 ``iterations``
    为可选的运行时覆盖参数，省略时使用脚本内 ``export const options``。
    '''

    kind: ClassVar[str] = K6_KIND
    source: Package
    main_file: str
    inputs: tuple[str, ...] = (K6_BASE_URL,)
    k6_version: str = K6_DEFAULT_VERSION
    vus: int | None = None
    duration: str | None = None
    iterations: int | None = None

    def __post_init__(self) -> None:
        self._validate_common()
        object.__setattr__(
            self, 'k6_version', _validate_k6_version(self.k6_version)
        )
        _validate_path(self.main_file, 'main_file')
        if self.main_file not in self.source.paths():
            raise InvalidImplementation(
                'main_file must be one of the source files'
            )
        object.__setattr__(
            self, 'vus', _validate_optional_positive_int(self.vus, 'vus')
        )
        object.__setattr__(
            self, 'duration', _validate_optional_k6_duration(self.duration)
        )
        object.__setattr__(
            self,
            'iterations',
            _validate_optional_positive_int(self.iterations, 'iterations'),
        )

    def to_dict(self) -> dict[str, Any]:
        runtime_spec: dict[str, Any] = {'main_file': self.main_file}
        if self.vus is not None:
            runtime_spec['vus'] = self.vus
        if self.duration is not None:
            runtime_spec['duration'] = self.duration
        if self.iterations is not None:
            runtime_spec['iterations'] = self.iterations
        return {
            'kind': self.kind,
            'source': self.source.to_dict(),
            'requirements': {'k6_version': self.k6_version},
            'runtime_spec': runtime_spec,
            'inputs': list(self.inputs),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        raw = _as_mapping(data, 'implementation')
        if 'source' not in raw:
            raise InvalidImplementation('implementation is missing "source"')
        source = Package.from_dict(raw['source'])

        if 'spec' in raw:
            platform = _as_mapping(raw['spec'], 'spec')
        elif 'requirements' in raw or 'runtime_spec' in raw:
            requirements = _as_mapping(
                raw.get('requirements', {}), 'requirements'
            )
            runtime_spec = _as_mapping(
                raw.get('runtime_spec', {}), 'runtime_spec'
            )
            platform = {**requirements, **runtime_spec}
        else:
            platform = raw
        try:
            main_file = platform['main_file']
        except KeyError as exc:
            raise InvalidImplementation(
                f'implementation is missing {exc.args[0]!r}'
            ) from exc

        return cls(
            source=source,
            main_file=main_file,
            inputs=tuple(raw.get('inputs', (K6_BASE_URL,))),
            k6_version=platform.get('k6_version', K6_DEFAULT_VERSION),
            vus=platform.get('vus'),
            duration=platform.get('duration'),
            iterations=platform.get('iterations'),
        )


def parse_implementation(data: object) -> Implementation:
    """按 ``kind`` 把 JSON 形状的实现声明分发给已注册的平台数据类。"""
    raw = _as_mapping(data, 'implementation')
    kind = raw.get('kind')
    cls = Implementation._registry.get(kind) if isinstance(kind, str) else None
    if cls is None:
        raise InvalidImplementation(
            f'unsupported implementation kind {kind!r}'
        )
    return cls.from_dict(raw)


def validate_implementation(value: object) -> Implementation:
    """重新校验一份已构造的声明，供冻结等闸口使用。"""
    if not isinstance(value, Implementation):
        raise InvalidImplementation(
            'implementation must be an Implementation'
        )
    return parse_implementation(value.to_dict())
