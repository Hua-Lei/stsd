'''实现声明与本地内容存储的单元测试。'''

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from stsd.library import ImplementationFileMissing
from stsd.library.adapters.files import LocalFileStore
from stsd.shared.implementation import (
    PYTEST_KIND,
    File,
    Implementation,
    InvalidImplementation,
    Package,
    PytestImplementation,
    hash_content,
    package_from_files,
    parse_implementation,
    validate_implementation,
)


def make_implementation(
    files: dict[str, str] | None = None,
    *,
    main_file: str = 'tests/test_demo.py',
    inputs: tuple[str, ...] = ('base_url',),
    python_version: str = '3.14',
    pip: tuple[str, ...] = (),
) -> PytestImplementation:
    source = package_from_files(
        files or {main_file: 'def test_ok():\n    assert True\n'}
    )
    return PytestImplementation(
        source=source,
        python_version=python_version,
        main_file=main_file,
        inputs=inputs,
        pip=pip,
    )


class ImplementationContractTest(unittest.TestCase):
    def test_package_hashes_and_sorts_files(self) -> None:
        package = package_from_files({'b.py': 'b', 'a.py': 'a'})
        self.assertEqual([item.path for item in package.files], ['a.py', 'b.py'])
        self.assertEqual(
            package.files[0].content_hash, hash_content('a')
        )
        self.assertEqual(package.paths(), frozenset({'a.py', 'b.py'}))

    def test_package_rejects_unsafe_paths(self) -> None:
        for path in ('/abs.py', '../up.py', 'a/../b.py', 'a//b.py', 'a/',
                     'a\\b.py'):
            with self.subTest(path=path), self.assertRaises(
                InvalidImplementation
            ):
                package_from_files({path: 'x'})

    def test_package_rejects_duplicate_paths(self) -> None:
        with self.assertRaises(InvalidImplementation):
            Package(
                (
                    File('a.py', hash_content('a')),
                    File('a.py', hash_content('b')),
                )
            )

    def test_package_rejects_non_string_content(self) -> None:
        with self.assertRaises(InvalidImplementation):
            package_from_files({'a.py': b'bytes'})  # type: ignore[dict-item]

    def test_accepts_valid_declaration(self) -> None:
        implementation = make_implementation()
        self.assertEqual(implementation.kind, 'pytest')
        self.assertEqual(implementation.inputs, ('base_url',))
        self.assertEqual(implementation.pip, ())
        self.assertEqual(implementation.main_file, 'tests/test_demo.py')
        self.assertEqual(implementation.python_version, '3.14')

    def test_kind_is_class_level_declaration(self) -> None:
        self.assertEqual(PytestImplementation.kind, PYTEST_KIND)
        with self.assertRaises(TypeError):
            PytestImplementation(
                kind='unittest',
                source=package_from_files({'a.py': 'x'}),
                python_version='3.14',
                main_file='a.py',
            )

    def test_requires_main_file_in_package(self) -> None:
        with self.assertRaises(InvalidImplementation):
            make_implementation(
                {'tests/other.py': 'x = 1\n'},
                main_file='tests/missing.py',
            )

    def test_allows_custom_inputs(self) -> None:
        implementation = make_implementation(
            inputs=('base_url', 'api_token')
        )
        self.assertEqual(
            implementation.inputs, ('base_url', 'api_token')
        )

    def test_rejects_empty_inputs(self) -> None:
        with self.assertRaises(InvalidImplementation):
            make_implementation(inputs=())

    def test_rejects_invalid_input_names(self) -> None:
        for name in ('', 'bad-name', '1token', 'has space', 'a.b'):
            with self.subTest(name=name), self.assertRaises(
                InvalidImplementation
            ):
                make_implementation(inputs=(name,))

    def test_rejects_duplicate_inputs(self) -> None:
        with self.assertRaises(InvalidImplementation):
            make_implementation(inputs=('base_url', 'base_url'))

    def test_validates_python_version_and_pip_lines(self) -> None:
        with self.assertRaises(InvalidImplementation):
            make_implementation(python_version='latest')
        with self.assertRaises(InvalidImplementation):
            make_implementation(pip=('a\nb',))
        with self.assertRaises(InvalidImplementation):
            make_implementation(pip=('-e .',))

    def test_pip_is_normalized(self) -> None:
        implementation = make_implementation(
            pip=('b==2', ' a==1 ', 'b==2')
        )
        self.assertEqual(implementation.pip, ('a==1', 'b==2'))

    def test_to_dict_keeps_legacy_wire_shape(self) -> None:
        implementation = make_implementation(pip=('requests==2.0',))
        payload = implementation.to_dict()
        self.assertEqual(payload['kind'], 'pytest')
        self.assertEqual(
            payload['requirements'],
            {'python_version': '3.14', 'pip': ['requests==2.0']},
        )
        self.assertEqual(
            payload['runtime_spec'], {'main_file': 'tests/test_demo.py'}
        )
        self.assertEqual(payload['inputs'], ['base_url'])

    def test_declaration_roundtrips_through_json(self) -> None:
        implementation = make_implementation(
            {'tests/test_demo.py': 'def test_ok():\n    assert True\n'},
            pip=('requests==2.32.0',),
        )
        payload = json.loads(json.dumps(implementation.to_dict()))
        restored = PytestImplementation.from_dict(payload)
        self.assertEqual(restored, implementation)
        self.assertEqual(
            validate_implementation(restored), implementation
        )

    def test_from_dict_accepts_flat_shape(self) -> None:
        implementation = make_implementation(pip=('requests==2.0',))
        payload = implementation.to_dict()
        flat = {
            'kind': 'pytest',
            'source': payload['source'],
            'inputs': ['base_url', 'api_token'],
            'python_version': '3.13',
            'pip': ['requests==2.0'],
            'main_file': 'tests/test_demo.py',
        }
        restored = parse_implementation(flat)
        self.assertEqual(restored.python_version, '3.13')
        self.assertEqual(restored.inputs, ('base_url', 'api_token'))
        self.assertEqual(restored.pip, ('requests==2.0',))

    def test_from_dict_accepts_spec_shape(self) -> None:
        implementation = make_implementation(pip=('requests==2.0',))
        source = implementation.to_dict()['source']
        restored = parse_implementation(
            {
                'kind': 'pytest',
                'source': source,
                'inputs': ['base_url'],
                'spec': {
                    'python_version': '3.12',
                    'pip': ['requests==2.0'],
                    'main_file': 'tests/test_demo.py',
                },
            }
        )
        self.assertEqual(restored.python_version, '3.12')
        self.assertEqual(restored.pip, ('requests==2.0',))

    def test_from_dict_accepts_legacy_requirements_shape(self) -> None:
        source = package_from_files(
            {'tests/test_demo.py': 'def test_ok():\n    assert True\n'}
        ).to_dict()
        restored = PytestImplementation.from_dict(
            {
                'kind': 'pytest',
                'source': source,
                'requirements': {
                    'python_version': '3.14',
                    'pip': ['requests==2.0'],
                },
                'runtime_spec': {'main_file': 'tests/test_demo.py'},
                'inputs': ['base_url'],
            }
        )
        self.assertEqual(restored.python_version, '3.14')
        self.assertEqual(restored.pip, ('requests==2.0',))
        self.assertEqual(restored.inputs, ('base_url',))

    def test_parse_implementation_rejects_unknown_kind(self) -> None:
        with self.assertRaises(InvalidImplementation):
            parse_implementation(
                {
                    'kind': 'http_spec',
                    'source': package_from_files({'a.py': 'x'}).to_dict(),
                    'inputs': ['base_url'],
                }
            )

    def test_validate_implementation_rejects_foreign_object(self) -> None:
        with self.assertRaises(InvalidImplementation):
            validate_implementation({'kind': 'pytest'})


