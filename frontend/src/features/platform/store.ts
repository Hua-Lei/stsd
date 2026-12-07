import { initialLibrary, isLibrary, LIBRARY_KEY, now } from '../library/workspace'
import projectSeed from '../../mock/projects.json'
import taskSeed from '../../mock/tasks.json'
import promptSeed from '../../mock/assistant.json'
import type { LibraryData, LocalTask } from '../../types/library'
import type { PlatformState, ProjectWorkspace, Notice, PageId } from '../../types/platform'
export const PLATFORM_KEY = 'stsd.platform.v1'
export function frozenSnapshot(library: LibraryData, id: string) {
  const point = library.testPoints[id]
  if (!point) return undefined
  const rev = point.revisions.find((r) => r.status === 'frozen')
  if (!rev) return undefined
  return { id, name: point.name, revision: rev.version, json: structuredClone(rev.json) }
}
export function normalizeTasks(library: LibraryData): LibraryData {
  return {
    ...library,
    tasks: library.tasks.map((task) => ({
      ...task,
      status: task.status ?? 'draft',
      projectVersion: task.projectVersion ?? 'v1.2',
      revision: task.revision ?? 0,
      createdAt: task.createdAt ?? now(),
      snapshots: task.pointIds.flatMap((id) => {
        const existing = task.snapshots?.find((s) => s.id === id)
        const item = existing ?? frozenSnapshot(library, id)
        return item ? [item] : []
      }),
    })),
  }
}
export function makeDemoProject(existing?: LibraryData): ProjectWorkspace {
  let library = existing ?? initialLibrary()
  if (!existing) library = { ...library, tasks: taskSeed.tasks as LocalTask[] }
  else
    library = {
      ...library,
      tasks: [
        ...library.tasks,
        ...(taskSeed.tasks as LocalTask[]).filter(
          (t) => !library.tasks.some((old) => old.id === t.id),
        ),
      ],
    }
  library = normalizeTasks(library)
  return {
    ...structuredClone(projectSeed),
    id: library.project.id,
    name: library.project.name,
    library,
    runs: structuredClone(taskSeed.runs) as ProjectWorkspace['runs'],
    ownerId: 'guest',
  } as ProjectWorkspace
}
export function emptyProject(name: string, baseUrl: string): ProjectWorkspace {
  const id = crypto.randomUUID(),
    createdAt = now(),
    firstVersion = {
      id: 'v0.1',
      createdAt,
      requirements: [],
      openapi: { openapi: '3.0.3', info: { title: name, version: '0.1' }, paths: {} },
    }
  return {
    id,
    name,
    baseUrl,
    createdAt,
    ownerId: 'guest',
    members: [],
    versions: [firstVersion],
    runs: [],
    library: {
      schemaVersion: 2,
      project: {
        id,
        name,
        initial: name.slice(0, 1),
        versions: [{ value: 'v0.1', label: 'v0.1' }],
      },
      tree: [{ id: 'root-cases', name: '全部用例', children: [] }],
      testPoints: {},
      tasks: [],
    },
  }
}
export function initialPlatform(): PlatformState {
  let projects: ProjectWorkspace[] = []
  try {
    const raw = localStorage.getItem(LIBRARY_KEY)
    if (raw) {
      const value: unknown = JSON.parse(raw)
      if (isLibrary(value)) projects = [makeDemoProject(value)]
    }
  } catch {
    /* 旧原型数据无法读取时从空工作区开始。 */
  }
  return {
    schemaVersion: 1,
    projects,
    activeProjectId: projects[0]?.id ?? '',
    account: null,
    notifications: [],
    preferences: {
      navWidth: 184,
      notifyTasks: true,
      notifyAI: true,
      notifyUpdates: true,
      modelName: '',
      modelUrl: '',
      promptTemplates: structuredClone(promptSeed.presets),
    },
  }
}
export function isPlatform(value: unknown): value is PlatformState {
  if (!value || typeof value !== 'object') return false
  const p = value as Partial<PlatformState>
  return (
    p.schemaVersion === 1 &&
    Array.isArray(p.projects) &&
    p.projects.every(
      (project) =>
        typeof project.id === 'string' &&
        Array.isArray(project.versions) &&
        Array.isArray(project.runs) &&
        isLibrary(project.library),
    ) &&
    typeof p.activeProjectId === 'string' &&
    Array.isArray(p.notifications) &&
    !!p.preferences &&
    Array.isArray(p.preferences.promptTemplates)
  )
}
export function notification(
  title: string,
  detail: string,
  page: PageId,
  projectId?: string,
  targetId?: string,
): Notice {
  return {
    id: crypto.randomUUID(),
    title,
    detail,
    page,
    projectId,
    targetId,
    createdAt: now(),
    read: false,
    kind: 'success',
  }
}
