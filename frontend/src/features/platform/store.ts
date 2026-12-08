import { initialLibrary, isLibrary, LIBRARY_KEY, now } from '../library/workspace'
import projectSeed from '../../mock/projects.json'
import taskSeed from '../../mock/tasks.json'
import promptSeed from '../../mock/assistant.json'
import type { LibraryData, LocalTask } from '../../types/library'
import type {
  Account,
  Notice,
  PageId,
  PlatformState,
  Preferences,
  ProjectWorkspace,
} from '../../types/platform'
export const PLATFORM_KEY = 'stsd.platform.v1'
export const DEMO_PROJECT_ID = 'demo-project'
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
    source: 'demo',
    library,
    runs: structuredClone(taskSeed.runs) as ProjectWorkspace['runs'],
    ownerId: 'guest',
  } as ProjectWorkspace
}
function defaultPreferences(): Preferences {
  return {
    navWidth: 184,
    notifyTasks: true,
    notifyAI: true,
    notifyUpdates: true,
    modelName: '',
    modelUrl: '',
    promptTemplates: structuredClone(promptSeed.presets),
  }
}
function legacyDemoProjects(value: unknown): ProjectWorkspace[] {
  if (!value || typeof value !== 'object') return []
  const projects = (value as { projects?: unknown }).projects
  if (!Array.isArray(projects)) return []
  return projects.flatMap((project) =>
    project &&
    typeof project === 'object' &&
    (project as { id?: unknown }).id === DEMO_PROJECT_ID
      ? [{ ...(project as ProjectWorkspace), source: 'demo' as const }]
      : [],
  )
}
function legacyAccount(value: unknown): Account | null {
  if (!value || typeof value !== 'object') return null
  const account = value as Partial<Account>
  return typeof account.id === 'string' &&
    typeof account.name === 'string' &&
    typeof account.email === 'string'
    ? {
        id: account.id,
        name: account.name,
        email: account.email,
        avatar: typeof account.avatar === 'string' ? account.avatar : undefined,
      }
    : null
}
function legacyPreferences(value: unknown): Preferences | null {
  if (!value || typeof value !== 'object') return null
  const preferences = value as Preferences
  return typeof preferences.navWidth === 'number' &&
    typeof preferences.notifyTasks === 'boolean' &&
    typeof preferences.notifyAI === 'boolean' &&
    typeof preferences.notifyUpdates === 'boolean' &&
    Array.isArray(preferences.promptTemplates)
    ? preferences
    : null
}
/** 旧版本只保留示例项目与偏好；账户项目从后端重新读取。 */
export function initialPlatform(): PlatformState {
  try {
    const raw = localStorage.getItem(PLATFORM_KEY)
    if (raw) {
      const value: unknown = JSON.parse(raw)
      if (value && typeof value === 'object') {
        const legacy = value as Partial<PlatformState>
        const projects = legacyDemoProjects(value)
        return {
          schemaVersion: 2,
          projects,
          activeProjectId: projects.some(
            (project) => project.id === legacy.activeProjectId,
          )
            ? legacy.activeProjectId!
            : (projects[0]?.id ?? ''),
          account: legacyAccount(legacy.account),
          notifications: Array.isArray(legacy.notifications)
            ? (legacy.notifications as Notice[])
            : [],
          preferences:
            legacyPreferences(legacy.preferences) ?? defaultPreferences(),
        }
      }
    }
  } catch {
    /* 损坏的旧数据回退到示例库。 */
  }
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
    schemaVersion: 2,
    projects,
    activeProjectId: projects[0]?.id ?? '',
    account: null,
    notifications: [],
    preferences: defaultPreferences(),
  }
}
export function isPlatform(value: unknown): value is PlatformState {
  if (!value || typeof value !== 'object') return false
  const p = value as Partial<PlatformState>
  return (
    p.schemaVersion === 2 &&
    Array.isArray(p.projects) &&
    p.projects.every(
      (project) =>
        (project.source === 'demo' || project.source === 'backend') &&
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
