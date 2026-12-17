import type { LibraryData } from '../../types/library'
import type {
  Account,
  ProjectVersion,
  ProjectWorkspace,
  VersionDocument,
  VersionScope,
} from '../../types/platform'
import type { ProjectHooks } from './hooks'
import {
  addProjectVersion,
  addProjectVersionDocument,
  createProject,
  deleteProject,
  getProjectVersion,
  listProjectVersions,
  listUserProjects,
  removeProjectVersionDocument,
  updateProject,
  updateProjectVersionDocument,
  updateProjectVersionScope,
  type DocumentInput,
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

export function versionFromBackend(
  view: ProjectVersionView,
  projectName: string,
): ProjectVersion {
  const documents: VersionDocument[] = view.docs.map((doc, index) => ({
    docId: doc.doc_id,
    name: doc.name || documentName(doc.kind, doc.text, projectName, view.proj_ver, index),
    kind: doc.kind,
    text: doc.text,
  }))
  const requirements = documents
    .filter((doc) => doc.kind === 'requirements')
    .map((doc) => ({ id: doc.docId, name: doc.name, text: doc.text }))
  const apiDoc = documents.find((doc) => doc.kind === 'openapi')
  return {
    id: view.proj_ver,
    createdAt: localTime(view.created_at),
    requirements,
    openapi: apiDoc
      ? openapiDocument(apiDoc.text, projectName, view.proj_ver)
      : openapiDocument('', projectName, view.proj_ver),
    documents,
    scope: view.scope
      ? {
          summary: view.scope.summary ?? '',
          in_scope: (view.scope.in_scope ?? []).map((item) => ({ ...item })),
          exclusions: (view.scope.exclusions ?? []).map((item) => ({ ...item })),
        }
      : undefined,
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

type EnvironmentRecord = Record<string, unknown>

/** 读取 web_config 中的环境列表与默认环境（只读，用于界面展示）。 */
function environmentList(webConfig: Record<string, unknown>): EnvironmentRecord[] {
  const raw = webConfig.environments
  if (!Array.isArray(raw)) return []
  return raw.filter(
    (item): item is EnvironmentRecord => typeof item === 'object' && item !== null && !Array.isArray(item),
  )
}

function defaultEnvironment(webConfig: Record<string, unknown>): EnvironmentRecord | undefined {
  const environments = environmentList(webConfig)
  if (!environments.length) return undefined
  const defaultId = webConfig.default_env_id
  if (typeof defaultId === 'string') {
    const matched = environments.find((env) => env.id === defaultId)
    if (matched) return matched
  }
  return environments[0]
}

function projectFromBackend(
  view: ProjectView,
  versions: ProjectVersionView[],
  account: Account,
): ProjectWorkspace {
  const projectName = view.name
  const mapped = versions.map((version) => versionFromBackend(version, projectName))
  const env = defaultEnvironment(view.web_config)
  return {
    id: view.project_id,
    source: 'backend',
    name: projectName,
    baseUrl: typeof env?.base_url === 'string' ? env.base_url : '',
    webConfig: { ...view.web_config },
    createdAt: localTime(view.created_at),
    ownerId: account.id,
    members: [],
    versions: mapped,
    library: emptyLibrary(view.project_id, projectName, mapped),
    runs: [],
  }
}

export function backendDocuments(version: ProjectVersion): DocumentInput[] {
  if (version.documents?.length)
    return version.documents.map((doc) => ({
      doc_id: doc.docId,
      name: doc.name,
      kind: doc.kind,
      text: doc.text,
    }))
  return [
    ...version.requirements.map((doc) => ({
      kind: 'requirements' as const,
      name: doc.name,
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
  const webConfig = {
    default_env_id: 'default',
    environments: [
      {
        id: 'default',
        name: '默认环境',
        target_version: '',
        base_url: baseUrl,
        variables: {},
        hooks: {},
        allow_trial: true,
      },
    ],
  }
  const view = await createProject(name, webConfig, account.id)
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
  baseUrl: string | undefined,
  actorId: string,
  hooks?: ProjectHooks | null,
): Promise<ProjectWorkspace> {
  const configChanged = baseUrl !== undefined || hooks !== undefined
  const view = configChanged
    ? await updateProject(
        project.id,
        {
          name,
          web_config: buildUpdatedWebConfig(project, baseUrl, hooks),
        },
        actorId,
      )
    : await updateProject(project.id, { name }, actorId)
  const updatedEnv = defaultEnvironment(view.web_config)
  return {
    ...project,
    name: view.name,
    baseUrl:
      typeof updatedEnv?.base_url === 'string'
        ? updatedEnv.base_url
        : (baseUrl ?? project.baseUrl),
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

function buildUpdatedWebConfig(
  project: ProjectWorkspace,
  baseUrl: string | undefined,
  hooks: ProjectHooks | null | undefined,
): Record<string, unknown> {
  const webConfig: Record<string, unknown> = JSON.parse(
    JSON.stringify(project.webConfig ?? { environments: [], default_env_id: '' }),
  ) as Record<string, unknown>
  const environments = environmentList(webConfig)
  if (!environments.length) {
    environments.push({
      id: 'default',
      name: '默认环境',
      target_version: '',
      base_url: baseUrl ?? project.baseUrl,
      variables: {},
      hooks: {},
      allow_trial: true,
    })
    webConfig.default_env_id = 'default'
  } else {
    const env = defaultEnvironment(webConfig) ?? environments[0]
    if (baseUrl !== undefined) env.base_url = baseUrl
    if (hooks !== undefined) {
      if (hooks) env.hooks = hooks
      else delete env.hooks
    }
  }
  webConfig.environments = environments
  return webConfig
}

export async function addBackendProjectVersion(
  project: ProjectWorkspace,
  version: string,
  source: ProjectVersion,
  actorId: string,
): Promise<ProjectVersionView> {
  return addProjectVersion(
    project.id,
    version,
    backendDocuments(source),
    actorId,
    {},
    source.scope,
  )
}

export async function updateBackendVersionScope(
  project: ProjectWorkspace,
  version: string,
  scope: VersionScope,
  actorId: string,
): Promise<ProjectWorkspace> {
  const view = await updateProjectVersionScope(project.id, version, scope, actorId)
  return replaceBackendVersion(project, view)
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

export async function addBackendVersionDocument(
  project: ProjectWorkspace,
  version: string,
  document: { kind: DocumentView['kind']; name: string; text: string },
  actorId: string,
): Promise<ProjectWorkspace> {
  const view = await addProjectVersionDocument(project.id, version, document, actorId)
  return replaceBackendVersion(project, view)
}

export async function updateBackendVersionDocument(
  project: ProjectWorkspace,
  version: string,
  docId: string,
  patch: { text: string; name?: string },
  actorId: string,
): Promise<ProjectWorkspace> {
  const view = await updateProjectVersionDocument(
    project.id,
    version,
    docId,
    patch,
    actorId,
  )
  return replaceBackendVersion(project, view)
}

export async function removeBackendVersionDocument(
  project: ProjectWorkspace,
  version: string,
  docId: string,
  actorId: string,
): Promise<ProjectWorkspace> {
  const view = await removeProjectVersionDocument(project.id, version, docId, actorId)
  return replaceBackendVersion(project, view)
}
