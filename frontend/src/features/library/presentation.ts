import { getImplementationFiles, getLatestTestPointRevision } from './api'
import { getRun, listRuns, listTasks } from '../task/api'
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
const trialKey = (projectId: string) => `stsd.library-trials.v1:${projectId}`

export function readTrialRecords(projectId: string): Record<string, CaseRunRecord> {
  try {
    const data: unknown = JSON.parse(localStorage.getItem(trialKey(projectId)) ?? '{}')
    if (!data || typeof data !== 'object' || Array.isArray(data)) return {}
    return Object.fromEntries(
      Object.entries(data).filter(
        ([id, item]) =>
          item &&
          item.testpoint_id === id &&
          Number.isInteger(item.revision_ver) &&
          ['passed', 'failed', 'error', 'not_run'].includes(item.status) &&
          item.source === 'trial' &&
          Number.isFinite(Date.parse(item.recorded_at)),
      ),
    )
  } catch {
    return {}
  }
}

export function storeTrialRecords(projectId: string, records: Record<string, CaseRunRecord>) {
  localStorage.setItem(trialKey(projectId), JSON.stringify(records))
}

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

/** 每个任务的清单在锁定后不变，取其最新结果即可汇总用例的最近任务结果。 */
export async function loadCaseRunRecords(projectId: string, options: RequestOptions) {
  const tasks = (await listTasks(projectId, options)).filter(
    (task) => task.project_id === projectId,
  )
  const reads = await readLimited(tasks, async (task) => {
    const [latest] = await listRuns(task.task_id, 1, options)
    if (!latest) return null
    const run = await getRun(latest.run_id, options)
    if (run.task_id !== task.task_id) throw new Error('执行结果与任务不一致')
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
