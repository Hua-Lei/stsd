import { getImplementationFiles, getLatestTestPointRevision } from './api'
import { getRun, listProjectRuns } from '../task/api'
import type { RequestOptions } from '../../api/http'
import type { RevisionTrialResult, TestPointTreeNode } from './types'

export interface CaseRunRecord {
  testpoint_id: string
  revision_ver: number
  status: RevisionTrialResult['status']
  recorded_at: string
  source: 'task' | 'trial'
}

export const runLabels = {
  passed: '通过',
  failed: '失败',
  error: '出错',
  not_run: '未运行',
  running: '运行中',
  loading: '读取中',
  unknown: '未知',
}
export type LibraryRunStatus = keyof typeof runLabels
export function newerRecord(a?: CaseRunRecord, b?: CaseRunRecord): CaseRunRecord | undefined {
  if (!a) return b
  if (!b) return a
  return (Date.parse(a.recorded_at) || 0) >= (Date.parse(b.recorded_at) || 0) ? a : b
}

async function readLimited<T, R>(items: T[], read: (item: T) => Promise<R>) {
  const results: PromiseSettledResult<R>[] = new Array(items.length)
  let next = 0
  await Promise.all(
    Array.from({ length: Math.min(4, items.length) }, async () => {
      while (next < items.length) {
        const index = next++
        try {
          results[index] = { status: 'fulfilled', value: await read(items[index]) }
        } catch (reason) {
          results[index] = { status: 'rejected', reason }
        }
      }
    }),
  )
  return results
}

/** 一次读取项目执行摘要，按任务去重只拉取每个任务最新一次执行的明细。 */
export async function loadCaseRunRecords(projectId: string, options: RequestOptions) {
  const summaries = await listProjectRuns(projectId, 200, options)
  const latestByTask = new Map<string, string>()
  for (const summary of summaries) {
    if (!latestByTask.has(summary.task_id)) {
      latestByTask.set(summary.task_id, summary.run_id)
    }
  }
  const latestEntries = [...latestByTask.entries()]
  const reads = await readLimited(latestEntries, async ([taskId, runId]) => {
    const run = await getRun(runId, options)
    if (run.task_id !== taskId) throw new Error('执行结果与任务不一致')
    return run
  })
  const records: Record<string, CaseRunRecord> = {}
  for (const read of reads) {
    if (read.status !== 'fulfilled' || !read.value) continue
    for (const result of read.value.results) {
      const record: CaseRunRecord = {
        testpoint_id: result.testpoint_id,
        revision_ver: result.revision_ver,
        status: result.status,
        recorded_at: read.value.received_at ?? '',
        source: 'task',
      }
      records[result.testpoint_id] = newerRecord(records[result.testpoint_id], record)!
    }
  }
  return { records, incomplete: reads.some((read) => read.status === 'rejected') }
}

/** 只索引 Python 字符串中的 URL / 路径字面量，保留 f-string 的动态占位符。 */
export function requestPaths(files: Record<string, string>): string[] {
  const paths = new Set<string>()
  for (const code of Object.values(files)) {
    for (const literal of code.matchAll(/(?:[frbu]{0,2})(["'])((?:\\.|(?!\1)[^\\\r\n])*)\1/gi)) {
      const match = literal[2].match(/^(?:https?:\/\/[^/]+|\{[^}]+\})?(\/[^\s]+)$/)
      if (match) paths.add(match[1])
    }
  }
  return [...paths]
}

export async function loadCasePaths(points: TestPointTreeNode[], options: RequestOptions) {
  const reads = await readLimited(points, async (point) => {
    const revision = await getLatestTestPointRevision(point.node_id, options)
    if (revision.project_id !== point.project_id || revision.testpoint_id !== point.node_id)
      throw new Error('修订与项目不一致')
    const files = revision.implementation
      ? await getImplementationFiles(point.node_id, revision.revision_ver, options)
      : {}
    return requestPaths(files)
  })
  return {
    paths: Object.fromEntries(
      reads.flatMap((read, index) =>
        read.status === 'fulfilled' ? [[points[index].node_id, read.value]] : [],
      ),
    ) as Record<string, string[]>,
    incomplete: reads.some((read) => read.status === 'rejected'),
  }
}
