/** 用例库接口的数据类型，本地演示数据类型位于 src/types/library.ts。 */
export type TestPointStatus = 'frozen' | 'draft'
export type RevisionSource = 'manual' | 'ai' | 'ai_edited'
export type TestCaseCategory = 'normal' | 'boundary' | 'permission' | 'exception' | 'other'
export type TestCasePriority = 'P0' | 'P1' | 'P2' | 'P3'

export interface RevisionEditEntry {
  actor_id: string
  edited_at: string
  fields: string[]
}

export interface RevisionProvenance {
  source: RevisionSource
  model?: string | null
  prompt_version?: string | null
  agent_session_id?: string | null
  agent_operation_id?: string | null
  generated_at?: string | null
  frozen_by?: string | null
  frozen_at?: string | null
  edits?: RevisionEditEntry[]
}

export interface RevisionBaseline {
  name: string
  description: string
  proj_ver: string
  requirements?: RequirementRef[]
  spec?: TestCaseSpec | null
  implementation_files?: Record<string, string> | null
}

export interface RequirementRef {
  req_id: string
  doc_id?: string | null
  title?: string
  excerpt?: string
}

export interface TestCaseSpec {
  category?: TestCaseCategory | null
  priority?: TestCasePriority | null
  endpoint?: string
  preconditions?: string
  request_params?: string
  expected?: string
  cleanup?: string
}

export interface LibraryProject {
  project_id: string
  name: string
  web_config: Record<string, unknown>
  created_at: string
}

export interface SectionTreeNode {
  node_type: 'section'
  node_id: string
  project_id: string
  parent_id: string | null
  name: string
  created_at: string
}

export interface TestPointTreeNode extends Omit<SectionTreeNode, 'node_type'> {
  node_type: 'testpoint'
  latest_revision_ver: number
  latest_revision_status: TestPointStatus
  latest_frozen_revision_ver: number | null
  requirement_ids?: string[]
  category?: TestCaseCategory | null
  latest_revision_source?: RevisionSource
}

export type LibraryTreeNode = SectionTreeNode | TestPointTreeNode

export interface CreateTestPointInput {
  section_id: string
  name: string
  proj_ver: string
  description?: string
  requirements?: RequirementRef[]
  spec?: TestCaseSpec | null
  provenance?: RevisionProvenance | null
  ai_baseline?: RevisionBaseline | null
}

export interface CreateRevisionInput {
  proj_ver: string
  name: string
  description: string
  requirements?: RequirementRef[]
  spec?: TestCaseSpec | null
  provenance?: RevisionProvenance | null
  ai_baseline?: RevisionBaseline | null
}

export interface UpdateDraftRevisionInput {
  name: string
  description: string
  proj_ver?: string | null
  requirements?: RequirementRef[]
  spec?: TestCaseSpec | null
  provenance?: RevisionProvenance | null
  ai_baseline?: RevisionBaseline | null
}

export interface ImplementationDraft {
  kind: 'pytest'
  requirements: { python_version: string; pip: string[] }
  runtime_spec: { main_file: string }
  inputs: string[]
  files: Record<string, string>
}

export interface TestImplementation extends Omit<ImplementationDraft, 'files'> {
  source: { files: { path: string; content_hash: string }[] }
}

export interface SaveImplementationInput {
  implementation: TestImplementation
  files: Record<string, string>
}

export interface RevisionTrialResult {
  testpoint_id: string
  revision_ver: number
  status: 'passed' | 'failed' | 'error' | 'not_run'
  output: string
  duration_ms: number
  outcome_kind?:
    | 'business_success'
    | 'business_rejected'
    | 'timeout'
    | 'connection_error'
    | 'assertion_failed'
    | 'execution_error'
    | 'not_run'
  outcome_reason?: string
}

export type FullLibraryTreeNode =
  (SectionTreeNode & { children: FullLibraryTreeNode[] }) | TestPointTreeNode

export interface TestPointRevision {
  testpoint_id: string
  project_id: string
  revision_ver: number
  name: string
  description: string
  implementation: TestImplementation | null
  proj_ver: string
  status: TestPointStatus
  testpoint_deleted: boolean
  created_at: string
  created_by: string
  requirements?: RequirementRef[]
  spec?: TestCaseSpec | null
  provenance?: RevisionProvenance | null
  ai_baseline?: RevisionBaseline | null
}
