import { request } from '../../api/http'
import type { LocalTask } from '../../types/library'
import type { DemoRun, RunItem } from '../../types/platform'
import {
  getLatestExecution,
  getRun,
  getTask,
  listRuns,
  listTasks,
  startTask,
} from './api'
import type {
  ExecutionStatus,
  RunSummary,
  RunView,
  TaskSummary,
  TaskView,
} from './types'

/** 判断项目是否已经存在于后端；网络或 404 都视为尚未接入。 */
export async function projectExists(projectId: string): Promise<boolean> {
  try {
    await request(`/projects/${encodeURIComponent(projectId)}`, {
      method: 'GET',
    })
    return true
  } catch {
    return false
  }
}

/**
 * 从后端读取任务列表与详情，映射成本地页面使用的形状。
 * 后端不可用或项目尚未接入时返回 null，调用方保留本地演示数据。
 */
export async function loadProjectTasks(projectId: string): Promise<LocalTask[] | null> {
  if (!(await projectExists(projectId))) return null

  let summaries: TaskSummary[]
  try {
    summaries = await listTasks(projectId)
  } catch {
    return null
  }

  const details = await Promise.all(
    summaries.map((summary) => getTask(projectId, summary.task_id).catch(() => null)),
  )
  return summaries.map((summary, index) => toLocalTask(summary, details[index]))
}

function toLocalTask(summary: TaskSummary, detail: TaskView | null): LocalTask {
  const items = detail?.items ?? []
  return {
    id: summary.task_id,
    name: summary.title ?? summary.task_id,
    pointIds: items.map((item) => item.testpoint_id),
    status: summary.status === 'LOCKED' ? 'locked' : 'draft',
    projectVersion: summary.project_version,
    revision: summary.rev,
    createdAt: summary.created_at ?? '',
    snapshots: items.map((item) => ({
      id: item.testpoint_id,
      name: item.name || item.testpoint_id,
      revision: item.revision_ver,
      json: {},
    })),
  }
}

/** 读取项目下所有任务的执行摘要；任务详情按需再取。 */
export async function loadProjectRuns(taskIds: string[]): Promise<DemoRun[] | null> {
  if (!taskIds.length) return []
  try {
    const lists = await Promise.all(taskIds.map((taskId) => listRuns(taskId, 50)))
    const seen = new Set<string>()
    const runs: DemoRun[] = []
    for (const list of lists) {
      for (const summary of list) {
        if (seen.has(summary.run_id)) continue
        seen.add(summary.run_id)
        runs.push(toDemoRunSummary(summary))
      }
    }
    return runs.sort((a, b) => b.createdAt.localeCompare(a.createdAt))
  } catch {
    return null
  }
}

export function toDemoRunSummary(summary: RunSummary): DemoRun {
  return {
    id: summary.run_id,
    taskId: summary.task_id,
    taskName: summary.task_name || summary.task_id,
    projectVersion: summary.project_version,
    createdAt: summary.received_at ?? '',
    status: 'done',
    executionStatus: 'done',
    counts: summary.counts,
    results: [],
  }
}

export function toDemoRun(view: RunView): DemoRun {
  return {
    id: view.run_id,
    taskId: view.task_id,
    taskName: view.task_name || view.task_id,
    projectVersion: view.project_version,
    createdAt: view.received_at ?? '',
    status: 'done',
    executionStatus: 'done',
    counts: view.counts,
    results: view.results.map((result) => ({
      id: result.testpoint_id,
      name: result.testpoint_name || result.testpoint_id,
      revision: result.revision_ver,
      status: result.status as RunItem['status'],
      duration: result.duration_ms,
      output: result.output,
      request: {},
    })),
  }
}

export interface TaskExecutionWait {
  status: ExecutionStatus
  run: RunView | null
}

/**
 * 启动已锁定的任务并等待新执行出现。
 * 状态轮询走 executions/latest；只有 done 才去取执行结果。
 */
export async function startTaskAndWait(
  projectId: string,
  taskId: string,
  actorId: string,
  knownRunIds: string[],
  onStatus?: (status: ExecutionStatus) => void,
  timeoutMs = 180_000,
): Promise<TaskExecutionWait | null> {
  await startTask(projectId, taskId, actorId)
  const known = new Set(knownRunIds)
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    await sleep(1_000)
    let status: ExecutionStatus
    try {
      status = await getLatestExecution(projectId, taskId)
    } catch {
      continue
    }
    if (known.has(status.task_run_id)) continue
    onStatus?.(status)
    if (status.status === 'failed') {
      return { status, run: null }
    }
    if (status.status === 'done') {
      try {
        return { status, run: await getRun(status.task_run_id) }
      } catch {
        continue
      }
    }
  }
  return null
}

function sleep(milliseconds: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, milliseconds))
}
