import type { LibraryData } from '../../types/library'
import type { Account, ProjectVersion, ProjectWorkspace } from '../../types/platform'
import {
  addProjectVersion,
  createProject,
  deleteProject,
  getProjectVersion,
  listProjectVersions,
  listUserProjects,
  removeProjectVersionDocument,
  replaceProjectVersionDocuments,
  setProjectVersionDocument,
  updateProject,
  type DocumentView,
  type ProjectVersionView,
  type ProjectView,
} from './api'

function localTime(value: string): string {
  return value.replace('T', ' ').slice(0, 19)
}

function documentName(
  kind: DocumentView['kind'],
  text: string,
  projectName: string,
  version: string,
  index: number,
): string {
  if (kind === 'requirements') {
    const heading = text.match(/^#\s+(.+)$/m)?.[1]?.trim()
    if (heading) return heading
    return `需求文档 ${version}${index ? ` #${index + 1}` : ''}`
  }
  try {
    const parsed = JSON.parse(text) as { info?: { title?: unknown } }
    const title = parsed.info?.title
    if (typeof title === 'string' && title.trim()) return title
  } catch {
    /* 非 JSON 时使用项目名。 */
  }
  return `${projectName} 接口文档 ${version}`
}

function openapiDocument(text: string, projectName: string, version: string) {
  try {
    const parsed: unknown = JSON.parse(text)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed))
      return parsed as Record<string, unknown>
  } catch {
    /* 使用空文档。 */
  }
  return {
    openapi: '3.0.3',
    info: { title: projectName, version: version.replace(/^v/, '') },
    paths: {},
  }
}

function versionFromBackend(view: ProjectVersionView, projectName: string): ProjectVersion {
  const requirements = view.docs
    .filter((doc) => doc.kind === 'requirements')
    .map((doc, index) => ({
      id: crypto.randomUUID(),
      name: documentName(doc.kind, doc.text, projectName, view.proj_ver, index),
      text: doc.text,
    }))
  const apiDoc = view.docs.find((doc) => doc.kind === 'openapi')
  return {
    id: view.proj_ver,
    createdAt: localTime(view.created_at),
    requirements,
    openapi: apiDoc
      ? openapiDocument(apiDoc.text, projectName, view.proj_ver)
      : openapiDocument('', projectName, view.proj_ver),
  }
}

function emptyLibrary(
  projectId: string,
  projectName: string,
  versions: ProjectVersion[],
): LibraryData {
  return {
    schemaVersion: 2,
    project: {
      id: projectId,
      name: projectName,
      initial: projectName.slice(0, 1),
      versions: versions.map((version) => ({
        value: version.id,
        label: version.id,
      })),
    },
    tree: [{ id: 'root-cases', name: '全部用例', children: [] }],
    testPoints: {},
    tasks: [],
  }
}

function projectFromBackend(
  view: ProjectView,
  versions: ProjectVersionView[],
  account: Account,
): ProjectWorkspace {
  const projectName = view.name
  const mapped = versions.map((version) => versionFromBackend(version, projectName))
  return {
    id: view.project_id,
    source: 'backend',
    name: projectName,
    baseUrl: String(view.web_config.base_url ?? ''),
    webConfig: { ...view.web_config },
    createdAt: localTime(view.created_at),
    ownerId: account.id,
    members: [],
    versions: mapped,
    library: emptyLibrary(view.project_id, projectName, mapped),
    runs: [],
  }
}

export function backendDocuments(version: ProjectVersion): DocumentView[] {
  return [
    ...version.requirements.map((doc) => ({
      kind: 'requirements' as const,
      text: doc.text,
    })),
    {
      kind: 'openapi' as const,
      text: JSON.stringify(version.openapi),
    },
  ]
}

async function loadProject(view: ProjectView, account: Account): Promise<ProjectWorkspace> {
  const versionIds = await listProjectVersions(view.project_id)
  // 后端按创建时间升序返回；界面统一按最新版本在前排列。
  const versions = await Promise.all(
    [...versionIds].reverse().map((version) => getProjectVersion(view.project_id, version)),
  )
  return projectFromBackend(view, versions, account)
}

export async function loadBackendProjects(account: Account): Promise<ProjectWorkspace[]> {
  const views = await listUserProjects(account.id)
  return Promise.all(views.map((view) => loadProject(view, account)))
}

export async function createBackendProject(
  name: string,
  baseUrl: string,
  account: Account,
): Promise<ProjectWorkspace> {
  const view = await createProject(name, { base_url: baseUrl }, account.id)
  // 版本必须在创建时提供文档，所以这里不再自动创建空版本；
  // 首个版本由用户在项目页通过“新建版本”显式创建。
  return projectFromBackend(view, [], account)
}

export async function deleteBackendProject(projectId: string, actorId: string): Promise<void> {
  await deleteProject(projectId, actorId)
}

export async function updateBackendProject(
  project: ProjectWorkspace,
  name: string,
  baseUrl: string,
  actorId: string,
): Promise<ProjectWorkspace> {
  const view = await updateProject(
    project.id,
    {
      name,
      web_config: { ...project.webConfig, base_url: baseUrl },
    },
    actorId,
  )
  return {
    ...project,
    name: view.name,
    baseUrl: String(view.web_config.base_url ?? baseUrl),
    webConfig: { ...view.web_config },
    library: {
      ...project.library,
      project: {
        ...project.library.project,
        name: view.name,
        initial: view.name.slice(0, 1),
      },
    },
  }
}

export async function addBackendProjectVersion(
  project: ProjectWorkspace,
  version: string,
  source: ProjectVersion,
  actorId: string,
): Promise<ProjectVersionView> {
  return addProjectVersion(project.id, version, backendDocuments(source), actorId)
}

function replaceBackendVersion(
  project: ProjectWorkspace,
  view: ProjectVersionView,
): ProjectWorkspace {
  const version = versionFromBackend(view, project.name)
  return {
    ...project,
    versions: project.versions.map((entry) => (entry.id === version.id ? version : entry)),
  }
}

export async function setBackendVersionDocument(
  project: ProjectWorkspace,
  version: string,
  kind: DocumentView['kind'],
  text: string,
  actorId: string,
): Promise<ProjectWorkspace> {
  const view = await setProjectVersionDocument(project.id, version, kind, text, actorId)
  return replaceBackendVersion(project, view)
}

export async function replaceBackendVersionDocuments(
  project: ProjectWorkspace,
  version: string,
  docs: DocumentView[],
  actorId: string,
): Promise<ProjectWorkspace> {
  const view = await replaceProjectVersionDocuments(project.id, version, docs, actorId)
  return replaceBackendVersion(project, view)
}

export async function removeBackendVersionDocument(
  project: ProjectWorkspace,
  version: string,
  kind: DocumentView['kind'],
  actorId: string,
): Promise<ProjectWorkspace> {
  const view = await removeProjectVersionDocument(project.id, version, kind, actorId)
  return replaceBackendVersion(project, view)
}
