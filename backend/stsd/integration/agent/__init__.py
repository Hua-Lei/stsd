'''Agent 跨模块端口的实现。

把 Access、用例库、结果子模块与执行器的公开接口适配成 ``stsd.agent.ports``
定义的端口。对方模块的业务错误在这一层折叠成端口形状：只读接口折叠为
"读不到"（``None`` 或空元组），写接口与试跑接口折叠为
``stsd.agent.errors.ToolFailure``，Agent 不 import 它们的错误类型。
'''

from stsd.integration.agent.access_reader import AccessProjectContextReader
from stsd.integration.agent.environments_reader import AccessEnvironmentReader
from stsd.integration.agent.environments_writer import AccessEnvironmentWriter
from stsd.integration.agent.library_reader import LibraryAgentReader
from stsd.integration.agent.library_writer import LibraryWriterAdapter
from stsd.integration.agent.run_reader import ResultsAgentRunReader
from stsd.integration.agent.scope_writer import AccessScopeWriter
from stsd.integration.agent.task_writer import TaskWriterAdapter
from stsd.integration.agent.trial_runner import TrialRunnerAdapter

__all__ = [
    'AccessEnvironmentReader',
    'AccessEnvironmentWriter',
    'AccessProjectContextReader',
    'AccessScopeWriter',
    'LibraryAgentReader',
    'LibraryWriterAdapter',
    'ResultsAgentRunReader',
    'TaskWriterAdapter',
    'TrialRunnerAdapter',
]