class ImplementationRegistryTest(unittest.TestCase):
    def test_pytest_implementation_is_registered(self) -> None:
        self.assertIs(
            Implementation._registry[PYTEST_KIND], PytestImplementation
        )
        self.assertTrue(
            issubclass(PytestImplementation, Implementation)
        )

    def test_abstract_base_cannot_be_instantiated(self) -> None:
        with self.assertRaises(TypeError):
            Implementation()  # type: ignore[abstract]

    def test_duplicate_kind_is_rejected(self) -> None:
        with self.assertRaises(ValueError):

            class _Duplicate(Implementation):
                kind = PYTEST_KIND

                def to_dict(self) -> dict:
                    return {}

                @classmethod
                def from_dict(cls, data: object) -> _Duplicate:
                    return cls()

    def test_new_subclass_registers_and_parses_by_kind(self) -> None:
        class _Demo(Implementation):
            kind = 'demo'

            def __init__(self, label: str = 'x') -> None:
                self.label = label
                self.source = package_from_files({'a.py': 'x'})
                self.inputs = ('base_url',)

            def to_dict(self) -> dict:
                return {'kind': self.kind, 'label': self.label}

            @classmethod
            def from_dict(cls, data: object) -> _Demo:
                return cls(data.get('label', 'x'))  # type: ignore[union-attr]

        try:
            self.assertIs(Implementation._registry['demo'], _Demo)
            parsed = parse_implementation(
                {'kind': 'demo', 'label': 'hello'}
            )
            self.assertIsInstance(parsed, _Demo)
            self.assertEqual(parsed.label, 'hello')
        finally:
            Implementation._registry.pop('demo', None)

    def test_parse_requires_known_kind(self) -> None:
        with self.assertRaises(InvalidImplementation):
            parse_implementation(
                {
                    'source': package_from_files({'a.py': 'x'}).to_dict(),
                    'inputs': ['base_url'],
                }
            )


class LocalFileStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = LocalFileStore(Path(self._tmp.name) / 'files')

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_put_get_and_dedup(self) -> None:
        content_hash = self.store.put('print(1)\n')
        self.assertEqual(content_hash, hash_content('print(1)\n'))
        self.assertTrue(self.store.exists(content_hash))
        self.assertEqual(self.store.get(content_hash), 'print(1)\n')
        self.assertEqual(self.store.put('print(1)\n'), content_hash)

    def test_missing_content_raises(self) -> None:
        with self.assertRaises(ImplementationFileMissing):
            self.store.get('sha256:' + '0' * 64)

    def test_corrupted_content_raises(self) -> None:
        content_hash = self.store.put('print(1)\n')
        digest = content_hash.removeprefix('sha256:')
        path = self.store.root / 'sha256' / digest[:2] / digest
        path.write_text('tampered', encoding='utf-8')
        with self.assertRaises(ImplementationFileMissing):
            self.store.get(content_hash)

    def test_unicode_content_roundtrips(self) -> None:
        content = 'def test_中文():\n    assert "你好" == "你好"\n'
        content_hash = self.store.put(content)
        self.assertEqual(self.store.get(content_hash), content)


if __name__ == '__main__':
    unittest.main()
