import { request, type RequestOptions } from '../../api/http'
import type { AuthResponse } from './session'

export interface ProjectMemberView {
  project_id: string
  user_id: string
  name: string
  email: string | null
  added_by: string
  added_at: string
}

export interface RemoveProjectMemberResult {
  project_id: string
  user_id: string
  removed: boolean
}

export interface UserView {
  user_id: string
  name: string
  email: string | null
}

export interface ProjectView {
  project_id: string
  name: string
  web_config: Record<string, unknown>
  created_at: string
}

/** 敏感值对外只返回脱敏形态：value 恒为 null，hint 供占位显示。 */
export interface MaskedValue {
  value: null
  is_set: boolean
  hint: string
}

export type AuthProfileKind = 'bearer' | 'api_key' | 'http_login'
export type AuthExtractMode = 'json' | 'cookie'
export type AuthProfileMethod = 'POST' | 'PUT' | 'GET'
export type AuthRegisterMode = 'on_missing' | 'always'

/** 环境角色鉴权视图；敏感值由后端以 MaskedValue 返回。 */
export interface AuthProfileView {
  kind: AuthProfileKind
  header_name: string
  header_prefix: string
  token: MaskedValue
  login_url: string
  method: AuthProfileMethod
  headers: Record<string, string | MaskedValue>
  body: Record<string, unknown>
  extract_mode: AuthExtractMode
  token_path: string
  cookie_name: string
  timeout_seconds: number
  register_url?: string
  register_method?: AuthProfileMethod
  register_headers?: Record<string, string | MaskedValue>
  register_body?: Record<string, unknown>
  register_mode?: AuthRegisterMode
}

/** 角色鉴权提交结构；null 或 MaskedValue 表示保留已有密文。 */
export interface AuthProfileInput {
  kind: AuthProfileKind
  header_name?: string
  header_prefix?: string
  token?: string | null | MaskedValue
  login_url?: string
  method?: AuthProfileMethod
  headers?: Record<string, string | null | MaskedValue>
  body?: Record<string, unknown>
  extract_mode?: AuthExtractMode
  token_path?: string
  cookie_name?: string
  timeout_seconds?: number
  register_url?: string
  register_method?: AuthProfileMethod
  register_headers?: Record<string, string | null | MaskedValue>
  register_body?: Record<string, unknown>
  register_mode?: AuthRegisterMode
}

export interface ProjectEnvironmentView {
  id: string
  name: string
  target_version: string
  base_url: string
  variables: Record<string, string | MaskedValue>
  hooks: Record<string, unknown>
  allow_trial: boolean
  auth_profiles?: Record<string, AuthProfileView>
}

export interface ProjectEnvironmentsView {
  default_env_id: string
  environments: ProjectEnvironmentView[]
}

export interface EnvironmentInput {
  id?: string
  name?: string
  target_version?: string
  base_url?: string
  /** null 或脱敏占位符表示保留旧明文；省略键表示删除该变量。 */
  variables?: Record<string, string | null | MaskedValue>
  hooks?: Record<string, unknown>
  auth_profiles?: Record<string, AuthProfileInput>
  allow_trial?: boolean
  is_default?: boolean | null
}

export interface DeleteProjectResult {
  project_id: string
  deleted: boolean
}

export type DocumentKind = 'requirements' | 'openapi'

export interface DocumentView {
  doc_id: string
  name: string
  kind: DocumentKind
  text: string
}

export interface DocumentSummaryView {
  doc_id: string
  name: string
  kind: DocumentKind
  char_count: number
}

export interface DocumentInput {
  doc_id?: string
  name?: string
  kind: DocumentKind
  text: string
}

export type ScopeItemKind = 'requirement' | 'endpoint' | 'other'

export interface ScopeItemView {
  kind: ScopeItemKind
  ref: string
  title: string
  note: string
}

export interface ExclusionItemView {
  target: string
  reason: string
}

export interface VersionScopeView {
  summary: string
  in_scope: ScopeItemView[]
  exclusions: ExclusionItemView[]
}

