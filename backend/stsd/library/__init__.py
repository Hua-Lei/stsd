'''用例库模块。

管理项目内的 Section 树和测试点的修订历史；决定一条修订何时成为可被任务
引用的不可变资产。只通过 ``ProjectVersionLookup`` 端口向 Access 确认
``proj_ver`` 存在，不引用 Access 的对象。实现文件内容通过
``ImplementationFileStore`` 端口读写，不进入 SQL。

模块门面的服务接口形状为 ``(uow[, dep], command)``，命令与读请求对象见
``stsd.library.command``。应用外层使用 ``build_library_app`` 装配好的
``LibraryApp``：每个用例只接收一个 command，工作单元和端口在内部注入。
'''

from stsd.library.app import LibraryApp, build_library_app
from stsd.library.command import (
    AddTestPoint,
    AuditAndFreeze,
    CreateSection,
    DeleteNode,
    GetFullLibraryTree,
    GetImplementationFiles,
    GetNodeProject,
    GetSectionTree,
    GetTestPointDetail,
    GetTestPointLatestRevision,
    ListTestPointRevisions,
    ReviseTestPoint,
    SetImplementation,
    UpdateDraftRevision,
)
from stsd.library.domain.errors import (
    ImplementationFileMissing,
    ImplementationInvalid,
    ImplementationRequired,
    ImplementationStorageError,
    InvalidArgument,
    LibraryError,
    NodeDeleted,
    NodeNotFound,
    NotASection,
    NotATestPoint,
    ProjectVersionNotFound,
    RevisionConflict,
    RevisionFrozen,
    RevisionNotFound,
)

# 只导出命令的输入类型与读模型用到的字面量类型。Section、TestPoint、
# TestPointVersion 是被 ORM 映射的聚合，留在模块内部，外部改不到它们。
from stsd.library.domain.model import (
    REVISION_SOURCES,
    TEST_CASE_CATEGORIES,
    TEST_CASE_PRIORITIES,
    RequirementRef,
    RevisionBaseline,
    RevisionDetail,
    RevisionEditEntry,
    RevisionProvenance,
    RevisionSource,
    RevisionStatus,
    TestCaseCategory,
    TestCasePriority,
    TestCaseSpec,
)
from stsd.library.ports import ImplementationFileStore, ProjectVersionLookup
from stsd.library.service_layer.service import (
    add_testpoint,
    audit_and_freeze,
    create_section,
    delete_node,
    get_full_library_tree,
    get_implementation_files,
    get_node_project,
    get_section_tree,
    get_testpoint_detail,
    get_testpoint_latest_revision,
    list_testpoint_revisions,
    revise_testpoint,
    set_implementation,
    update_draft_revision,
)
from stsd.library.service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)
from stsd.library.service_layer.views import (
    FullSectionTreeNode,
    FullTreeNode,
    SectionTreeNode,
    TestPointDetail,
    TestPointTreeNode,
    TreeNode,
)

__all__ = [
    'AbstractUnitOfWork',
    'AddTestPoint',
    'AuditAndFreeze',
    'CreateSection',
    'DeleteNode',
    'FullSectionTreeNode',
    'FullTreeNode',
    'GetFullLibraryTree',
    'GetImplementationFiles',
    'GetNodeProject',
    'GetSectionTree',
    'GetTestPointDetail',
    'GetTestPointLatestRevision',
    'ImplementationFileMissing',
    'ImplementationFileStore',
    'ImplementationInvalid',
    'ImplementationRequired',
    'ImplementationStorageError',
    'InvalidArgument',
    'LibraryApp',
    'LibraryError',
    'ListTestPointRevisions',
    'NodeDeleted',
    'NodeNotFound',
    'NotASection',
    'NotATestPoint',
    'ProjectVersionLookup',
    'ProjectVersionNotFound',
    'REVISION_SOURCES',
    'RequirementRef',
    'ReviseTestPoint',
    'RevisionBaseline',
    'RevisionConflict',
    'RevisionDetail',
    'RevisionEditEntry',
    'RevisionFrozen',
    'RevisionNotFound',
    'RevisionProvenance',
    'RevisionSource',
    'RevisionStatus',
    'SectionTreeNode',
    'SetImplementation',
    'SqlAlchemyUnitOfWork',
    'TEST_CASE_CATEGORIES',
    'TEST_CASE_PRIORITIES',
    'TestCaseCategory',
    'TestCasePriority',
    'TestCaseSpec',
    'TestPointDetail',
    'TestPointTreeNode',
    'TreeNode',
    'UpdateDraftRevision',
    'add_testpoint',
    'audit_and_freeze',
    'build_library_app',
    'create_section',
    'delete_node',
    'get_full_library_tree',
    'get_implementation_files',
    'get_node_project',
    'get_section_tree',
    'get_testpoint_detail',
    'get_testpoint_latest_revision',
    'list_testpoint_revisions',
    'revise_testpoint',
    'set_implementation',
    'update_draft_revision',
]
