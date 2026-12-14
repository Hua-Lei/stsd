import type { AnalysisCategory, AnalysisStatus } from './types'

export const categoryLabels: Record<AnalysisCategory, string> = {
  product_defect: '产品缺陷',
  case_error: '用例错误',
  environment_issue: '环境问题',
}

export function statusLabel(status: AnalysisStatus): string {
  return status === 'confirmed' ? '已确认' : '草稿'
}
