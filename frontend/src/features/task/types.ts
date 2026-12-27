/** Task 后端读模型与写操作回执，字段与 stsd.task.planning 保持一致。 */
export type TaskLoadState =
  { status: 'loading' } | { status: 'ready' } | { status: 'error'; message: string }

export type TaskStatus = 'DRAFT' | 'LOCKED'

export interface TaskItemView {
  seq: number
  testpoint_id: string
  revision_ver: number
  name: string
}

export interface TaskSummary {
  task_id: string
  project_id: string
  project_version: string
  title: string | null
  status: TaskStatus
  rev: number
  item_count: number
  created_at: string | null
  updated_at: string | null
  env_id?: string | null
  source_task_id?: string | null
  source_run_id?: string | null
}

export interface TaskView extends TaskSummary {
  items: TaskItemView[]
  config_snapshot?: Record<string, unknown> | null
}

export interface CreateTaskResult {
  task_id: string
  status: TaskStatus
}

export interface RenameTaskResult {
  task_id: string
  title: string | null
  rev: number
}

export interface RejectedItem {
  testpoint_id: string
  reason: 'DUPLICATE' | 'NOT_FOUND' | 'REVISION_NOT_FOUND'
}

export interface AddItemsResult {
  task_id: string
  rev: number
  added: TaskItemView[]
  rejected: RejectedItem[]
}

export interface RemoveItemsResult {
  task_id: string
  rev: number
  removed: string[]
  not_found: string[]
}

export interface LockTaskResult {
  task_id: string
  status: TaskStatus
  item_count: number
}

export interface StartTaskResult {
  task_id: string
  status: string
}

export type ExecutionStatusValue = 'pending' | 'running' | 'done' | 'failed'

export interface ExecutionStatus {
  task_run_id: string
  task_id: string
  project_id: string
  status: ExecutionStatusValue
  created_at: string
  started_at: string | null
  finished_at: string | null
  last_error: string | null
}

export type RunStatus = 'passed' | 'failed' | 'error' | 'not_run'
export type CheckStatus = 'passed' | 'failed' | 'error' | 'skipped'
export type HttpPhase = '' | 'setup' | 'call' | 'teardown'
export type HttpOutcome =
  | 'business_success'
  | 'business_rejected'
  | 'timeout'
  | 'connection_error'
  | 'unknown'
export type OutcomeKind =
  | 'business_success'
  | 'business_rejected'
  | 'timeout'
  | 'connection_error'
  | 'assertion_failed'
  | 'execution_error'
  | 'not_run'

export interface RunCounts {
  total: number
  passed: number
  failed: number
  error: number
  not_run: number
}

export interface RunSummary {
  run_id: string
  task_id: string
  task_name: string
  project_version: string
  received_at: string | null
  counts: RunCounts
  target_base_url?: string
  env_name?: string
  target_version?: string
  outcome_counts?: Record<string, number>
}

/** 平台无关的子检查项明细（pytest 用例、断言项等）。 */
export interface CheckResultView {
  name: string
  status: CheckStatus
  duration_ms: number
  message: string
}

/** 单次 HTTP 交互现场证据；键名与后端事件/证据表保持一致。 */
export interface HttpTraceView {
  check_name: string
  method: string
  url: string
  request_headers: Record<string, string>
  request_body: string
  status_code: number | null
  response_headers: Record<string, string>
  response_body: string
  duration_ms: number
  error: string
  outcome?: HttpOutcome
  phase?: HttpPhase
}

export interface PerformanceMetricsView {
  tool: string
  requests_total: number
  rps: number
  error_rate: number
  failed_requests: number
  avg_ms: number
  min_ms: number
  med_ms: number
  p90_ms: number
  p95_ms: number
  p99_ms: number
  max_ms: number
  vus_max: number
  iterations: number
  data_received_bytes: number
  data_sent_bytes: number
  checks_passed: number
  checks_failed: number
  thresholds_total: number
  thresholds_failed: number
}

export interface PerfDiffView {
  base_rps: number
  target_rps: number
  rps_delta_pct: number | null
  base_avg_ms: number
  target_avg_ms: number
  avg_ms_delta_pct: number | null
  base_p95_ms: number
  target_p95_ms: number
  p95_ms_delta_pct: number | null
  base_p99_ms: number
  target_p99_ms: number
  p99_ms_delta_pct: number | null
  base_error_rate: number
  target_error_rate: number
  error_rate_delta: number
}

export interface RevisionResultView {
  position: number
  testpoint_id: string
  revision_ver: number
  testpoint_name: string
  status: RunStatus
  output: string
  duration_ms: number
  checks?: CheckResultView[]
  trace_count?: number
  outcome_kind?: OutcomeKind
  outcome_reason?: string
  perf_metrics?: PerformanceMetricsView | null
}

export interface RunView extends RunSummary {
  results: RevisionResultView[]
}

export type RunChangeKind =
  | 'fixed'
  | 'regressed'
  | 'still_failing'
  | 'still_passing'
  | 'only_in_base'
  | 'only_in_target'
  | 'other'

export interface CheckDiffView {
  name: string
  base_status: string | null
  target_status: string | null
  base_message: string
  target_message: string
  changed: boolean
}

export interface RunComparisonItemView {
  testpoint_id: string
  testpoint_name: string
  change: RunChangeKind
  revision_changed: boolean
  base: RevisionResultView | null
  target: RevisionResultView | null
  check_diffs: CheckDiffView[]
  perf_diff?: PerfDiffView | null
}

export interface RunComparisonSummary {
  total: number
  fixed: number
  regressed: number
  still_failing: number
  still_passing: number
  only_in_base: number
  only_in_target: number
  revision_changed: number
  other?: number
}

export interface RunComparisonView {
  base: RunSummary
  target: RunSummary
  summary: RunComparisonSummary
  items: RunComparisonItemView[]
}