export interface ProjectVersionView {
  project_id: string
  proj_ver: string
  docs: DocumentView[]
  created_at: string
  scope?: VersionScopeView
}

export interface CoveredCaseRef {
  testpoint_id: string
  name: string
  revision_ver: number
  proj_ver: string
}

export interface RequirementCoverageItem {
  req_id: string
  title: string
  note: string
  covered: boolean
  frozen_cases: CoveredCaseRef[]
}

export interface VersionCoverageView {
  project_id: string
  proj_ver: string
  covered_count: number
  total_count: number
  coverage_rate: number | null
  items: RequirementCoverageItem[]
  uncovered_req_ids: string[]
  frozen_testpoint_count: number
  exclusion_count: number
}

export function registerUser(
  name: string,
  email: string,
  password: string,
  options: RequestOptions = {},
): Promise<AuthResponse> {
  return request<AuthResponse>('/users', {
    ...options,
    method: 'POST',
    body: { name, email, password },
  })
}

export function loginUser(
  email: string,
  password: string,
  options: RequestOptions = {},
): Promise<AuthResponse> {
  return request<AuthResponse>('/users/login', {
    ...options,
    method: 'POST',
    body: { email, password },
  })
}

export function getCurrentUser(options: RequestOptions = {}): Promise<UserView> {
  return request<UserView>('/auth/me', {
    ...options,
    method: 'GET',
  })
}

function projectPath(projectId: string): string {
  return `/projects/${encodeURIComponent(projectId)}`
}

export function listUserProjects(
  userId: string,
  options: RequestOptions = {},
): Promise<ProjectView[]> {
  return request<ProjectView[]>(`/users/${encodeURIComponent(userId)}/projects`, {
    ...options,
    method: 'GET',
  })
}

