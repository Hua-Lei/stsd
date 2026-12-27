import type {
  HttpOutcome,
  HttpPhase,
  OutcomeKind,
  PerformanceMetricsView,
} from '../features/task/types'
import type { JsonObject, LibraryData } from './library'
export type PageId =
  'welcome' | 'start' | 'auth' | 'help' | 'project' | 'library' | 'tasks' | 'ai' | 'settings'
export type CreateKind = 'project' | 'task' | 'case'
/** 示例项目只存在本机；backend 项目只从后端读取，不写入本地存储。 */
export type ProjectSource = 'demo' | 'backend'
export interface Account {
  id: string
  name: string
  email: string
  avatar?: string
}
export interface DocumentAsset {
  id: string
  name: string
  text: string
}
export type VersionDocumentKind = 'requirements' | 'openapi'
export interface VersionDocument {
  docId: string
  name: string
  kind: VersionDocumentKind
  text: string
}
export type ScopeItemKind = 'requirement' | 'endpoint' | 'other'
export interface ScopeItem {
  kind: ScopeItemKind
  ref: string
  title: string
  note: string
}
export interface ExclusionItem {
  target: string
  reason: string
}
export interface VersionScope {
  summary: string
  in_scope: ScopeItem[]
  exclusions: ExclusionItem[]
}
export interface ProjectVersion {
  id: string
  createdAt: string
  requirements: DocumentAsset[]
  openapi: JsonObject
  /** 后端版本的完整文档列表；本地示例项目为空。 */
  documents?: VersionDocument[]
  scope?: VersionScope
}
/** 项目概览当前查看的版本；两个文档面板可单独回看历史版本。 */
export interface ProjectVersionSelection {
  current: string
  requirements: string
  api: string
}
export interface Member {
  id: string
  name: string
  email: string
}
export interface RunItem {
  id: string
  name: string
  revision: number
  status: 'passed' | 'failed' | 'error' | 'not_run'
  duration: number
  output: string
  request: JsonObject
  checks?: RunCheck[]
  traceCount?: number
  outcomeKind?: OutcomeKind
  outcomeReason?: string
  perfMetrics?: PerformanceMetricsView | null
}
export interface RunCheck {
  name: string
  status: 'passed' | 'failed' | 'error' | 'skipped'
  duration: number
  message: string
}
export interface DemoRun {
  id: string
  taskId: string
  taskName: string
  projectVersion: string
  createdAt: string
  status: 'running' | 'done'
  executionStatus?: 'pending' | 'running' | 'done' | 'failed'
  targetBaseUrl?: string
  envName?: string
  targetVersion?: string
  results: RunItem[]
  counts?: {
    total?: number
    passed?: number
    failed?: number
    error?: number
    not_run?: number
  }
  outcomeCounts?: Record<string, number>
  analysis?: string
}

export type { HttpOutcome, HttpPhase, OutcomeKind, PerformanceMetricsView }
export interface ProjectWorkspace {
  id: string
  source: ProjectSource
  name: string
  baseUrl: string
  webConfig?: Record<string, unknown>
  createdAt: string
  ownerId: string
  members: Member[]
  versions: ProjectVersion[]
  library: LibraryData
  runs: DemoRun[]
}
export interface Notice {
  id: string
  title: string
  detail: string
  page: PageId
  projectId?: string
  targetId?: string
  createdAt: string
  read: boolean
  kind: 'success' | 'info' | 'error'
}
export interface Preferences {
  navWidth: number
  notifyTasks: boolean
  notifyAI: boolean
  notifyUpdates: boolean
  promptTemplates: { id: string; name: string; text: string }[]
}
export interface PlatformState {
  schemaVersion: 2
  projects: ProjectWorkspace[]
  activeProjectId: string
  account: Account | null
  notifications: Notice[]
  preferences: Preferences
}
export function isBackendProject(project: ProjectWorkspace): boolean {
  return project.source === 'backend'
}
