'''Access 模块的错误。

每个异常带一个稳定的 ``code``，入口层（HTTP/CLI）只需要捕获
``AccessError`` 并读取 ``code`` 与 ``message``，不需要认识每个子类。
'''

from __future__ import annotations


class AccessError(Exception):
    '''Access 模块所有业务错误的基类。'''

    code: str = 'ACCESS_ERROR'

    def __init__(self, message: str = '') -> None:
        self.message = message or self.code
        super().__init__(self.message)


class InvalidArgument(AccessError):
    '''入参不满足形状或取值要求。'''

    code = 'INVALID_ARGUMENT'


class UserNotFound(AccessError):
    code = 'USER_NOT_FOUND'

    def __init__(self, user_id: str) -> None:
        self.user_id = user_id
        super().__init__(f'user {user_id!r} not found')


class DuplicateUserEmail(AccessError):
    '''注册时邮箱已经被其他用户使用。'''

    code = 'DUPLICATE_USER_EMAIL'

    def __init__(self, email: str) -> None:
        self.email = email
        super().__init__(f'email {email!r} is already registered')


class InvalidCredentials(AccessError):
    '''登录时邮箱不存在或密码不匹配；对外不区分二者。'''

    code = 'INVALID_CREDENTIALS'

    def __init__(self) -> None:
        super().__init__('invalid email or password')


class ProjectNotFound(AccessError):
    code = 'PROJECT_NOT_FOUND'

    def __init__(self, project_id: str) -> None:
        self.project_id = project_id
        super().__init__(f'project {project_id!r} not found')


class ProjectVersionNotFound(AccessError):
    code = 'PROJECT_VERSION_NOT_FOUND'

    def __init__(self, project_id: str, proj_ver: str) -> None:
        self.project_id = project_id
        self.proj_ver = proj_ver
        super().__init__(
            f'project {project_id!r} has no version {proj_ver!r}'
        )


class DocumentNotFound(AccessError):
    '''项目版本下不存在指定 doc_id 的文档。'''

    code = 'DOCUMENT_NOT_FOUND'

    def __init__(
        self, project_id: str, proj_ver: str, doc_id: str
    ) -> None:
        self.project_id = project_id
        self.proj_ver = proj_ver
        self.doc_id = doc_id
        super().__init__(
            f'document {doc_id!r} not found in version {proj_ver!r} '
            f'of project {project_id!r}'
        )


class EnvironmentNotFound(AccessError):
    '''项目下不存在指定 id 的环境配置。'''

    code = 'ENVIRONMENT_NOT_FOUND'

    def __init__(self, project_id: str, env_id: str) -> None:
        self.project_id = project_id
        self.env_id = env_id
        super().__init__(
            f'environment {env_id!r} not found in project {project_id!r}'
        )


class DuplicateEnvironment(AccessError):
    '''同一项目下环境 id 唯一。'''

    code = 'DUPLICATE_ENVIRONMENT'

    def __init__(self, project_id: str, env_id: str) -> None:
        self.project_id = project_id
        self.env_id = env_id
        super().__init__(
            f'project {project_id!r} already has environment {env_id!r}'
        )


class DuplicateProjectVersion(AccessError):
    '''同一项目内 ``proj_ver`` 唯一，重复添加时报错。'''

    code = 'DUPLICATE_PROJECT_VERSION'

    def __init__(self, project_id: str, proj_ver: str) -> None:
        self.project_id = project_id
        self.proj_ver = proj_ver
        super().__init__(
            f'project {project_id!r} already has version {proj_ver!r}'
        )
