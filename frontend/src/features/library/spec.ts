import type {
  RequirementRef,
  RevisionSource,
  TestCaseCategory,
  TestCasePriority,
  TestCaseSpec,
  TestPointRevision,
} from './types'

export const sourceLabels: Record<RevisionSource, string> = {
  manual: '人工',
  ai: 'AI 生成',
  ai_edited: 'AI · 已审改',
}

export const sourceColors: Record<RevisionSource, string> = {
  manual: 'default',
  ai: 'purple',
  ai_edited: 'geekblue',
}

export const editFieldLabels: Record<string, string> = {
  name: '名称',
  description: '补充说明',
  proj_ver: '项目版本',
  requirements: '需求关联',
  'spec.category': '场景分类',
  'spec.priority': '优先级',
  'spec.endpoint': '目标接口',
  'spec.preconditions': '前置条件',
  'spec.request_params': '请求参数',
  'spec.expected': '期望与判据',
  'spec.cleanup': '清理策略',
  implementation: '实现代码',
}

export function formatEditField(field: string): string {
  return editFieldLabels[field] ?? field
}

export const categoryLabels: Record<TestCaseCategory, string> = {
  normal: '正常',
  boundary: '边界',
  permission: '权限',
  exception: '异常',
  other: '其他',
}

export const categoryColors: Record<TestCaseCategory, string> = {
  normal: 'green',
  boundary: 'blue',
  permission: 'purple',
  exception: 'orange',
  other: 'default',
}

export const priorityColors: Record<TestCasePriority, string> = {
  P0: 'red',
  P1: 'volcano',
  P2: 'gold',
  P3: 'default',
}

export const CATEGORY_OPTIONS: { value: TestCaseCategory; label: string }[] = (
  Object.keys(categoryLabels) as TestCaseCategory[]
).map((value) => ({
  value,
  label: categoryLabels[value],
}))

export const PRIORITY_OPTIONS: { value: TestCasePriority; label: string }[] = [
  { value: 'P0', label: 'P0（核心阻断）' },
  { value: 'P1', label: 'P1（重要）' },
  { value: 'P2', label: 'P2（一般）' },
  { value: 'P3', label: 'P3（低）' },
]

export function normalizeRequirementsForSubmit(
  rows?: Partial<RequirementRef>[] | null,
): RequirementRef[] {
  if (!Array.isArray(rows)) return []
  const result: RequirementRef[] = []
  const seen = new Set<string>()
  for (const row of rows) {
    const reqId = typeof row?.req_id === 'string' ? row.req_id.trim() : ''
    if (!reqId) continue
    const docId =
      typeof row?.doc_id === 'string' && row.doc_id.trim() ? row.doc_id.trim() : null
    const key = `${reqId}::${docId ?? ''}`
    if (seen.has(key)) continue
    seen.add(key)
    result.push({
      req_id: reqId,
      doc_id: docId,
      title: typeof row?.title === 'string' ? row.title.trim() : '',
      excerpt: typeof row?.excerpt === 'string' ? row.excerpt.trim() : '',
    })
  }
  return result
}

export function normalizeSpecForSubmit(raw?: TestCaseSpec | null): TestCaseSpec | null {
  if (!raw || typeof raw !== 'object') return null
  const spec: TestCaseSpec = {
    category: raw.category || null,
    priority: raw.priority || null,
    endpoint: typeof raw.endpoint === 'string' ? raw.endpoint.trim() : '',
    preconditions: typeof raw.preconditions === 'string' ? raw.preconditions.trim() : '',
    request_params: typeof raw.request_params === 'string' ? raw.request_params.trim() : '',
    expected: typeof raw.expected === 'string' ? raw.expected.trim() : '',
    cleanup: typeof raw.cleanup === 'string' ? raw.cleanup.trim() : '',
  }
  if (
    !spec.category &&
    !spec.priority &&
    !spec.endpoint &&
    !spec.preconditions &&
    !spec.request_params &&
    !spec.expected &&
    !spec.cleanup
  ) {
    return null
  }
  return spec
}

/** 冻结前软性完整性检查（不阻断冻结，仅提醒审核人）。 */
export function missingFreezeItems(revision: TestPointRevision | null): string[] {
  if (!revision) return []
  const missing: string[] = []
  if (!revision.requirements?.length) missing.push('需求关联（req_id）')
  if (!revision.spec?.category) missing.push('场景分类（正常/边界/权限）')
  if (!revision.spec?.preconditions?.trim()) missing.push('前置条件')
  if (!revision.spec?.request_params?.trim()) missing.push('请求参数')
  if (!revision.spec?.expected?.trim()) missing.push('期望与判据')
  if (!revision.spec?.cleanup?.trim()) missing.push('清理策略')
  return missing
}
