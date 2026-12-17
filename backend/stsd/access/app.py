'''Access 的用例入口（应用装配）。

模块门面里的服务函数形状是 ``(uow, command)``，工作单元由调用方提供，
供模块内测试和组合使用。若要在应用外层调用，需要把工作单元的创建、事件
发布者等基础设施装配进来；这是本文件的职责。

``build_access_app`` 把每个用例绑定成一个只接收 ``command`` 的可调用对象：
工作单元在每次调用时新建，事务边界仍由服务层的 ``with uow`` 决定。这样
外层（``stsd.bootstrap``、HTTP 层）看不到工作单元和会话，每个用例只有一种
调用形状，且带完整类型。
'''

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from sqlalchemy.orm import Session, sessionmaker

from stsd.access.command import (
    AddProjectEnvironment,
    AddProjectVersion,
    AddProjectVersionDocument,
    AddUserToProject,
    AuthenticateUser,
    CreateProject,
    CreateUser,
    DeleteProject,
    GetProject,
    GetProjectConfigRaw,
    GetProjectMembers,
    GetUser,
    GetProjectVersion,
    GetProjectVersionDocument,
    GetUserProjects,
    ListProjectEnvironments,
    ListProjectVersionDocuments,
    ListProjectVersions,
    RemoveProjectEnvironment,
    RemoveProjectVersionDocument,
    RemoveUserFromProject,
    ReplaceProjectVersionDocs,
    UpdateProject,
    UpdateProjectEnvironment,
    UpdateProjectVersionDocument,
    UpdateProjectVersionScope,
)
from stsd.access.service_layer.service import (
    add_project_environment,
    add_project_version,
    add_project_version_document,
    add_user_to_project,
    authenticate_user,
    create_project,
    create_user,
    delete_project,
    get_project,
    get_project_config_raw,
    get_project_members,
    get_user,
    get_project_version,
    get_project_version_document,
    get_user_projects,
    list_project_environments,
    list_project_version_documents,
    list_project_versions,
    remove_project_environment,
    remove_project_version_document,
    remove_user_from_project,
    replace_project_version_docs,
    update_project,
    update_project_environment,
    update_project_version_document,
    update_project_version_scope,
)
from stsd.access.service_layer.unit_of_work import (
    AbstractUnitOfWork,
    SqlAlchemyUnitOfWork,
)
from stsd.access.service_layer.views import (
    DeleteProjectResult,
    DocumentSummaryView,
    DocumentView,
    ProjectConfigView,
    ProjectEnvironmentView,
    ProjectEnvironmentsView,
    ProjectMemberView,
    ProjectVersionView,
    ProjectView,
    RemoveProjectMemberResult,
    UserView,
)
from stsd.shared.events import EventPublisher, NullPublisher

CommandT = TypeVar('CommandT')
ResultT = TypeVar('ResultT')


@dataclass(frozen=True)
class AccessApp:
    '''Access 的用例入口：每个字段只接收一个命令/请求对象。'''

    create_user: Callable[[CreateUser], UserView]
    authenticate_user: Callable[[AuthenticateUser], UserView]
    create_project: Callable[[CreateProject], ProjectView]
    update_project: Callable[[UpdateProject], ProjectView]
    delete_project: Callable[[DeleteProject], DeleteProjectResult]
    add_project_version: Callable[[AddProjectVersion], ProjectVersionView]
    add_project_version_document: Callable[
        [AddProjectVersionDocument], ProjectVersionView
    ]
    update_project_version_document: Callable[
        [UpdateProjectVersionDocument], ProjectVersionView
    ]
    replace_project_version_docs: Callable[
        [ReplaceProjectVersionDocs], ProjectVersionView
    ]
    remove_project_version_document: Callable[
        [RemoveProjectVersionDocument], ProjectVersionView
    ]
    update_project_version_scope: Callable[
        [UpdateProjectVersionScope], ProjectVersionView
    ]
    list_project_version_documents: Callable[
        [ListProjectVersionDocuments], list[DocumentSummaryView]
    ]
    get_project_version_document: Callable[
        [GetProjectVersionDocument], DocumentView
    ]
    add_user_to_project: Callable[[AddUserToProject], ProjectMemberView]
    remove_user_from_project: Callable[
        [RemoveUserFromProject], RemoveProjectMemberResult
    ]
    get_user_projects: Callable[[GetUserProjects], list[ProjectView]]
    get_user: Callable[[GetUser], UserView]
    get_project: Callable[[GetProject], ProjectView]
    get_project_config_raw: Callable[[GetProjectConfigRaw], ProjectConfigView]
    add_project_environment: Callable[
        [AddProjectEnvironment], ProjectEnvironmentView
    ]
    update_project_environment: Callable[
        [UpdateProjectEnvironment], ProjectEnvironmentView
    ]
    remove_project_environment: Callable[
        [RemoveProjectEnvironment], ProjectEnvironmentsView
    ]
    list_project_environments: Callable[
        [ListProjectEnvironments], ProjectEnvironmentsView
    ]
    get_project_members: Callable[[GetProjectMembers], list[ProjectMemberView]]
    list_project_versions: Callable[[ListProjectVersions], list[str]]
    get_project_version: Callable[[GetProjectVersion], ProjectVersionView]


def build_access_app(
    session_factory: sessionmaker[Session],
    publisher: EventPublisher | None = None,
) -> AccessApp:
    '''把 Access 的用例绑定成 ``command -> 读模型`` 的可调用对象。

    ``publisher`` 会交给每个工作单元，事件在 ``commit()`` 成功后才发布；
    不传时使用 ``NullPublisher``。
    '''
    publisher = publisher or NullPublisher()

    def bind(
        use_case: Callable[[AbstractUnitOfWork, CommandT], ResultT],
    ) -> Callable[[CommandT], ResultT]:
        def bound(command: CommandT) -> ResultT:
            uow = SqlAlchemyUnitOfWork(session_factory, publisher)
            return use_case(uow, command)

        return bound

    return AccessApp(
        create_user=bind(create_user),
        authenticate_user=bind(authenticate_user),
        create_project=bind(create_project),
        update_project=bind(update_project),
        delete_project=bind(delete_project),
        add_project_version=bind(add_project_version),
        add_project_version_document=bind(add_project_version_document),
        update_project_version_document=bind(
            update_project_version_document
        ),
        replace_project_version_docs=bind(
            replace_project_version_docs
        ),
        remove_project_version_document=bind(
            remove_project_version_document
        ),
        update_project_version_scope=bind(
            update_project_version_scope
        ),
        add_user_to_project=bind(add_user_to_project),
        remove_user_from_project=bind(remove_user_from_project),
        get_user_projects=bind(get_user_projects),
        get_user=bind(get_user),
        get_project=bind(get_project),
        get_project_config_raw=bind(get_project_config_raw),
        add_project_environment=bind(add_project_environment),
        update_project_environment=bind(update_project_environment),
        remove_project_environment=bind(remove_project_environment),
        list_project_environments=bind(list_project_environments),
        get_project_members=bind(get_project_members),
        list_project_versions=bind(list_project_versions),
        list_project_version_documents=bind(
            list_project_version_documents
        ),
        get_project_version=bind(get_project_version),
        get_project_version_document=bind(
            get_project_version_document
        ),
    )
