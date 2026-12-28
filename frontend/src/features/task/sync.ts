import type { LocalTask } from '../../types/library'
import type { DemoRun, RunItem } from '../../types/platform'
import {
  getLatestExecution,
  getRun,
  getTask,
  listProjectRuns,
  listRuns,
  listTasks,
  startTask,
} from './api'
import type { ExecutionStatus, RunSummary, RunView, TaskSummary, TaskView } from './types'

/**
 * 从后端读取任务列表与详情，映射成页面使用的形状。
 * 任一读取失败都会抛出，由页面展示错误并重试，不回退本地任务。
 */
export async function loadProjectTasks(projectId: string): Promise<LocalTask[]> {
  const summaries = await listTasks(projectId)
  const details = await Promise.all(summaries.map((summary) => getTask(projectId, summary.task_id)))
  return summaries.map((summary, index) => toLocalTask(summary, details[index]))
}

function toLocalTask(summary: TaskSummary, detail: TaskView): LocalTask {
  const items = detail.items
  return {
    id: summary.task_id,
    name: summary.title ?? summary.task_id,
    pointIds: items.map((item) => item.testpoint_id),
    status: summary.status === 'LOCKED' ? 'locked' : 'draft',
    projectVersion: summary.project_version,
    revision: summary.rev,
    createdAt: summary.created_at ?? '',
    envId: detail.env_id ?? summary.env_id ?? null,
    sourceTaskId: detail.source_task_id ?? summary.source_task_id ?? null,
    sourceRunId: detail.source_run_id ?? summary.source_run_id ?? null,
    snapshots: items.map((item) => ({
      id: item.testpoint_id,
      name: item.name || item.testpoint_id,
      revision: item.revision_ver,
      json: {},
    })),
  }
}

/** 一次请求读取项目下全部任务的执行摘要；避免按任务逐个请求 N+1。 */
export async function loadProjectRunsByProject(
  projectId: string,
  limit = 200,
): Promise<DemoRun[]> {
  const list = await listProjectRuns(projectId, limit)
  return list
    .map((summary) => toDemoRunSummary(summary))
    .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
}

/** 读取项目下所有任务的执行摘要；任一读取失败都会抛出。 */
export async function loadProjectRuns(taskIds: string[]): Promise<DemoRun[]> {
  if (!taskIds.length) return []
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
    outcomeCounts: summary.outcome_counts,
    targetBaseUrl: summary.target_base_url ?? '',
    envName: summary.env_name ?? '',
    targetVersion: summary.target_version ?? '',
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
    outcomeCounts: view.outcome_counts,
    targetBaseUrl: view.target_base_url ?? '',
    envName: view.env_name ?? '',
    targetVersion: view.target_version ?? '',
    results: view.results.map((result) => ({
      id: result.testpoint_id,
      name: result.testpoint_name || result.testpoint_id,
      revision: result.revision_ver,
      status: result.status as RunItem['status'],
      outcomeKind: result.outcome_kind,
      outcomeReason: result.outcome_reason,
      duration: result.duration_ms,
      output: result.output,
      request: {},
      checks: (result.checks ?? []).map((check) => ({
        name: check.name,
        status: check.status,
        duration: check.duration_ms,
        message: check.message,
      })),
      traceCount: result.trace_count ?? 0,
      perfMetrics: result.perf_metrics ?? null,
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
  let lastRunId = ''
  let lastStatus = ''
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
    if (status.task_run_id !== lastRunId || status.status !== lastStatus) {
      lastRunId = status.task_run_id
      lastStatus = status.status
      onStatus?.(status)
    }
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
