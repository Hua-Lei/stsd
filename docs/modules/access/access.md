# Access 模块规格

负责用户、项目、项目版本及其文档、项目成员。没有复杂的业务流转，其他模块只通过它的读接口使用它。

## 写操作

*   `CreateUser(actor_id, user_info)`，`user_info` 包含非空的 `name`、非空的 `password` 和可选的 `email`；密码只保存哈希，不进入读模型
*   `CreateProject(actor_id, project_name, web_config)`，`web_config` 必须是可 JSON 序列化的对象；`actor_id` 是已有用户时自动成为项目成员
*   `UpdateProject(actor_id, project_id, project_name=None, web_config=None)`，至少提供一个要修改的字段
*   `DeleteProject(actor_id, project_id)`，删除项目及其全部版本和成员关系；其他模块按 `project_id` 保存的数据由装配层一并清理
*   `AddProjectVersion(actor_id, project_id, proj_ver, docs)`，`docs` 是文档列表，每份文档带 `doc_id`（可选，缺省由 Access 生成）、`name`（可选，缺省为 `kind`）、`kind`（`requirements` / `openapi`）和非空原文 `text`；同一版本可有多份同类型文档，`doc_id` 在版本内唯一；可以为空列表
*   `ReplaceProjectVersionDocs(actor_id, project_id, proj_ver, docs)`，用给定列表整体替换版本下的文档；带 `doc_id` 的条目保留原标识，缺省则生成新标识；`docs` 可以为空列表
*   `AddProjectVersionDocument(actor_id, project_id, proj_ver, kind, text, name='')`，向版本追加一份文档，返回 `ProjectVersionView`
*   `UpdateProjectVersionDocument(actor_id, project_id, proj_ver, doc_id, text, name=None)`，按 `doc_id` 更新单份文档内容与名称；不存在报 `DocumentNotFound`
*   `RemoveProjectVersionDocument(actor_id, project_id, proj_ver, doc_id)`，按 `doc_id` 删除单份文档；不存在时按幂等处理
*   `AddUserToProject(actor_id, project_id, target_user_id)`：用户必须已经存在；重复添加按幂等处理，返回已有的成员关系
*   `RemoveUserFromProject(actor_id, project_id, target_user_id)`：只删除成员关系，不删除用户；关系不存在时按幂等处理，返回 `removed=False`

文档写入约束（`AddProjectVersion`、`ReplaceProjectVersionDocs`、`AddProjectVersionDocument`、`UpdateProjectVersionDocument` 共用，只在写命令入口校验）：`requirements` 单份不超过 20,000 字符；`openapi` 必须是带 `paths` 对象的 JSON 或 YAML，并声明 `openapi`（3.x）或 `swagger`（2.0）字段。不满足时报 `INVALID_ARGUMENT`。历史存量数据反序列化不跑写校验，超长/不规范的旧文档仍可读出、删除或替换。

## 读接口

读接口返回不可变的读模型，字段是模块契约的一部分：新增字段兼容，改名、删除或改变语义是破坏性变更。

*   `get_user_projects(user_id)` 返回 `ProjectView` 列表，字段为 `project_id`、`name`、`web_config`、`created_at`
*   `get_project(project_id)` 返回单个 `ProjectView`，字段同上；项目不存在时报不存在
*   `get_project_members(project_id)` 返回 `ProjectMemberView` 列表，字段为 `project_id`、`user_id`、`name`、`email`、`added_by`、`added_at`
*   `list_project_versions(project_id)` 返回按创建时间排序的 `proj_ver` 字符串列表
*   `get_project_version(project_id, proj_ver)` 返回 `ProjectVersionView`，字段为 `project_id`、`proj_ver`、`docs`、`created_at`，每份文档带 `doc_id`、`name`、`kind` 和 `text`；版本不存在时报不存在
*   `list_project_version_documents(project_id, proj_ver)` 返回 `DocumentSummaryView` 列表（`doc_id`、`name`、`kind`、`char_count`，不含正文）；项目或版本不存在时报不存在
*   `get_project_version_document(project_id, proj_ver, doc_id)` 返回 `DocumentView`；`doc_id` 不存在时报 `DocumentNotFound`
*   `AuthenticateUser(email, password)` 按邮箱和密码校验用户，返回 `UserView`；邮箱不存在或密码不匹配统一报 `InvalidCredentials`

## 事件

暂无发出，也暂无订阅。

## 错误

所有错误继承 `AccessError` 并带稳定 `code`，入口层捕获基类后按 `code` 映射响应：

*   `InvalidArgument`（`INVALID_ARGUMENT`）入参形状或取值不合法
*   `UserNotFound`（`USER_NOT_FOUND`）用户不存在
*   `ProjectNotFound`（`PROJECT_NOT_FOUND`）项目不存在
*   `ProjectVersionNotFound`（`PROJECT_VERSION_NOT_FOUND`）项目版本不存在
*   `DocumentNotFound`（`DOCUMENT_NOT_FOUND`）版本下没有指定的 `doc_id`
*   `DuplicateProjectVersion`（`DUPLICATE_PROJECT_VERSION`）同一项目内版本重复
*   `DuplicateUserEmail`（`DUPLICATE_USER_EMAIL`）注册邮箱已存在
*   `InvalidCredentials`（`INVALID_CREDENTIALS`）邮箱不存在或密码不匹配

## 规则

1.  项目版本号添加后不可修改，版本本身不可删除；版本内的文档可以逐份新增、修改或删除，用于修正误传的文档。替换文档不影响版本号和历史版本。
2.  `proj_ver` 是调用方提供的非空字符串标识，Access 只保存、不规范化格式；其他模块按原值保存与查询。
3.  同一项目内 `proj_ver` 唯一，重复添加报错；并发添加由唯一约束兜底。
4.  用例库确认项目版本是否存在时，通过 `ProjectVersionLookup` 端口调用 `get_project_version`；
5.  创建项目时，如果 `actor_id` 是已有用户，会自动把该用户加入项目成员。
6.  Access 本身不校验请求权限；操作者身份与项目成员校验由入口层完成。
7.  `RemoveUserFromProject` 不移除用户本身，也不影响该用户在其他项目中的成员关系。
8.  密码只保存 PBKDF2 哈希；读模型和成员视图都不返回密码或哈希。
9.  注册时同一邮箱不能重复；登录失败不区分“邮箱不存在”和“密码错误”。
