import type {
  RequirementRef,
  RevisionBaseline,
  TestCaseSpec,
  TestPointRevision,
} from './types'
import { categoryLabels } from './spec'

export interface RevisionSnapshot {
  name: string
  proj_ver: string
  description: string
  requirements: RequirementRef[]
  spec: TestCaseSpec | null
  files: Record<string, string>
}

export interface FieldDiffItem {
  key: string
  label: string
  before: string
  after: string
  changed: boolean
}

export interface DiffLine {
  kind: 'context' | 'add' | 'remove'
  oldLine: number | null
  newLine: number | null
  text: string
}

export interface FileDiffItem {
  path: string
  status: 'added' | 'removed' | 'modified' | 'unchanged'
  lines: DiffLine[]
}

export interface SnapshotDiffResult {
  fields: FieldDiffItem[]
  files: FileDiffItem[]
  changedFieldCount: number
  changedFileCount: number
}

export function snapshotFromRevision(
  revision: TestPointRevision,
  files: Record<string, string> = {},
): RevisionSnapshot {
  return {
    name: revision.name ?? '',
    proj_ver: revision.proj_ver ?? '',
    description: revision.description ?? '',
    requirements: revision.requirements ?? [],
    spec: revision.spec ?? null,
    files,
  }
}

export function snapshotFromBaseline(baseline: RevisionBaseline): RevisionSnapshot {
  return {
    name: baseline.name ?? '',
    proj_ver: baseline.proj_ver ?? '',
    description: baseline.description ?? '',
    requirements: baseline.requirements ?? [],
    spec: baseline.spec ?? null,
    files: baseline.implementation_files ?? {},
  }
}

function formatRequirements(items: RequirementRef[]): string {
  if (!items.length) return ''
  return items
    .map((ref) => {
      const parts = [ref.req_id]
      if (ref.doc_id) parts.push(`[${ref.doc_id}]`)
      if (ref.title) parts.push(ref.title)
      if (ref.excerpt) parts.push(`— ${ref.excerpt}`)
      return parts.join(' ')
    })
    .join('\n')
}

function formatCategory(value?: TestCaseSpec['category']): string {
  if (!value) return ''
  return categoryLabels[value] ?? value
}

/** 轻量级行级 LCS Diff；超大文件时退化为整块对比，避免卡顿。 */
export function diffLines(beforeText: string, afterText: string): DiffLine[] {
  const before = beforeText === '' ? [] : beforeText.replace(/\r\n/g, '\n').split('\n')
  const after = afterText === '' ? [] : afterText.replace(/\r\n/g, '\n').split('\n')

  if (before.length === 0 && after.length === 0) return []
  if (before.length * after.length > 250_000) {
    return [
      ...before.map((text, idx) => ({
        kind: 'remove' as const,
        oldLine: idx + 1,
        newLine: null,
        text,
      })),
      ...after.map((text, idx) => ({
        kind: 'add' as const,
        oldLine: null,
        newLine: idx + 1,
        text,
      })),
    ]
  }

  const m = before.length
  const n = after.length
  const dp: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0))

  for (let i = m - 1; i >= 0; i -= 1) {
    for (let j = n - 1; j >= 0; j -= 1) {
      if (before[i] === after[j]) {
        dp[i][j] = dp[i + 1][j + 1] + 1
      } else {
        dp[i][j] = dp[i + 1][j] >= dp[i][j + 1] ? dp[i + 1][j] : dp[i][j + 1]
      }
    }
  }

  const result: DiffLine[] = []
  let i = 0
  let j = 0
  while (i < m && j < n) {
    if (before[i] === after[j]) {
      result.push({ kind: 'context', oldLine: i + 1, newLine: j + 1, text: before[i] })
      i += 1
      j += 1
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      result.push({ kind: 'remove', oldLine: i + 1, newLine: null, text: before[i] })
      i += 1
    } else {
      result.push({ kind: 'add', oldLine: null, newLine: j + 1, text: after[j] })
      j += 1
    }
  }
  while (i < m) {
    result.push({ kind: 'remove', oldLine: i + 1, newLine: null, text: before[i] })
    i += 1
  }
  while (j < n) {
    result.push({ kind: 'add', oldLine: null, newLine: j + 1, text: after[j] })
    j += 1
  }
  return result
}

export function computeSnapshotDiff(
  before: RevisionSnapshot,
  after: RevisionSnapshot,
): SnapshotDiffResult {
  const bSpec = before.spec ?? {}
  const aSpec = after.spec ?? {}

  const rawFields: Array<{ key: string; label: string; before: string; after: string }> = [
    { key: 'name', label: '用例名称', before: before.name, after: after.name },
    { key: 'proj_ver', label: '项目版本', before: before.proj_ver, after: after.proj_ver },
    { key: 'description', label: '补充说明', before: before.description, after: after.description },
    {
      key: 'requirements',
      label: '需求关联',
      before: formatRequirements(before.requirements),
      after: formatRequirements(after.requirements),
    },
    {
      key: 'spec.category',
      label: '场景分类',
      before: formatCategory(bSpec.category),
      after: formatCategory(aSpec.category),
    },
    {
      key: 'spec.priority',
      label: '优先级',
      before: bSpec.priority ?? '',
      after: aSpec.priority ?? '',
    },
    {
      key: 'spec.endpoint',
      label: '目标接口',
      before: bSpec.endpoint ?? '',
      after: aSpec.endpoint ?? '',
    },
    {
      key: 'spec.preconditions',
      label: '前置条件',
      before: bSpec.preconditions ?? '',
      after: aSpec.preconditions ?? '',
    },
    {
      key: 'spec.request_params',
      label: '请求参数',
      before: bSpec.request_params ?? '',
      after: aSpec.request_params ?? '',
    },
    {
      key: 'spec.expected',
      label: '期望与判据',
      before: bSpec.expected ?? '',
      after: aSpec.expected ?? '',
    },
    {
      key: 'spec.cleanup',
      label: '清理策略',
      before: bSpec.cleanup ?? '',
      after: aSpec.cleanup ?? '',
    },
  ]

  const fields: FieldDiffItem[] = rawFields.map((item) => ({
    ...item,
    changed: item.before !== item.after,
  }))

  const allPaths = Array.from(
    new Set([...Object.keys(before.files), ...Object.keys(after.files)]),
  ).sort()

  const files: FileDiffItem[] = allPaths.map((path) => {
    const hasBefore = Object.prototype.hasOwnProperty.call(before.files, path)
    const hasAfter = Object.prototype.hasOwnProperty.call(after.files, path)
    const bContent = before.files[path] ?? ''
    const aContent = after.files[path] ?? ''
    let status: FileDiffItem['status'] = 'unchanged'
    if (!hasBefore && hasAfter) status = 'added'
    else if (hasBefore && !hasAfter) status = 'removed'
    else if (bContent !== aContent) status = 'modified'
    return {
      path,
      status,
      lines: status === 'unchanged' ? [] : diffLines(bContent, aContent),
    }
  })

  return {
    fields,
    files,
    changedFieldCount: fields.filter((f) => f.changed).length,
    changedFileCount: files.filter((f) => f.status !== 'unchanged').length,
  }
}
