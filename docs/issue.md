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
- [ ] 修改项目/项目级配置后续可能膨胀，这里后续要重做下界面设计
- [ ] 修复API Key实际写到环境变量的bug，这里明显是要作为业务数据存进数据库的
- [ ] UI优化
# Feature

- [x] 项目本身鉴权 @Hua-Lei  
由当前的检验x-actor-id改为Bearer JWT

## 使用优化

- [X] 批量生成后审批疲劳，应提供变更集的分组预览和批量勾选审批 @Hua-Lei

## 执行结果观测

- [X] executor重构，并引入http插桩检测，测试result信息重构 @Hua-Lei
  例如pytest运行时注入http请求检测脚本，最后result中单开一个httpTrace的结果集合

## 测试环境、鉴权与测试数据

- [x] 项目Project下配置细化 @HeYan
  实际开发可能在多个环境下跑，如在开发/生产环境 ，目前写死了一个base_url
  后端围绕access的领域建模调整
  1.项目级配置access:一个project应该对应多个项目环境
  2.任务模块：指定测试的项目环境
- [ ] 项目Project下配置细化 @Hua-Lei
  鉴权相关... TODO
- [X] ！！可复现相关 ：被测系统状态隔离 @Hua-Lei
  简单做了初版：system prompt增强了一下，另外在项目配置中加上一个测试用清理hook入口

## 测试点建模

- [X] 结构化模板描述测试点
  原来的description应细化如：前置条件 / 测试输入与步骤 / 预期结果
- [X] 字段补充：
  priority优先级
  catogory类别
  tags
  ...

## 需求可追溯矩阵！！

- [X] 用例需要关联需求
