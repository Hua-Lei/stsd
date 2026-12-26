# Bug&Feature 协作文档

此文档记录团队开发过程中bug报告/feature意见
影响较大的feature意见请按照如下组织方式：

1. 需求feature背景
2. 影响范围
3. 实现意见

---

# Bug

- [X] task创建时后端处理对应将{version}硬编码成v{version}.0 @Hua-Lei
- [X] OpenAPI按照字符硬截断 @Hua-Lei
  已对access文档管理部分进行重构（通过doc_id做CRUD）
  另外在agent的TOOL CALL中将openapi读取拆分成两步的读取工具：list概要 —— 展开具体的某项’
- [x] 修改项目/项目级配置后续可能膨胀，这里后续要重做下界面设计 @Hua-Lei
- [x] UI优化：现在有比较多的次级界面整块表单填写式UI，可以进行调整优化 @Hua-Lei
- [X] 鉴权相关还需要进一步细化：@HeYan
  现在还没有处理好鉴权预设置需要的注册账户，另外现在的实现中executor可能有运行时RUNID的注入，可能存在冲突。
  关于测试中涉及到的多个账户，运行后自动清除数据相关也存在应用时的语义冲突。

# Feature

- [X] 项目本身鉴权 @Hua-Lei
  由当前的检验x-actor-id改为Bearer JWT

- [X] 性能测试工具引入 @Hua-Lei


## 使用优化

- [X] 批量生成后审批疲劳，应提供变更集的分组预览和批量勾选审批 @Hua-Lei
- [X] 需求覆盖这里可以接入agent工具，agent根据文档等信息辅助管理 @HeYan
- [X] 结合上一条agent根据需求、文档差异分析版本变化造成影响，更高效的进行用例库管理 @HeYan

## 执行结果观测

- [X] executor重构，并引入http插桩检测，测试result信息重构 @Hua-Lei
  例如pytest运行时注入http请求检测脚本，最后result中单开一个httpTrace的结果集合

## 测试环境、鉴权与测试数据

- [X] 项目Project下配置细化 @HeYan
  实际开发可能在多个环境下跑，如在开发/生产环境 ，目前写死了一个base_url
  后端围绕access的领域建模调整
  1.项目级配置access:一个project应该对应多个项目环境
  2.任务模块：指定测试的项目环境
- [X] 项目Project下配置细化 @Hua-Lei
  鉴权相关:根据不同鉴权场景做了项目级的鉴权预配置。需要预先提供账号，设置相关鉴权请求体（如账户密码），执行时自动进行鉴权处理，并注入到运行时实现的header依赖后续还需要细化
- [X] ！！可复现相关 ：被测系统状态隔离 @Hua-Lei
  简单做了初版：system prompt增强了一下，另外在项目配置中加上一个测试用清理hook入口

## 测试点建模

- [X] 结构化模板描述测试点 @HeYan
  description 细化为：前置条件 / 测试输入与步骤 / 预期结果
- [X] 字段补充：@HeYan
  priority优先级
  catogory类别
  tags
  ...

## 需求可追溯矩阵！！

- [X] 用例需要关联需求@HeYan
