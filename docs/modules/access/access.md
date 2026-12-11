# Access 模块规格

负责用户、项目、项目版本及其文档、项目成员。没有复杂的业务流转，其他模块只通过它的读接口使用它。

## 写操作

*   `CreateUser(actor_id, user_info)`，`user_info` 包含非空的 `name`、非空的 `password` 和可选的 `email`；密码只保存哈希，不进入读模型
*   `CreateProject(actor_id, project_name, web_config)`，`web_config` 必须是可 JSON 序列化的对象；`actor_id` 是已有用户时自动成为项目成员
*   `UpdateProject(actor_id, project_id, project_name=None, web_config=None)`，至少提供一个要修改的字段
*   `DeleteProject(actor_id, project_id)`，删除项目及其全部版本和成员关系；其他模块按 `project_id` 保存的数据由装配层一并清理
*   `AddProjectVersion(actor_id, project_id, proj_ver, docs)`，`docs` 是文档列表，每份文档包含类型 `kind`（`requirements` 表示需求文档，`openapi` 表示接口文档）和非空原文 `text`；可以为空列表
*   `ReplaceProjectVersionDocs(actor_id, project_id, proj_ver, docs)`，用给定列表整体替换版本下的文档，用于按用户勾选删除或一次提交多份文档；`docs` 可以为空列表
*   `SetProjectVersionDocument(actor_id, project_id, proj_ver, kind, text)`，替换版本中该类型的文档；该类型不存在时新增，同一类型只保留一份，`text` 必须非空
*   `RemoveProjectVersionDocument(actor_id, project_id, proj_ver, kind)`，删除版本中该类型的全部文档；该类型不存在时按幂等处理
*   `AddUserToProject(actor_id, project_id, target_user_id)`：用户必须已经存在；重复添加按幂等处理，返回已有的成员关系
*   `RemoveUserFromProject(actor_id, project_id, target_user_id)`：只删除成员关系，不删除用户；关系不存在时按幂等处理，返回 `removed=False`

## 读接口

读接口返回不可变的读模型，字段是模块契约的一部分：新增字段兼容，改名、删除或改变语义是破坏性变更。

*   `get_user_projects(user_id)` 返回 `ProjectView` 列表，字段为 `project_id`、`name`、`web_config`、`created_at`
*   `get_project(project_id)` 返回单个 `ProjectView`，字段同上；项目不存在时报不存在
*   `get_project_members(project_id)` 返回 `ProjectMemberView` 列表，字段为 `project_id`、`user_id`、`name`、`email`、`added_by`、`added_at`
*   `list_project_versions(project_id)` 返回按创建时间排序的 `proj_ver` 字符串列表
*   `get_project_version(project_id, proj_ver)` 返回 `ProjectVersionView`，字段为 `project_id`、`proj_ver`、`docs`、`created_at`，每份文档带 `kind` 和 `text`；版本不存在时报不存在
*   `AuthenticateUser(email, password)` 按邮箱和密码校验用户，返回 `UserView`；邮箱不存在或密码不匹配统一报 `InvalidCredentials`

## 事件

暂无发出，也暂无订阅。

## 错误

所有错误继承 `AccessError` 并带稳定 `code`，入口层捕获基类后按 `code` 映射响应：

*   `InvalidArgument`（`INVALID_ARGUMENT`）入参形状或取值不合法
*   `UserNotFound`（`USER_NOT_FOUND`）用户不存在
*   `ProjectNotFound`（`PROJECT_NOT_FOUND`）项目不存在
*   `ProjectVersionNotFound`（`PROJECT_VERSION_NOT_FOUND`）项目版本不存在
*   `DuplicateProjectVersion`（`DUPLICATE_PROJECT_VERSION`）同一项目内版本重复
*   `DuplicateUserEmail`（`DUPLICATE_USER_EMAIL`）注册邮箱已存在
*   `InvalidCredentials`（`INVALID_CREDENTIALS`）邮箱不存在或密码不匹配

## 规则

1.  项目版本号添加后不可修改，版本本身不可删除；版本内的文档可以替换或删除，用于修正误传的文档。替换文档不影响版本号和历史版本。
2.  `proj_ver` 是调用方提供的非空字符串标识，Access 只保存、不规范化格式；其他模块按原值保存与查询。
3.  同一项目内 `proj_ver` 唯一，重复添加报错；并发添加由唯一约束兜底。
4.  用例库确认项目版本是否存在时，通过 `ProjectVersionLookup` 端口调用 `get_project_version`；
5.  创建项目时，如果 `actor_id` 是已有用户，会自动把该用户加入项目成员。
6.  `actor_id` 只用于记录操作者，不做成员或权限校验。
7.  `RemoveUserFromProject` 不移除用户本身，也不影响该用户在其他项目中的成员关系。
8.  密码只保存 PBKDF2 哈希；读模型和成员视图都不返回密码或哈希。
9.  注册时同一邮箱不能重复；登录失败不区分“邮箱不存在”和“密码错误”。
