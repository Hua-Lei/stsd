import type { AgentOperation } from './types'

export const operationNames: Record<string, string> = {
  create_section: '创建目录',
  add_testpoint: '新建用例',
  revise_testpoint: '新建修订',
  set_implementation: '保存 pytest 实现',
  create_task: '创建任务',
  add_task_items: '添加任务用例',
}
export function operationStatus(operation: AgentOperation) {
  if (operation.error_code || operation.error_message) return '执行失败'
  return { pending: '待审批', approved: '已执行', discarded: '已拒绝' }[operation.status]
}
