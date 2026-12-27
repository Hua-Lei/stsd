import { request, type RequestOptions } from '../../api/http'
import type {
  AddItemsResult,
  CreateTaskResult,
  HttpTraceView,
  ExecutionStatus,
  LockTaskResult,
  RemoveItemsResult,
  RenameTaskResult,
  RunComparisonView,
  RunSummary,
  RunView,
  StartTaskResult,
  TaskSummary,
  TaskView,
} from './types'

function tasksPath(projectId: string): string {
  return `/projects/${encodeURIComponent(projectId)}/tasks`
}

function taskPath(projectId: string, taskId: string): string {
  return `${tasksPath(projectId)}/${encodeURIComponent(taskId)}`
}

export function listTasks(projectId: string, options: RequestOptions = {}): Promise<TaskSummary[]> {
  return request<TaskSummary[]>(tasksPath(projectId), {
    ...options,
    method: 'GET',
  })
}

export function getTask(
  projectId: string,
  taskId: string,
  options: RequestOptions = {},
): Promise<TaskView> {
  return request<TaskView>(taskPath(projectId, taskId), {
    ...options,
    method: 'GET',
  })
}

export function createTask(
  projectId: string,
  projectVersion: string,
  title?: string,
  envId?: string,
  source?: { sourceTaskId?: string; sourceRunId?: string },
  options: RequestOptions = {},
): Promise<CreateTaskResult> {
  return request<CreateTaskResult>(tasksPath(projectId), {
    ...options,
    method: 'POST',
    body: {
      project_version: projectVersion,
      title,
      ...(envId ? { env_id: envId } : {}),
      ...(source?.sourceTaskId ? { source_task_id: source.sourceTaskId } : {}),
      ...(source?.sourceRunId ? { source_run_id: source.sourceRunId } : {}),
    },
  })
}

export function compareRuns(
  baseRunId: string,
  targetRunId: string,
  options: RequestOptions = {},
): Promise<RunComparisonView> {
  const query = new URLSearchParams({
    base_run_id: baseRunId,
    target_run_id: targetRunId,
  })
  return request<RunComparisonView>(`/results/compare?${query}`, {
    ...options,
    method: 'GET',
  })
}

export function setTaskEnvironment(
  projectId: string,
  taskId: string,
  envId: string | null,
  options: RequestOptions = {},
): Promise<{ task_id: string; env_id: string | null; rev: number }> {
  return request<{ task_id: string; env_id: string | null; rev: number }>(
    `${taskPath(projectId, taskId)}/environment`,
    { ...options, method: 'PUT', body: { env_id: envId } },
  )
}

export function renameTask(
  projectId: string,
  taskId: string,
  title: string | null,
  options: RequestOptions = {},
): Promise<RenameTaskResult> {
  return request<RenameTaskResult>(taskPath(projectId, taskId), {
    ...options,
    method: 'PATCH',
    body: { title },
  })
}

export function addTaskItems(
  projectId: string,
  taskId: string,
  testpointIds: string[],
  pinVersions?: Record<string, number>,
  options: RequestOptions = {},
): Promise<AddItemsResult> {
  return request<AddItemsResult>(`${taskPath(projectId, taskId)}/items`, {
    ...options,
    method: 'POST',
    body: {
      testpoint_ids: testpointIds,
      ...(pinVersions && Object.keys(pinVersions).length ? { pin_versions: pinVersions } : {}),
    },
  })
}

export function removeTaskItems(
  projectId: string,
  taskId: string,
  testpointIds: string[],
  options: RequestOptions = {},
): Promise<RemoveItemsResult> {
  return request<RemoveItemsResult>(`${taskPath(projectId, taskId)}/items/remove`, {
    ...options,
    method: 'POST',
    body: { testpoint_ids: testpointIds },
  })
}

export function lockTask(
  projectId: string,
  taskId: string,
  options: RequestOptions = {},
): Promise<LockTaskResult> {
  return request<LockTaskResult>(`${taskPath(projectId, taskId)}/lock`, {
    ...options,
    method: 'POST',
  })
}

export function startTask(
  projectId: string,
  taskId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<StartTaskResult> {
  return request<StartTaskResult>(`${taskPath(projectId, taskId)}/start`, {
    ...options,
    method: 'POST',
    actorId,
  })
}

export function getLatestExecution(
  projectId: string,
  taskId: string,
  options: RequestOptions = {},
): Promise<ExecutionStatus> {
  return request<ExecutionStatus>(`${taskPath(projectId, taskId)}/executions/latest`, {
    ...options,
    method: 'GET',
  })
}

export function listRuns(
  taskId?: string,
  limit = 50,
  options: RequestOptions = {},
): Promise<RunSummary[]> {
  const query = new URLSearchParams({ limit: String(limit) })
  if (taskId) query.set('task_id', taskId)
  return request<RunSummary[]>(`/results/runs?${query}`, {
    ...options,
    method: 'GET',
  })
}

export function listProjectRuns(
  projectId: string,
  limit = 200,
  options: RequestOptions = {},
): Promise<RunSummary[]> {
  const query = new URLSearchParams({ project_id: projectId, limit: String(limit) })
  return request<RunSummary[]>(`/results/runs?${query}`, {
    ...options,
    method: 'GET',
  })
}

export function getRun(runId: string, options: RequestOptions = {}): Promise<RunView> {
  return request<RunView>(`/results/runs/${encodeURIComponent(runId)}`, {
    ...options,
    method: 'GET',
  })
}

/** 按需读取一条修订的 HTTP 现场证据；列表与详情接口不带正文。 */
export function getRevisionTraces(
  runId: string,
  testpointId: string,
  revisionVer: number,
  options: RequestOptions = {},
): Promise<HttpTraceView[]> {
  return request<HttpTraceView[]>(
    `/results/runs/${encodeURIComponent(runId)}/results/${encodeURIComponent(testpointId)}/${revisionVer}/traces`,
    { ...options, method: 'GET' },
  )
}
