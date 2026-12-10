import { request, type RequestOptions } from '../../api/http'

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

export interface DeleteProjectResult {
  project_id: string
  deleted: boolean
}

export interface DocumentView {
  kind: 'requirements' | 'openapi'
  text: string
}

export interface ProjectVersionView {
  project_id: string
  proj_ver: string
  docs: DocumentView[]
  created_at: string
}

const AUTH_ACTOR_ID = 'web-console'

export function registerUser(
  name: string,
  email: string,
  password: string,
  options: RequestOptions = {},
): Promise<UserView> {
  return request<UserView>('/users', {
    ...options,
    method: 'POST',
    actorId: AUTH_ACTOR_ID,
    body: { name, email, password },
  })
}

export function loginUser(
  email: string,
  password: string,
  options: RequestOptions = {},
): Promise<UserView> {
  return request<UserView>('/users/login', {
    ...options,
    method: 'POST',
    body: { email, password },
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
  docs: DocumentView[],
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(versionsPath(projectId), {
    ...options,
    method: 'POST',
    actorId,
    body: { proj_ver: version, docs },
  })
}

function versionDocumentsPath(
  projectId: string,
  version: string,
  kind: DocumentView['kind'],
): string {
  return `${versionsPath(projectId)}/${encodeURIComponent(version)}/documents/${kind}`
}

export function replaceProjectVersionDocuments(
  projectId: string,
  version: string,
  docs: DocumentView[],
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(
    `${versionsPath(projectId)}/${encodeURIComponent(version)}/documents`,
    { ...options, method: 'PUT', actorId, body: { docs } },
  )
}

export function setProjectVersionDocument(
  projectId: string,
  version: string,
  kind: DocumentView['kind'],
  text: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(versionDocumentsPath(projectId, version, kind), {
    ...options,
    method: 'PUT',
    actorId,
    body: { text },
  })
}

export function removeProjectVersionDocument(
  projectId: string,
  version: string,
  kind: DocumentView['kind'],
  actorId: string,
  options: RequestOptions = {},
): Promise<ProjectVersionView> {
  return request<ProjectVersionView>(versionDocumentsPath(projectId, version, kind), {
    ...options,
    method: 'DELETE',
    actorId,
  })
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
