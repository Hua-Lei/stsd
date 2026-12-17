'''架构边界测试：纯逻辑模块不得依赖数据库、模型 SDK 或业务模块。'''

from __future__ import annotations

import ast
import unittest
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parent.parent / 'backend/stsd/agent'

# 纯逻辑：状态机、工具注册表包（只持有端口可调用）、上下文装配。
PURE_MODULES = (
    'state.py',
    'context.py',
    *(
        f'tools/{path.name}'
        for path in sorted((AGENT_DIR / 'tools').glob('*.py'))
    ),
)

ALLOWED_STSD = {
    'stsd.agent.errors',
    'stsd.agent.formatting',
    'stsd.agent.state',
    'stsd.agent.tools',  # 放行 tools 包及其子模块相互导入
    'stsd.agent.context',
    'stsd.agent.ports',
    'stsd.agent.records',
    'stsd.agent.deps',
    'stsd.shared.implementation',
    'stsd.shared.openapi',
}

FORBIDDEN_ROOTS = {
    'sqlalchemy',
    'openai',
    'fastapi',
    'starlette',
    'uvicorn',
    'httpx',
    'docker',
    'pydantic',
    'pydantic_settings',
}

FORBIDDEN_STSD_PREFIXES = (
    'stsd.agent.store',
    'stsd.agent.engine',
    'stsd.agent.service',
    'stsd.agent.app',
    'stsd.agent.adapters',
    'stsd.agent.views',
    'stsd.agent.events',
    'stsd.api',
    'stsd.access',
    'stsd.library',
    'stsd.task',
    'stsd.executor',
    'stsd.integration',
    'stsd.config',
    'stsd.bootstrap',
)

FORBIDDEN_STDLIB = {
    'os',
    'sys',
    'io',
    'socket',
    'subprocess',
    'pathlib',
    'logging',
    'uuid',
    'time',
    'asyncio',
    'sqlite3',
}


class PureModuleTest(unittest.TestCase):
    def test_pure_modules_import_only_pure_boundaries(self) -> None:
        violations: list[str] = []
        for name in PURE_MODULES:
            path = AGENT_DIR / name
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                for module in _imported_modules(node):
                    reason = _violation(module)
                    if reason is not None:
                        violations.append(
                            f'{name}:{node.lineno} imports {module!r} '
                            f'({reason})'
                        )
        self.assertEqual(violations, [])

    def test_pure_modules_do_not_call_impure_builtins(self) -> None:
        violations: list[str] = []
        impure = {'open', 'exec', 'eval', 'compile', '__import__'}
        for name in PURE_MODULES:
            path = AGENT_DIR / name
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in impure
                ):
                    violations.append(
                        f'{name}:{node.lineno} calls {node.func.id}()'
                    )
        self.assertEqual(violations, [])


def _imported_modules(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        if node.level != 0 or node.module is None:
            return []
        return [node.module]
    return []


def _violation(module: str) -> str | None:
    root = module.split('.')[0]
    if root in FORBIDDEN_ROOTS:
        return 'third-party/infrastructure'
    if root in FORBIDDEN_STDLIB:
        return 'impure stdlib'
    if root == 'stsd':
        if any(module == allowed or module.startswith(allowed + '.')
               for allowed in ALLOWED_STSD):
            return None
        if any(
            module == forbidden or module.startswith(forbidden + '.')
            for forbidden in FORBIDDEN_STSD_PREFIXES
        ):
            return 'storage/engine/business module'
        return 'unexpected stsd dependency'
    return None


if __name__ == '__main__':
    unittest.main()
