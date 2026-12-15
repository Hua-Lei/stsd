export type RevisionStatus = 'draft' | 'frozen'
export type RunStatus = 'idle' | 'passed' | 'failed' | 'running'
export type JsonObject = Record<string, unknown>
export interface TreeNode {
  id: string
  name: string
  children?: TreeNode[]
}
export interface Revision {
  version: number
  status: RevisionStatus
  at: string
  summary: string
  json: JsonObject
}
export interface WriteUpdate {
  before: string
  after: string
  summary: string
  at: string
}
export interface TestPoint {
  id: string
  name: string
  description: string
  status: RevisionStatus
  revision: number
  method: string
  path: string
  json: JsonObject
  runStatus: RunStatus
  mockOutcome: 'passed' | 'failed'
  unread: boolean
  updatedAt: string
  revisions: Revision[]
  update?: WriteUpdate
}
export interface LocalTask {
  id: string
  name: string
  pointIds: string[]
  status?: 'draft' | 'locked'
  projectVersion?: string
  revision?: number
  createdAt?: string
  /** 后端任务选择的环境配置；草稿阶段可改。 */
  envId?: string | null
  sourceTaskId?: string | null
  sourceRunId?: string | null
  snapshots?: { id: string; name: string; revision: number; json: JsonObject }[]
}
export interface LibraryData {
  schemaVersion: 2
  project: {
    id: string
    name: string
    initial: string
    versions: { value: string; label: string }[]
  }
  tree: TreeNode[]
  testPoints: Record<string, TestPoint>
  tasks: LocalTask[]
}
export type LibrarySetter = React.Dispatch<React.SetStateAction<LibraryData>>
export type CaseAction =
  'run' | 'task' | 'freeze' | 'revise' | 'edit' | 'move' | 'delete' | 'duplicate' | 'export'
