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

function membersPath(projectId: string): string {
  return `/projects/${encodeURIComponent(projectId)}/members`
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
