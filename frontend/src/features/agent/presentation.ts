import type { AgentOperation } from './types'

export const operationNames: Record<string, string> = {
  create_section: '创建目录',
  add_testpoint: '新建用例',
  revise_testpoint: '新建修订',
  set_implementation: '保存 pytest 实现',
  create_task: '创建任务',
  add_task_items: '添加任务用例',
  upsert_project_environment: '更新环境配置',
  update_version_scope: '更新版本范围',
}
export function operationSummary(operation: AgentOperation): string {
  const payload = operation.payload
  const name = typeof payload.name === 'string' ? payload.name : ''
  switch (operation.kind) {
    case 'create_section':
      return name ? `创建目录「${name}」` : '创建目录'
    case 'add_testpoint':
      return name ? `新建用例「${name}」` : '新建用例'
    case 'revise_testpoint':
      return name ? `新建修订「${name}」` : '新建修订'
    case 'set_implementation': {
      const testpoint = typeof payload.testpoint_id === 'string' ? payload.testpoint_id : ''
      const revision = typeof payload.revision_ver === 'number' ? payload.revision_ver : null
      if (!testpoint) return '保存 pytest 实现'
      return `保存实现（${testpoint}${revision ? ` · v${revision}` : ''}）`
    }
    case 'create_task': {
      const title = typeof payload.title === 'string' ? payload.title : ''
      return title ? `创建任务「${title}」` : '创建任务'
    }
    case 'add_task_items': {
      const pins = payload.pins
      const count =
        pins && typeof pins === 'object' && !Array.isArray(pins) ? Object.keys(pins).length : 0
      return count ? `添加任务用例（${count} 条）` : '添加任务用例'
    }
    case 'upsert_project_environment': {
      const envId = typeof payload.env_id === 'string' ? payload.env_id : ''
      const label = name || envId
      return label ? `更新环境配置「${label}」` : '更新环境配置'
    }
    case 'update_version_scope': {
      const projVer = typeof payload.proj_ver === 'string' ? payload.proj_ver : ''
      return projVer ? `更新版本范围（${projVer}）` : '更新版本范围'
    }
    default:
      return operationNames[operation.kind] ?? operation.kind
  }
}

export function operationStatus(operation: AgentOperation) {
  if (operation.error_code || operation.error_message) return '执行失败'
  return { pending: '待审批', approved: '已执行', discarded: '已拒绝' }[operation.status]
}
