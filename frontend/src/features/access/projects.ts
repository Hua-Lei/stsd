import type { LibraryData } from '../../types/library'
import type {
  Account,
  ProjectVersion,
  ProjectWorkspace,
} from '../../types/platform'
import {
  addProjectVersion,
  createProject,
  getProjectVersion,
  listProjectVersions,
  listUserProjects,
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

function versionFromBackend(
  view: ProjectVersionView,
  projectName: string,
): ProjectVersion {
  const requirements = view.docs
    .filter((doc) => doc.kind === 'requirements')
    .map((doc, index) => ({
      id: crypto.randomUUID(),
      name: documentName(
        doc.kind,
        doc.text,
        projectName,
        view.proj_ver,
        index,
      ),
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

function fallbackVersion(projectName: string, createdAt: string): ProjectVersion {
  return {
    id: 'v0.1',
    createdAt,
    requirements: [],
    openapi: openapiDocument('', projectName, 'v0.1'),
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
  existing?: ProjectWorkspace,
): ProjectWorkspace {
  const projectName = view.name
  const mapped = versions.length
    ? versions.map((version) => versionFromBackend(version, projectName))
    : existing?.versions.length
      ? existing.versions
      : [fallbackVersion(projectName, localTime(view.created_at))]
  const library = existing?.library
    ? {
        ...existing.library,
        project: {
          ...existing.library.project,
          id: view.project_id,
          name: projectName,
          initial: projectName.slice(0, 1),
          versions: mapped.map((version) => ({
            value: version.id,
            label: version.id,
          })),
        },
      }
    : emptyLibrary(view.project_id, projectName, mapped)
  return {
    id: view.project_id,
    name: projectName,
    baseUrl: String(view.web_config.base_url ?? ''),
    webConfig: { ...view.web_config },
    createdAt: localTime(view.created_at),
    ownerId: existing?.ownerId ?? account.id,
    members: existing?.members.length ? existing.members : [account],
    versions: mapped,
    library,
    runs: existing?.runs ?? [],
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

async function loadProject(
  view: ProjectView,
  account: Account,
  existing?: ProjectWorkspace,
): Promise<ProjectWorkspace> {
  const versionIds = await listProjectVersions(view.project_id)
  const versions = await Promise.all(
    versionIds.map((version) =>
      getProjectVersion(view.project_id, version),
    ),
  )
  return projectFromBackend(view, versions, account, existing)
}

export async function loadBackendProjects(
  account: Account,
  existingProjects: ProjectWorkspace[],
): Promise<ProjectWorkspace[]> {
  const views = await listUserProjects(account.id)
  return Promise.all(
    views.map((view) =>
      loadProject(
        view,
        account,
        existingProjects.find((project) => project.id === view.project_id),
      ).catch(() =>
        projectFromBackend(
          view,
          [],
          account,
          existingProjects.find((project) => project.id === view.project_id),
        ),
      ),
    ),
  )
}

export async function createBackendProject(
  name: string,
  baseUrl: string,
  account: Account,
): Promise<ProjectWorkspace> {
  const view = await createProject(
    name,
    { base_url: baseUrl },
    account.id,
  )
  try {
    const version = await addProjectVersion(
      view.project_id,
      'v0.1',
      [],
      account.id,
    )
    return projectFromBackend(view, [version], account)
  } catch {
    return projectFromBackend(view, [], account)
  }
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
  return addProjectVersion(
    project.id,
    version,
    backendDocuments(source),
    actorId,
  )
}
