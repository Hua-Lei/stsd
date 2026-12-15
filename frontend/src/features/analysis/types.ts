/** 失败研判读模型与写请求，字段与 stsd.task.analysis 对齐。 */

export type AnalysisCategory = 'product_defect' | 'case_error' | 'environment_issue'
export type AnalysisStatus = 'draft' | 'confirmed'
export type EvidenceKind = 'check' | 'http_trace' | 'output' | 'manual'

export interface EvidenceRefView {
  kind: EvidenceKind
  label: string
  check_name: string
  trace_index: number | null
  excerpt: string
  note: string
}

export interface DefectReportView {
  analysis_id: string
  run_id: string
  task_id: string
  testpoint_id: string
  revision_ver: number
  testpoint_name: string
  expected: string
  actual: string
  repro_steps: string
  version: string
  environment: string
  evidence: EvidenceRefView[]
}

export interface AnalysisSummary {
  analysis_id: string
  project_id: string
  run_id: string
  task_id: string
  testpoint_id: string
  revision_ver: number
  testpoint_name: string
  result_status: string
  category: AnalysisCategory | null
  status: AnalysisStatus
  updated_by: string
  updated_at: string | null
  confirmed_by: string | null
  confirmed_at: string | null
}

export interface ExportResultView {
  file_name: string
  file_path: string
  exported_at: string
  content: string
}

export interface RegressionVerificationView {
  verification_id: string
  verify_run_id: string
  verify_task_id: string
  verify_project_version: string
  verify_env_name: string
  verify_target_version: string
  verify_target_base_url: string
  verify_revision_ver: number
  verify_result_status: string
  conclusion: 'fixed' | 'still_failing' | 'inconclusive' | string
  note: string
  verified_by: string
  verified_at: string | null
}

export interface AnalysisView extends AnalysisSummary {
  task_name: string
  project_version: string
  target_base_url: string
  basis: string
  suggested_category: AnalysisCategory | null
  model_analysis: string
  evidence: EvidenceRefView[]
  defect: DefectReportView | null
  created_by: string
  created_at: string | null
  export?: ExportResultView | null
  export_error?: string | null
  verifications?: RegressionVerificationView[]
}

/** 创建或整包更新研判时提交的内容。 */
export interface AnalysisContent {
  category: AnalysisCategory | null
  basis: string
  suggested_category: AnalysisCategory | null
  model_analysis: string
  evidence: EvidenceRefView[]
  expected: string
  actual: string
  repro_steps: string
  environment: string
}

export interface CreateAnalysisPayload extends AnalysisContent {
  run_id: string
  testpoint_id: string
  revision_ver: number
}

/** 模型返回的一次研判建议；不落库，由前端填入表单。 */
export interface AnalysisAssistView {
  category: AnalysisCategory | null
  basis: string
  model_analysis: string
  expected: string
  actual: string
  repro_steps: string
  environment: string
}

/** 运行级报告生成前仍缺少确认研判的用例。 */
export interface PendingTriageView {
  testpoint_id: string
  revision_ver: number
  testpoint_name: string
  result_status: string
  reason: 'missing' | 'draft'
}

export interface RunReportStatusView {
  project_id: string
  run_id: string
  required_count: number
  confirmed_count: number
  pending: PendingTriageView[]
  has_report: boolean
  generated_by: string | null
  generated_at: string | null
  stale: boolean
}

export interface RunReportView {
  project_id: string
  run_id: string
  task_id: string
  file_name: string
  content: string
  generated_by: string
  generated_at: string | null
  stale: boolean
}