export function createProject(
  name: string,
  webConfig: Record<string, unknown>,
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectView> {
  return request<ProjectView>('/projects', {
    ...options,
    method: 'POST',
    actorId,
    body: { name, web_config: webConfig },
  })
}

export function deleteProject(
  projectId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<DeleteProjectResult> {
  return request<DeleteProjectResult>(projectPath(projectId), {
    ...options,
    method: 'DELETE',
    actorId,
  })
}

export function updateProject(
  projectId: string,
  patch: { name?: string; web_config?: Record<string, unknown> },
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectView> {
  return request<ProjectView>(projectPath(projectId), {
    ...options,
    method: 'PATCH',
    actorId,
    body: patch,
  })
}

function environmentsPath(projectId: string): string {
  return `${projectPath(projectId)}/environments`
}

export function listProjectEnvironments(
  projectId: string,
  options: RequestOptions = {},
): Promise<ProjectEnvironmentsView> {
  return request<ProjectEnvironmentsView>(environmentsPath(projectId), {
    ...options,
    method: 'GET',
  })
}

export function addProjectEnvironment(
  projectId: string,
  environment: EnvironmentInput,
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectEnvironmentView> {
  return request<ProjectEnvironmentView>(environmentsPath(projectId), {
    ...options,
    method: 'POST',
    actorId,
    body: environment,
  })
}

export function updateProjectEnvironment(
  projectId: string,
  envId: string,
  environment: EnvironmentInput,
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectEnvironmentView> {
  return request<ProjectEnvironmentView>(
    `${environmentsPath(projectId)}/${encodeURIComponent(envId)}`,
    { ...options, method: 'PUT', actorId, body: environment },
  )
}

export function removeProjectEnvironment(
  projectId: string,
  envId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectEnvironmentsView> {
  return request<ProjectEnvironmentsView>(
    `${environmentsPath(projectId)}/${encodeURIComponent(envId)}`,
    { ...options, method: 'DELETE', actorId },
  )
}

function versionsPath(projectId: string): string {
  return `${projectPath(projectId)}/versions`
}

export function listProjectVersions(
  projectId: string,
  options: RequestOptions = {},
): Promise<string[]> {
  return request<string[]>(versionsPath(projectId), {
    ...options,
    method: 'GET',
  })
}

export function getProjectVersion(
  projectId: string,
  version: string,
  options: RequestOptions = {},
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(`${versionsPath(projectId)}/${encodeURIComponent(version)}`, {
    ...options,
    method: 'GET',
  })
}

export function addProjectVersion(
  projectId: string,
  version: string,
  docs: DocumentInput[],
  actorId: string,
  options: RequestOptions = {},
  scope?: VersionScopeView,
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(versionsPath(projectId), {
    ...options,
    method: 'POST',
    actorId,
    body: scope ? { proj_ver: version, docs, scope } : { proj_ver: version, docs },
  })
}

export function updateProjectVersionScope(
  projectId: string,
  version: string,
  scope: VersionScopeView,
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(
    `${versionsPath(projectId)}/${encodeURIComponent(version)}/scope`,
    {
      ...options,
      method: 'PUT',
      actorId,
      body: scope,
    },
  )
}

export function getProjectVersionCoverage(
  projectId: string,
  version: string,
  options: RequestOptions = {},
): Promise<VersionCoverageView> {
  return request<VersionCoverageView>(
    `${versionsPath(projectId)}/${encodeURIComponent(version)}/coverage`,
    {
      ...options,
      method: 'GET',
    },
  )
}

function versionDocumentsPath(projectId: string, version: string): string {
  return `${versionsPath(projectId)}/${encodeURIComponent(version)}/documents`
}

export function listProjectVersionDocuments(
  projectId: string,
  version: string,
  options: RequestOptions = {},
): Promise<DocumentSummaryView[]> {
  return request<DocumentSummaryView[]>(versionDocumentsPath(projectId, version), {
    ...options,
    method: 'GET',
  })
}

export function addProjectVersionDocument(
  projectId: string,
  version: string,
  document: Omit<DocumentInput, 'doc_id'>,
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(versionDocumentsPath(projectId, version), {
    ...options,
    method: 'POST',
    actorId,
    body: document,
  })
}

export function replaceProjectVersionDocuments(
  projectId: string,
  version: string,
  docs: DocumentInput[],
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(versionDocumentsPath(projectId, version), {
    ...options,
    method: 'PUT',
    actorId,
    body: { docs },
  })
}

export function getProjectVersionDocument(
  projectId: string,
  version: string,
  docId: string,
  options: RequestOptions = {},
): Promise<DocumentView> {
  return request<DocumentView>(
    `${versionDocumentsPath(projectId, version)}/${encodeURIComponent(docId)}`,
    { ...options, method: 'GET' },
  )
}

export function updateProjectVersionDocument(
  projectId: string,
  version: string,
  docId: string,
  patch: { text: string; name?: string },
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(
    `${versionDocumentsPath(projectId, version)}/${encodeURIComponent(docId)}`,
    { ...options, method: 'PUT', actorId, body: patch },
  )
}

export function removeProjectVersionDocument(
  projectId: string,
  version: string,
  docId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(
    `${versionDocumentsPath(projectId, version)}/${encodeURIComponent(docId)}`,
    { ...options, method: 'DELETE', actorId },
  )
}

function membersPath(projectId: string): string {
  return `${projectPath(projectId)}/members`
}

export function listProjectMembers(
  projectId: string,
  options: RequestOptions = {},
): Promise<ProjectMemberView[]> {
  return request<ProjectMemberView[]>(membersPath(projectId), {
    ...options,
    method: 'GET',
  })
}

export function addProjectMember(
  projectId: string,
  userId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectMemberView> {
  return request<ProjectMemberView>(membersPath(projectId), {
    ...options,
    method: 'POST',
    actorId,
    body: { user_id: userId },
  })
}

export function removeProjectMember(
  projectId: string,
  userId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<RemoveProjectMemberResult> {
  return request<RemoveProjectMemberResult>(
    `${membersPath(projectId)}/${encodeURIComponent(userId)}`,
    {
      ...options,
      method: 'DELETE',
      actorId,
    },
  )
}
