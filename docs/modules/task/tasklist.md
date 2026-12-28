# Task 规划模块规格（stsd.task.planning）

管理项目内的测试任务计划：把已冻结的测试点修订组织成一份可锁定并请求执行的有序清单。`stsd.task` 上下文由 `planning`（本文）、`results`（见 [results.md](results.md)）与 `analysis`（见 [../analysis/analysis.md](../analysis/analysis.md)）三个独立子应用组成，各自维护聚合、仓储与工作单元，不共享事务。

## 概念

任务（`Task`）是一个聚合：维护 `project_id`、`project_version`、`title`、状态（`DRAFT` / `LOCKED`）、修订号 `rev`、草稿阶段可选目标环境 `env_id`、锁定时固化的环境配置快照 `config_snapshot`、回归来源追溯（`source_task_id`、`source_run_id`）以及有序条目 `items`。

条目（`TaskItem`）只保存 `(seq, testpoint_id, revision_ver, name)`。`name` 是加入任务时该冻结修订的标题快照，只用于展示，修订后续改名不回写。规划子模块不读取实现正文、不计算内容指纹、不查询执行结果。

状态只有草稿（`DRAFT`）和已锁定（`LOCKED`）两种，单向不可撤销。

## 对外部模块的依赖

规划子模块定义三个只读端口，不引用用例库、Access 或结果系统的实现：

* `ProjectVersionLookup.project_version_exists(project_id, proj_ver)`：创建任务前向 Access 确认项目版本存在。
* `ProjectConfigLookup.get_web_config(project_id)`：锁定时读取项目明文环境配置，解析目标环境并深拷贝固化到 `config_snapshot`；对外 HTTP 读取时由入口层脱敏。
* `TestPointCatalog`：`latest_frozen_details`、`frozen_refs`、`frozen_details`，只返回属于当前项目且仍处于冻结状态的测试点修订。

## 写操作

以下写操作通过命令对象调用，返回不可变回执：

* `CreateTask(project_id, project_version, title?, env_id?, source_task_id?, source_run_id?)`：创建 `DRAFT` 任务。`project_version` 必填并向 Access 校验存在性；若传入 `source_task_id`，校验来源任务存在。
* `RenameTask(project_id, task_id, title?)`：修改标题。锁定后仍可修改，且 `rev` 加一。
* `SetTaskEnvironment(project_id, task_id, env_id?)`：仅 `DRAFT`。选择或更换目标环境配置，`rev` 加一。
* `AddItems(project_id, task_id, testpoint_ids, pin_versions?)`：仅 `DRAFT`。`pin_versions` 可按 `{testpoint_id: revision_ver}` 指定已冻结修订；未指定的解析到当前最新已冻结修订。条目级失败不抛异常，放入 `rejected`（原因码：`DUPLICATE`、`REVISION_NOT_FOUND`、`NOT_FOUND`）；实际加入非空时整批 `rev` 加一。
* `RemoveItems(project_id, task_id, testpoint_ids)`：仅 `DRAFT`。按 `testpoint_id` 删除，不重排 `seq`，返回 `removed` 与 `not_found`；实际删除非空时 `rev` 加一。
* `LockTask(project_id, task_id)`：仅 `DRAFT`。校验非空 → 全部引用的 `(testpoint_id, revision_ver)` 仍处于冻结状态 → 通过 `ProjectConfigLookup` 解析目标环境（优先 `env_id`，缺省取默认环境）并深拷贝固化到 `config_snapshot` → 状态置为 `LOCKED`，`rev` 不变。
* `StartTask(project_id, task_id, actor_id)`：仅 `LOCKED`。发布 `TaskStarted(actor_id, task_id)` 事件并返回 `status="STARTED"`，不登记运行记录、不等待执行结果。

## 读接口

读接口返回不可变的读模型，字段是模块契约的一部分：

* `GetTask(project_id, task_id)`：返回 `TaskView`（含清单元数据、`env_id`、`source_task_id`、`source_run_id`、按 `seq` 排列的 `items` 与 `config_snapshot`；HTTP 入口层返回前会对 `config_snapshot` 脱敏）。
* `ListTasks(project_id)`：按创建时间列出当前项目的 `TaskSummary` 列表。
* `get_task_detail(task_id)`：跨模块只读端口，按全局唯一 `task_id` 返回 `TaskView | None`（供执行器与结果子模块使用）。

## 事件

* 发出 `TaskStarted(actor_id, task_id)`，载荷与语义见 [../../contracts/events.md](../../contracts/events.md)。
* 不订阅任何事件。

## 错误

所有错误继承 `PlanningError` 并带稳定 `code`：

* `InvalidArgument`（`INVALID_ARGUMENT`）参数形状或取值不合法
* `TaskNotFound`（`TASK_NOT_FOUND`）任务不存在，或不属于当前项目
* `TaskLocked`（`TASK_LOCKED`）对已锁定任务做编辑或更换环境操作
* `TaskNotLocked`（`TASK_NOT_LOCKED`）对未锁定任务请求执行
* `EmptyTask`（`EMPTY_TASK`）空任务不允许锁定
* `DuplicateItem`（`DUPLICATE`）同一任务内测试点重复
* `ProjectVersionNotFound`（`PROJECT_VERSION_NOT_FOUND`）Access 中没有该项目的该版本
* `EnvironmentNotFound`（`ENVIRONMENT_NOT_FOUND`）指定或默认回落的环境配置不存在或非法
* `RevisionNotFound`（`REVISION_NOT_FOUND`）锁定时引用修订不存在或不再处于冻结状态

条目级拒绝原因码（位于 `AddItemsResult.rejected`，不抛出异常）：`DUPLICATE`、`REVISION_NOT_FOUND`、`NOT_FOUND`。

## 规则

1. 状态只能 `DRAFT → LOCKED` 单向变化，不可撤销。
2. 同一任务内 `testpoint_id` 唯一。
3. 条目在加入时固定 `(testpoint_id, revision_ver, name)`；`seq` 递增分配，删除条目时不重排 `seq`。
4. `rename`、`set_environment`、有实际新增的 `add_items` 与有实际删除的 `remove_items` 会让 `rev` 加一；`lock` 不改变 `rev`。
5. 锁定要求任务非空、所有引用修订仍处于已冻结状态且目标环境可解析；锁定后条目与 `config_snapshot` 不可变，标题仍可修改。
6. 创建任务前必须确认项目版本存在；版本一旦写入任务不可修改。
7. 执行器只读取锁定后固化的 `config_snapshot`，项目后续修改环境配置不影响已锁定任务。
8. 任务按 `project_id` 隔离，仓储不跨项目读取或写入。
