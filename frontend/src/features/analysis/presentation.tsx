import { Tag } from 'antd'
import { categoryLabels } from './labels'
import type { AnalysisCategory } from './types'

const categoryColors: Record<AnalysisCategory, string> = {
  product_defect: 'error',
  case_error: 'warning',
  environment_issue: 'processing',
}

export function CategoryTag({ category }: { category: AnalysisCategory | null }) {
  if (!category) return <Tag>未研判</Tag>
  return <Tag color={categoryColors[category]}>{categoryLabels[category]}</Tag>
}
