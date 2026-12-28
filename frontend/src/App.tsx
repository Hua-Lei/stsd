import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Alert, App as AntApp, Button, Empty, Modal, Popover, Spin } from 'antd'
import { CheckOutlined, HistoryOutlined } from '@ant-design/icons'
import AppLayout from './components/AppLayout'
import TopBar from './components/TopBar'
import Sidebar from './components/Sidebar'
import Assistant from './components/Assistant'
import CreationModal from './components/CreationModal'
import type { CreationValues } from './components/CreationModal'
import LibraryPage from './pages/LibraryPage'
import BackendLibraryPage from './pages/BackendLibraryPage'
import ProjectPage from './pages/ProjectPage'
import TasksPage from './pages/TasksPage'
import AIPage from './pages/AIPage'
import HelpPage from './pages/HelpPage'
import SettingsPage from './pages/SettingsPage'
import { AuthPage, StartPage, WelcomePage } from './pages/LandingPages'
import { useLocalStorage } from './hooks/useLocalStorage'
import { useNavigation } from './hooks/useNavigation'
import {
  createBackendProject,
  deleteBackendProject,
  loadBackendProjects,
} from './features/access/projects'
import { getCurrentUser } from './features/access/api'
import {
  accountFromAuthUser,
  clearAuthSession,
  getAccessToken,
  readAuthSession,
  saveAuthSession,
  setUnauthorizedHandler,
} from './features/access/session'
import {
  DEMO_PROJECT_ID,
  frozenSnapshot,
  initialPlatform,
  isPlatform,
  makeDemoProject,
  normalizeTasks,
  notification,
  PLATFORM_KEY,
} from './features/platform/store'
import { createPoint, LIBRARY_KEY, now } from './features/library/workspace'
import { insertNode } from './features/library/tree'
import {
  addTaskItems,
  createTask,
  getRun,
  lockTask,
  removeTaskItems,
  renameTask,
  setTaskEnvironment,
} from './features/task/api'
import {
  loadProjectRunsByProject,
  loadProjectTasks,
  startTaskAndWait,
  toDemoRun,
} from './features/task/sync'
import type { TaskLoadState } from './features/task/types'
import type { AssistantMode } from './types/assistant'
import type { SessionView } from './features/agent/types'
import type { LibrarySetter, LocalTask } from './types/library'
import type {
  Account,
  CreateKind,
  DemoRun,
  Notice,
  PageId,
  PlatformState,
  ProjectVersionSelection,
  ProjectWorkspace,
  RunItem,
} from './types/platform'
import { isBackendProject } from './types/platform'

const workPages: PageId[] = ['project', 'library', 'tasks', 'ai', 'settings']

function projectVisibleTo(account: Account | null, project: ProjectWorkspace): boolean {
  return account ? isBackendProject(project) : project.source === 'demo'
}
function resolvePage(route: PageId, signedIn: boolean, hasProject: boolean): PageId {
  if (signedIn && route === 'start') return 'project'
  if (!signedIn && !hasProject && workPages.includes(route)) return 'start'
  return route
}
function serializePlatform(value: PlatformState) {
  const projects = value.projects.filter((project) => project.source === 'demo')
  return {
    ...value,
    projects,
    activeProjectId: projects.some((project) => project.id === value.activeProjectId)
      ? value.activeProjectId
      : (projects[0]?.id ?? ''),
  }
}

export default function App() {
  const { message, modal } = AntApp.useApp(),
    [state, setState, storageError] = useLocalStorage(
      PLATFORM_KEY,
      () => {
        const platform = initialPlatform()
        const session = readAuthSession()
        return {
          ...platform,
          account: session ? accountFromAuthUser(session.user) : null,
        }
      },
      isPlatform,
      serializePlatform,
    ),
    [route, navigate] = useNavigation(),
    [createKind, setCreateKind] = useState<CreateKind | null>(null),
    [createLibraryCase, setCreateLibraryCase] = useState(false),
    [notifications, setNotifications] = useState(false),
    [activeId, setActiveId] = useState(''),
    [query, setQuery] = useState(''),
    [mode, setMode] = useState<AssistantMode>('minimized'),
    [updateId, setUpdateId] = useState<string | null>(null),
    [targetId, setTargetId] = useState(''),
    [mountedAiKey, setMountedAiKey] = useState(''),
    [versionSelections, setVersionSelections] = useState<Record<string, ProjectVersionSelection>>(
      {},
    )
  const live = useRef(state),
    expandedNavigationWidth = useRef(
      state.preferences.navWidth >= 120 ? state.preferences.navWidth : 184,
    ),
    timers = useRef<ReturnType<typeof setTimeout>[]>([]),
    [projectsLoad, setProjectsLoad] = useState<TaskLoadState>(() =>
      state.account ? { status: 'loading' } : { status: 'ready' },
    ),
    [authChecked, setAuthChecked] = useState(false),
    [projectsReload, setProjectsReload] = useState(0),
    [taskLoad, setTaskLoad] = useState<TaskLoadState>({ status: 'ready' }),
    [runsError, setRunsError] = useState(''),
    [taskReload, setTaskReload] = useState(0)
  useLayoutEffect(() => {
    live.current = state
  }, [state])
  useEffect(() => () => timers.current.forEach(clearTimeout), [])
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setState((s) => ({ ...s, account: null }))
      void message.warning('登录状态已失效，请重新登录')
      navigate('auth')
    })
    return () => setUnauthorizedHandler(null)
  }, [message, navigate, setState])
  useEffect(() => {
    let cancelled = false
    const token = getAccessToken()
    if (!token) {
      clearAuthSession()
      setAuthChecked(true)
      return () => {
        cancelled = true
      }
    }
    const session = readAuthSession()
    void getCurrentUser()
      .then((user) => {
        if (cancelled) return
        saveAuthSession({
          access_token: token,
          token_type: session?.token_type,
          expires_in: session?.expires_in,
          user_id: user.user_id,
          name: user.name,
          email: user.email,
        })
        setState((s) => ({
          ...s,
          account: accountFromAuthUser(user),
        }))
        setAuthChecked(true)
      })
      .catch(() => {
        if (cancelled) return
        setAuthChecked(true)
      })
    return () => {
      cancelled = true
    }
  }, [setState])

  const visibleProjects = state.projects.filter((p) => projectVisibleTo(state.account, p)),
    project = state.projects.find(
      (p) => p.id === state.activeProjectId && projectVisibleTo(state.account, p),
    ),
    page = resolvePage(route, !!state.account, !!project),
    backendLibrary = page === 'library' && !!project && isBackendProject(project),
    workspace = workPages.includes(page),
    assistantDockable = workspace && page !== 'ai' && !backendLibrary,
    navigationWidth = state.preferences.navWidth < 120 ? 72 : state.preferences.navWidth,
    library = project?.library,
    point = library?.testPoints[activeId] ?? Object.values(library?.testPoints ?? {})[0],
    updatePoint = updateId ? library?.testPoints[updateId] : undefined
  useEffect(() => {
    if (!library || project?.source !== 'demo') return
    try {
      localStorage.setItem(LIBRARY_KEY, JSON.stringify(library))
    } catch {
      /* 主存储提示由 useLocalStorage 统一提供。 */
    }
  }, [library, project?.source])
  useEffect(() => {
    setState((s) => ({
      ...s,
      projects: s.projects.map((p) => ({
        ...p,
        library: {
          ...p.library,
          testPoints: Object.fromEntries(
            Object.entries(p.library.testPoints).map(([id, point]) => [
              id,
              point.runStatus === 'running' ? { ...point, runStatus: 'idle' } : point,
            ]),
          ),
        },
        runs: p.runs.map((r) =>
          r.status === 'running'
            ? {
                ...r,
                status: 'done',
                results: r.results.map((item) => ({
                  ...item,
                  status: 'not_run',
                  output: '页面关闭后模拟执行中断，请重新运行。',
                })),
              }
            : r,
        ),
      })),
    }))
  }, [setState])
  const setLibrary: LibrarySetter = useCallback(
    (update) => {
      setState((s) => ({
        ...s,
        projects: s.projects.map((p) =>
          p.id === project?.id
            ? {
                ...p,
                library: normalizeTasks(typeof update === 'function' ? update(p.library) : update),
              }
            : p,
        ),
      }))
    },
    [setState, project?.id],
  )
  const taskProjectId = page === 'tasks' ? project?.id : undefined,
    taskBackend = !!project && isBackendProject(project)
  useEffect(() => {
    if (!taskProjectId || !taskBackend) {
      // oxlint-disable-next-line react/set-state-in-effect
      setTaskLoad({ status: 'ready' })
      setRunsError('')
      return
    }
    let cancelled = false
    setTaskLoad({ status: 'loading' })
    setRunsError('')
    setLibrary((current) => ({ ...current, tasks: [] }))
    setState((current) => ({
      ...current,
      projects: current.projects.map((item) =>
        item.id === taskProjectId ? { ...item, runs: [] } : item,
      ),
    }))
    void loadProjectTasks(taskProjectId).then(
      (tasks) => {
        if (cancelled) return
        setLibrary((current) => ({ ...current, tasks }))
        setTaskLoad({ status: 'ready' })
      },
      (error: unknown) => {
        if (cancelled) return
        setTaskLoad({
          status: 'error',
          message: error instanceof Error ? error.message : '任务加载失败',
        })
      },
    )
    void loadProjectRunsByProject(taskProjectId).then(
      (runs) => {
        if (cancelled) return
        setState((current) => ({
          ...current,
          projects: current.projects.map((item) =>
            item.id === taskProjectId ? { ...item, runs } : item,
          ),
        }))
      },
      (error: unknown) => {
        if (cancelled) return
        setRunsError(error instanceof Error ? error.message : '执行记录加载失败')
      },
    )
    return () => {
      cancelled = true
    }
  }, [taskProjectId, taskBackend, taskReload, setLibrary, setState])
  const accountProjectsOwner = useRef<string | null>(null)
  useEffect(() => {
    if (!authChecked) return
    const account = state.account
    if (!account?.id) {
      accountProjectsOwner.current = null
      // oxlint-disable-next-line react/set-state-in-effect
      setProjectsLoad({ status: 'ready' })
      setState((current) => {
        if (!current.projects.some((item) => isBackendProject(item))) return current
        const demo = current.projects.filter((item) => item.source === 'demo')
        return {
          ...current,
          projects: demo,
          activeProjectId: demo.some((item) => item.id === current.activeProjectId)
            ? current.activeProjectId
            : (demo[0]?.id ?? ''),
        }
      })
      return
    }
    let cancelled = false
    const switched = accountProjectsOwner.current !== account.id
    accountProjectsOwner.current = account.id
    setProjectsLoad({ status: 'loading' })
    if (switched)
      setState((current) => {
        const demo = current.projects.filter((item) => item.source === 'demo')
        return {
          ...current,
          projects: demo,
          activeProjectId: demo.some((item) => item.id === current.activeProjectId)
            ? current.activeProjectId
            : '',
        }
      })
    void loadBackendProjects(account)
      .then((loaded) => {
        if (cancelled) return
        setState((current) => {
          const demo = current.projects.filter((item) => item.source === 'demo')
          return {
            ...current,
            projects: [...demo, ...loaded],
            activeProjectId: loaded.some((item) => item.id === current.activeProjectId)
              ? current.activeProjectId
              : (loaded[0]?.id ?? ''),
          }
        })
        setProjectsLoad({ status: 'ready' })
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setState((current) => {
          const demo = current.projects.filter((item) => item.source === 'demo')
          return {
            ...current,
            projects: demo,
            activeProjectId: demo.some((item) => item.id === current.activeProjectId)
              ? current.activeProjectId
              : (demo[0]?.id ?? ''),
          }
        })
        setProjectsLoad({
          status: 'error',
          message: error instanceof Error ? error.message : '项目加载失败',
        })
      })
    return () => {
      cancelled = true
    }
  }, [state.account, projectsReload, setState, authChecked])
  function changeProject(next: ProjectWorkspace) {
    setState((s) => ({ ...s, projects: s.projects.map((p) => (p.id === next.id ? next : p)) }))
  }
  async function deleteProject(target: ProjectWorkspace) {
    if (isBackendProject(target)) {
      await deleteBackendProject(target.id, state.account?.id || 'web-console')
    }
    setState((s) => {
      const projects = s.projects.filter((item) => item.id !== target.id)
      return {
        ...s,
        projects,
        notifications: s.notifications.filter((notice) => notice.projectId !== target.id),
        activeProjectId: s.activeProjectId === target.id ? '' : s.activeProjectId,
      }
    })
    setVersionSelections((current) => {
      const next = { ...current }
      delete next[target.id]
      return next
    })
    setActiveId('')
    setQuery('')
    setTargetId('')
    setMode('minimized')
    go('project')
    success('项目已删除', target.name, 'project')
  }
  async function renameProjectTask(taskId: string, title: string) {
    if (!project) return
    if (!isBackendProject(project)) {
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) => (task.id === taskId ? { ...task, name: title } : task)),
      }))
      return
    }
    try {
      const result = await renameTask(project.id, taskId, title)
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) =>
          task.id === taskId
            ? { ...task, name: result.title ?? title, revision: result.rev }
            : task,
        ),
      }))
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '任务改名失败')
    }
  }
  async function lockProjectTask(taskId: string) {
    if (!project) return
    if (!isBackendProject(project)) {
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) =>
          task.id === taskId ? { ...task, status: 'locked' } : task,
        ),
      }))
      return
    }
    try {
      const result = await lockTask(project.id, taskId)
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) =>
          task.id === taskId
            ? {
                ...task,
                status: result.status === 'LOCKED' ? 'locked' : 'draft',
              }
            : task,
        ),
      }))
      void message.success('任务已锁定')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '任务锁定失败')
    }
  }
  async function setProjectTaskEnvironment(taskId: string, envId: string | null) {
    if (!project || !isBackendProject(project)) return
    try {
      const result = await setTaskEnvironment(project.id, taskId, envId)
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) =>
          task.id === taskId ? { ...task, envId: result.env_id, revision: result.rev } : task,
        ),
      }))
      void message.success('任务环境已更新')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '任务环境更新失败')
    }
  }
  async function addProjectTaskItems(
    taskId: string,
    testpointIds: string[],
    pinVersions?: Record<string, number>,
  ) {
    if (!project) return
    if (!isBackendProject(project)) {
      const snapshots = testpointIds.flatMap((id) => {
        const snapshot = frozenSnapshot(project.library, id)
        return snapshot ? [snapshot] : []
      })
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) =>
          task.id === taskId
            ? {
                ...task,
                pointIds: [...task.pointIds, ...snapshots.map((item) => item.id)],
                snapshots: [...(task.snapshots ?? []), ...snapshots],
              }
            : task,
        ),
      }))
      return
    }
    try {
      const result = await addTaskItems(project.id, taskId, testpointIds, pinVersions)
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) =>
          task.id === taskId
            ? {
                ...task,
                revision: result.rev,
                pointIds: [
                  ...new Set([...task.pointIds, ...result.added.map((item) => item.testpoint_id)]),
                ],
                snapshots: [
                  ...(task.snapshots ?? []).filter(
                    (item) => !result.added.some((added) => added.testpoint_id === item.id),
                  ),
                  ...result.added.map((item) => ({
                    id: item.testpoint_id,
                    name: item.name || item.testpoint_id,
                    revision: item.revision_ver,
                    json: {},
                  })),
                ],
              }
            : task,
        ),
      }))
      if (result.rejected.length) {
        void message.warning(`有 ${result.rejected.length} 个用例未加入：需要先冻结修订`)
      }
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '加入任务失败')
    }
  }
  function addLocalTask(id: string, name: string, version: string) {
    setLibrary((current) => ({
      ...current,
      tasks: [
        ...current.tasks,
        {
          id,
          name,
          projectVersion: version,
          status: 'draft',
          revision: 0,
          createdAt: now(),
          pointIds: [],
          snapshots: [],
        },
      ],
    }))
  }
  async function removeProjectTaskItems(taskId: string, testpointIds: string[]) {
    if (!project) return
    if (!isBackendProject(project)) {
      const removed = new Set(testpointIds)
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) =>
          task.id === taskId
            ? {
                ...task,
                pointIds: task.pointIds.filter((id) => !removed.has(id)),
                snapshots: task.snapshots?.filter((item) => !removed.has(item.id)),
              }
            : task,
        ),
      }))
      return
    }
    try {
      const result = await removeTaskItems(project.id, taskId, testpointIds)
      const removed = new Set(result.removed)
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) =>
          task.id === taskId
            ? {
                ...task,
                revision: result.rev,
                pointIds: task.pointIds.filter((id) => !removed.has(id)),
                snapshots: task.snapshots?.filter((item) => !removed.has(item.id)),
              }
            : task,
        ),
      }))
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '移除用例失败')
    }
  }
  function go(next: PageId) {
    if (next !== 'library') setCreateLibraryCase(false)
    setTargetId('')
    navigate(next)
  }
  function selectProject(id: string) {
    const target = state.projects.find((item) => item.id === id)
    if (!target || !projectVisibleTo(state.account, target)) return
    setCreateLibraryCase(false)
    setState((s) => ({ ...s, activeProjectId: id }))
    setActiveId('')
    setQuery('')
    setTargetId('')
    setMode('minimized')
  }
  function resizeNavigation(width: number) {
    const next = width < 120 ? 72 : Math.min(300, width)
    if (next >= 120) expandedNavigationWidth.current = next
    setState((s) => ({ ...s, preferences: { ...s.preferences, navWidth: next } }))
  }
  function openCreate(kind: CreateKind) {
    if (kind === 'project' && !state.account) {
      void message.info('登录后才能创建项目')
      go('auth')
      return
    }
    if (kind !== 'project' && !project) {
      void message.info(state.account ? '请先选择或新建项目' : '先使用示例项目，或创建自己的项目')
      go(state.account ? 'project' : 'start')
      return
    }
    if (kind === 'case' && project && isBackendProject(project)) {
      setCreateLibraryCase(true)
      go('library')
      return
    }
    if (kind === 'task' && project && !project.versions.length) {
      void message.warning('请先在项目中创建版本，再创建任务')
      go('project')
      return
    }
    setCreateKind(kind)
  }
  function success(
    title: string,
    detail: string,
    destination: PageId,
    projectId?: string,
    target?: string,
  ) {
    const notice = notification(title, detail, destination, projectId, target)
    setState((s) => ({ ...s, notifications: [notice, ...s.notifications] }))
    modal.success({
      okText: '确定',
      title,
      content: `${detail} 点击确定继续；点击弹窗外部关闭后，可在通知中心查看。`,
      maskClosable: true,
      onOk: () =>
        setState((s) => ({
          ...s,
          notifications: s.notifications.map((n) =>
            n.id === notice.id ? { ...n, read: true } : n,
          ),
        })),
    })
  }
  function create(values: CreationValues) {
    const name = values.name.trim()
    if (!name) return
    if (createKind === 'project') {
      const account = state.account
      if (!account) {
        setCreateKind(null)
        go('auth')
        return
      }
      void (async () => {
        try {
          const next = await createBackendProject(name, account)
          setState((s) => ({
            ...s,
            projects: [...s.projects, next],
            activeProjectId: next.id,
          }))
          setActiveId('')
          setCreateKind(null)
          go('project')
          success('项目已创建', name, 'project', next.id)
        } catch (error) {
          void message.error(error instanceof Error ? error.message : '项目创建失败')
        }
      })()
      return
    }
    if (project && createKind === 'task') {
      const version = values.version ?? project.versions[0]?.id ?? ''
      if (!version) {
        void message.error('请先在项目中创建版本')
        return
      }
      if (!isBackendProject(project)) {
        const id = crypto.randomUUID()
        addLocalTask(id, name, version)
        setTargetId(id)
        setCreateKind(null)
        navigate('tasks')
        success('任务已创建', `${name}，接下来可以添加冻结用例。`, 'tasks', project.id, id)
        return
      }
      void (async () => {
        try {
          const result = await createTask(project.id, version, name, values.envId)
          addLocalTask(result.task_id, name, version)
          setTargetId(result.task_id)
          navigate('tasks')
          success(
            '任务已创建',
            `${name}，接下来可以添加冻结用例。`,
            'tasks',
            project.id,
            result.task_id,
          )
        } catch (error) {
          void message.error(error instanceof Error ? error.message : '任务创建失败')
        }
      })()
    } else if (project && createKind === 'case') {
      const next = createPoint(name, values.description ?? '')
      setLibrary((current) => ({
        ...current,
        tree: insertNode(current.tree, current.tree[0]?.id ?? '', { id: next.id, name: next.name }),
        testPoints: { ...current.testPoints, [next.id]: next },
      }))
      setActiveId(next.id)
      navigate('library')
      success('用例已创建', name, 'library', project.id, next.id)
    }
    setCreateKind(null)
  }
  function example() {
    if (state.account) {
      void message.info('演示项目仅在游客模式下可用')
      return
    }
    const existing = state.projects.find((p) => p.id === DEMO_PROJECT_ID)
    if (existing) {
      selectProject(existing.id)
      go('project')
      return
    }
    const next = makeDemoProject()
    setState((s) => ({ ...s, projects: [...s.projects, next], activeProjectId: next.id }))
    go('project')
  }
  function login(account: Account) {
    setState((s) => ({ ...s, account, activeProjectId: '' }))
    modal.success({
      okText: '确定',
      title: '登录成功',
      content: '点击确定进入工作空间。',
      onOk: () => go('project'),
    })
  }
  function logout() {
    clearAuthSession()
    setState((s) => ({ ...s, account: null }))
    go('start')
  }
  function showUpdate(id: string) {
    if (!library?.testPoints[id]?.update) {
      void message.info('这个用例没有可查看的写入更新')
      return
    }
    setActiveId(id)
    setUpdateId(id)
  }
  function removePendingRun(projectId: string, runId: string) {
    setState((current) => ({
      ...current,
      projects: current.projects.map((item) =>
        item.id === projectId
          ? { ...item, runs: item.runs.filter((run) => run.id !== runId) }
          : item,
      ),
    }))
  }
  async function loadRunDetail(runId: string) {
    if (!project || !isBackendProject(project)) return
    try {
      const view = await getRun(runId)
      const run = toDemoRun(view)
      setState((current) => ({
        ...current,
        projects: current.projects.map((item) =>
          item.id === project.id
            ? {
                ...item,
                runs: item.runs.map((entry) => (entry.id === runId ? run : entry)),
              }
            : item,
        ),
      }))
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '执行结果加载失败')
    }
  }
  async function runServerTask(project: ProjectWorkspace, task: LocalTask) {
    const knownRunIds = project.runs.filter((run) => run.taskId === task.id).map((run) => run.id)
    const placeholderId = `pending-${Date.now()}`
    const placeholder: DemoRun = {
      id: placeholderId,
      taskId: task.id,
      taskName: task.name,
      projectVersion: task.projectVersion ?? project.versions[0]?.id ?? '',
      createdAt: now(),
      status: 'running',
      executionStatus: 'pending',
      results: [],
      counts: { total: 0, passed: 0, failed: 0, error: 0, not_run: 0 },
    }
    setState((current) => ({
      ...current,
      projects: current.projects.map((item) =>
        item.id === project.id ? { ...item, runs: [placeholder, ...item.runs] } : item,
      ),
    }))
    const hideLoading = message.loading('任务已提交，等待执行结果…', 0)
    try {
      const result = await startTaskAndWait(
        project.id,
        task.id,
        state.account?.id || 'web-console',
        knownRunIds,
        (status) => {
          setState((current) => {
            const target = current.projects.find((item) => item.id === project.id)
            const existing = target?.runs.find((entry) => entry.id === placeholderId)
            if (!target || !existing || existing.executionStatus === status.status) {
              return current
            }
            return {
              ...current,
              projects: current.projects.map((item) =>
                item.id === project.id
                  ? {
                      ...item,
                      runs: item.runs.map((entry) =>
                        entry.id === placeholderId
                          ? { ...entry, executionStatus: status.status }
                          : entry,
                      ),
                    }
                  : item,
              ),
            }
          })
        },
      )
      hideLoading()
      if (!result) {
        removePendingRun(project.id, placeholderId)
        void message.warning('已提交执行，但暂未收到结果，请稍后刷新')
        return
      }
      if (result.status.status === 'failed') {
        removePendingRun(project.id, placeholderId)
        void message.error(`执行失败：${result.status.last_error ?? '未知错误'}`)
        return
      }
      if (!result.run) {
        removePendingRun(project.id, placeholderId)
        void message.warning('执行已结束，但暂未取到结果明细')
        return
      }
      const run = toDemoRun(result.run)
      setState((current) => ({
        ...current,
        projects: current.projects.map((item) =>
          item.id === project.id
            ? {
                ...item,
                runs: [run, ...item.runs.filter((entry) => entry.id !== placeholderId)],
              }
            : item,
        ),
        notifications: current.preferences.notifyTasks
          ? [
              notification(
                '任务执行已完成',
                `${run.taskName} · ${run.counts?.passed ?? 0}/${run.counts?.total ?? run.results.length} 通过`,
                'tasks',
                project.id,
                run.id,
              ),
              ...current.notifications,
            ]
          : current.notifications,
      }))
      setTargetId(run.id)
      void message.success('执行完成，可查看结果明细')
    } catch (error) {
      hideLoading()
      removePendingRun(project.id, placeholderId)
      void message.error(error instanceof Error ? error.message : '任务执行失败')
    }
  }
  function runTask(id: string) {
    const p = live.current.projects.find((p) => p.id === live.current.activeProjectId),
      task = p?.library.tasks.find((t) => t.id === id)
    if (!p || !task || task.status !== 'locked' || !task.snapshots?.length) return
    if (isBackendProject(p)) {
      void runServerTask(p, task)
      return
    }
    const results: RunItem[] = task.snapshots.map((s, i) => ({
        id: s.id,
        name: s.name,
        revision: s.revision,
        status: 'not_run',
        duration: 240 + i * 137,
        output: '等待模拟执行',
        request: structuredClone(s.json),
      })),
      run: DemoRun = {
        id: `run-${Date.now().toString(36)}`,
        taskId: id,
        taskName: task.name,
        projectVersion: task.projectVersion ?? p.versions[0].id,
        createdAt: now(),
        status: 'running',
        results,
      }
    setState((s) => ({
      ...s,
      projects: s.projects.map((item) =>
        item.id === p.id ? { ...item, runs: [run, ...item.runs] } : item,
      ),
    }))
    setTargetId(run.id)
    navigate('tasks')
    const outcomes = results.map(
      (result) => p.library.testPoints[result.id]?.mockOutcome ?? 'passed',
    )
    timers.current.push(
      setTimeout(() => {
        const finished: DemoRun = {
          ...run,
          status: 'done',
          results: results.map((result, i) => ({
            ...result,
            status: outcomes[i],
            output:
              outcomes[i] === 'passed'
                ? 'HTTP 200\n所有模拟断言通过。'
                : 'HTTP 200\n断言失败：预期状态码 204，实际收到 200。',
          })),
        }
        setState((s) => ({
          ...s,
          projects: s.projects.map((item) =>
            item.id === p.id
              ? { ...item, runs: item.runs.map((r) => (r.id === run.id ? finished : r)) }
              : item,
          ),
          notifications: s.preferences.notifyTasks
            ? [
                notification(
                  '任务执行已完成',
                  `${task.name} · ${finished.results.filter((r) => r.status === 'passed').length}/${results.length} 通过`,
                  'tasks',
                  p.id,
                  run.id,
                ),
                ...s.notifications,
              ]
            : s.notifications,
        }))
        void message.success('模拟执行完成，可查看结果明细')
      }, 950),
    )
  }
  const caseNotices: Notice[] = state.preferences.notifyUpdates
    ? visibleProjects.flatMap((p) =>
        Object.values(p.library.testPoints)
          .filter((point) => point.unread && point.update)
          .map((point) => ({
            id: `case:${p.id}:${point.id}`,
            title: `用例写入更新 · ${point.name}`,
            detail: point.update!.summary,
            page: 'library' as const,
            projectId: p.id,
            targetId: point.id,
            createdAt: point.update!.at,
            read: false,
            kind: 'info' as const,
          })),
      )
    : []
  const notices = [
    ...caseNotices,
    ...state.notifications.filter(
      (n) => !n.read && (!n.projectId || visibleProjects.some((p) => p.id === n.projectId)),
    ),
  ].sort((a, b) => b.createdAt.localeCompare(a.createdAt))
  function notifyAgentReply(session: SessionView) {
    setState((s) => {
      if (!s.preferences.notifyAI || s.account?.id !== session.actor_id) return s
      return {
        ...s,
        notifications: [
          notification(
            session.status === 'awaiting_op' ? 'AI 会话有待审批操作' : 'AI 助手有新回复',
            session.title,
            'ai',
            session.project_id,
            session.session_id,
          ),
          ...s.notifications,
        ],
      }
    })
  }
  function readNotice(notice: Notice) {
    if (notice.projectId) selectProject(notice.projectId)
    setNotifications(false)
    if (notice.page === 'library' && notice.targetId) {
      setActiveId(notice.targetId)
      if (notice.id.startsWith('case:')) setUpdateId(notice.targetId)
    }
    setTargetId(notice.targetId ?? '')
    navigate(notice.page)
    if (!notice.id.startsWith('case:'))
      setState((s) => ({
        ...s,
        notifications: s.notifications.map((n) => (n.id === notice.id ? { ...n, read: true } : n)),
      }))
  }
  function clearNotices() {
    setState((s) => ({
      ...s,
      notifications: s.notifications.map((n) => ({ ...n, read: true })),
      projects: s.projects.map((p) => ({
        ...p,
        library: {
          ...p.library,
          testPoints: Object.fromEntries(
            Object.entries(p.library.testPoints).map(([id, point]) => [
              id,
              { ...point, unread: false },
            ]),
          ),
        },
      })),
    }))
  }
  const topbar =
    page === 'welcome' ? null : (
      <TopBar
        account={state.account}
        allowAdd={!['start', 'auth'].includes(page)}
        workspace={
          workspace
            ? {
                collapsed: navigationWidth < 120,
                projects: visibleProjects,
                projectId: project?.id ?? '',
                onProject: selectProject,
                onToggleNavigation: () =>
                  resizeNavigation(navigationWidth < 120 ? expandedNavigationWidth.current : 72),
              }
            : undefined
        }
        unreadCount={notices.length}
        onAdd={openCreate}
        onNotifications={() => setNotifications(true)}
        onHelp={() => go('help')}
        onSettings={() => go('settings')}
        onLogin={() => go('auth')}
      />
    )
  let content
  if (
    state.account &&
    projectsLoad.status !== 'ready' &&
    !project &&
    !['welcome', 'auth', 'help'].includes(page)
  )
    content = (
      <div className="start-page">
        <section className="glass-card project-gate">
          {projectsLoad.status === 'error' ? (
            <>
              <Alert
                type="error"
                showIcon
                title="项目加载失败"
                description={projectsLoad.message}
              />
              <div className="landing-actions">
                <Button type="primary" onClick={() => setProjectsReload((value) => value + 1)}>
                  重试
                </Button>
                <Button onClick={logout}>退出登录</Button>
              </div>
            </>
          ) : (
            <>
              <Spin size="large" />
              <p className="muted">正在读取项目…</p>
            </>
          )}
        </section>
      </div>
    )
  else if (page === 'welcome') content = <WelcomePage onNavigate={go} />
  else if (page === 'start')
    content = (
      <StartPage
        hasProject={!!project}
        guest={!state.account}
        onExample={example}
        onCreate={() => openCreate('project')}
        onContinue={() => go('project')}
      />
    )
  else if (page === 'auth') content = <AuthPage onLogin={login} onNavigate={go} />
  else if (page === 'help')
    content = (
      <HelpPage
        onWelcome={() => go('welcome')}
        onWorkspace={() => go(state.account || project ? 'project' : 'start')}
      />
    )
  else if (!project && page !== 'settings')
    content = (
      <section
        className="glass-card asset-panel project-empty-state"
        style={{ gridColumn: '1 / -1' }}
      >
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="从已有项目中选择一个项目/新建项目"
        >
          <Button type="primary" onClick={() => openCreate('project')}>
            新建项目
          </Button>
        </Empty>
      </section>
    )
  else if (project && page === 'project')
    content = (
      <ProjectPage
        key={project.id}
        project={project}
        onChange={changeProject}
        onCreateProject={() => openCreate('project')}
        onDeleteProject={() => deleteProject(project)}
        actorId={state.account?.id || 'web-console'}
        versionSelection={versionSelections[project.id]}
        onVersionSelection={(selection) =>
          setVersionSelections((current) => ({
            ...current,
            [project.id]: selection,
          }))
        }
      />
    )
  else if (backendLibrary && project)
    content = (
      <BackendLibraryPage
        key={project.id}
        projectId={project.id}
        actorId={state.account?.id || 'web-console'}
        actorName={state.account?.name}
        createCaseOpen={createLibraryCase}
        onCreateCaseClose={() => setCreateLibraryCase(false)}
      />
    )
  else if (project && page === 'library')
    content = (
      <LibraryPage
        key={project.id}
        library={project.library}
        onChange={setLibrary}
        query={query}
        onQueryChange={setQuery}
        activeId={point?.id ?? ''}
        onActivate={setActiveId}
        onUpdate={showUpdate}
      />
    )
  else if (project && page === 'tasks')
    content = (
      <TasksPage
        key={`${project.id}:${targetId}`}
        project={project}
        actorId={state.account?.id || 'web-console'}
        targetId={targetId}
        loadState={taskLoad}
        runsError={runsError}
        onReload={() => setTaskReload((value) => value + 1)}
        onCreate={() => openCreate('task')}
        onRun={runTask}
        onRenameTask={renameProjectTask}
        onLockTask={lockProjectTask}
        onAddItems={addProjectTaskItems}
        onRemoveItems={removeProjectTaskItems}
        onSetTaskEnvironment={setProjectTaskEnvironment}
        onLoadRun={(runId) => void loadRunDetail(runId)}
        onAnalyze={() => {
          void message.info('示例项目暂不支持生成 AI 分析报告。')
        }}
        onCase={(id) => {
          setActiveId(id)
          navigate('library')
        }}
      />
    )
  else if (project && page === 'ai') content = null
  else if (page === 'settings')
    content = (
      <SettingsPage
        account={state.account}
        projectId={project?.source === 'backend' ? project.id : ''}
        actorId={state.account?.id ?? ''}
        preferences={state.preferences}
        onPreferences={(preferences) => setState((s) => ({ ...s, preferences }))}
        onLogin={() => go('auth')}
        onLogout={logout}
      />
    )
  const aiKey = project ? `${project.id}:${state.account?.id ?? ''}` : ''
  if (page === 'ai' && aiKey && mountedAiKey !== aiKey) setMountedAiKey(aiKey)
  return (
    <>
      <AppLayout
        page={page}
        navigationWidth={navigationWidth}
        docked={assistantDockable && mode === 'docked'}
        topbar={topbar}
        sidebar={
          workspace ? (
            <Sidebar
              page={page}
              width={navigationWidth}
              onWidth={resizeNavigation}
              onNavigate={go}
            />
          ) : undefined
        }
        assistant={
          <Assistant
            key={`${project?.id ?? ''}:${state.account?.id ?? ''}`}
            projectId={project?.id}
            projectName={project?.name}
            actorId={state.account?.id ?? ''}
            prompts={state.preferences.promptTemplates}
            onReply={notifyAgentReply}
            allowDock={assistantDockable}
            mode={!assistantDockable && mode === 'docked' ? 'floating' : mode}
            onMode={setMode}
          />
        }
      >
        {content}
        {project && aiKey && (page === 'ai' || mountedAiKey === aiKey) && (
          <AIPage
            key={aiKey}
            active={page === 'ai'}
            project={project}
            preferences={state.preferences}
            actorId={state.account?.id ?? ''}
            initialSessionId={page === 'ai' && targetId ? targetId : undefined}
            onReply={notifyAgentReply}
            onReference={(value) => {
              const id = value.slice(value.indexOf(':') + 1)
              if (value.startsWith('case:')) {
                setActiveId(id)
                navigate('library')
              } else if (value.startsWith('run:')) {
                setTargetId(id)
                navigate('tasks')
              }
            }}
          />
        )}
      </AppLayout>
      {storageError && (
        <div className="storage-warning" role="alert">
          浏览器存储不可用，请在关闭页面前导出需要保留的内容。
        </div>
      )}
      <CreationModal
        key={`${createKind}:${project?.id}`}
        kind={createKind}
        project={project}
        onClose={() => setCreateKind(null)}
        onCreate={create}
      />
      <Modal
        title={
          <div className="notification-heading">
            <span>
              通知中心 <small>{notices.length} 条未读</small>
            </span>
            <Button type="link" disabled={!notices.length} onClick={clearNotices}>
              清空未读
            </Button>
          </div>
        }
        open={notifications}
        onCancel={() => setNotifications(false)}
        footer={null}
        width={640}
      >
        <div className="notification-list">
          {notices.map((notice) => (
            <Popover
              key={notice.id}
              placement="right"
              content={
                <div className="notice-detail">
                  <strong>{notice.title}</strong>
                  <p>{notice.detail}</p>
                  <Button type="primary" size="small" onClick={() => readNotice(notice)}>
                    跳转到
                  </Button>
                </div>
              }
            >
              <button onClick={() => readNotice(notice)}>
                <i className="update-dot" />
                <div>
                  <strong>{notice.title}</strong>
                  <p>{notice.detail}</p>
                  <span>{notice.createdAt}</span>
                </div>
                <span>查看 →</span>
              </button>
            </Popover>
          ))}
          {!notices.length && (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="所有更新都已查看" />
          )}
        </div>
      </Modal>
      <Modal
        open={!!updateId}
        width={1000}
        title={
          <span>
            <HistoryOutlined aria-hidden="true" /> 写入更新 · {updatePoint?.name}
          </span>
        }
        onCancel={() => setUpdateId(null)}
        footer={
          <>
            <Button onClick={() => setUpdateId(null)}>稍后查看</Button>
            <Button
              type="primary"
              icon={<CheckOutlined aria-hidden="true" />}
              onClick={() => {
                if (updateId)
                  setLibrary((s) =>
                    s.testPoints[updateId]
                      ? {
                          ...s,
                          testPoints: {
                            ...s.testPoints,
                            [updateId]: { ...s.testPoints[updateId], unread: false },
                          },
                        }
                      : s,
                  )
                setUpdateId(null)
              }}
            >
              标记为已读
            </Button>
          </>
        }
      >
        <p className="muted">
          {updatePoint?.update?.summary} · {updatePoint?.update?.at}
        </p>
        <div className="diff-grid">
          <DiffContent
            title="写入前"
            text={updatePoint?.update?.before ?? ''}
            other={updatePoint?.update?.after ?? ''}
            side="before"
          />
          <DiffContent
            title="写入后"
            text={updatePoint?.update?.after ?? ''}
            other={updatePoint?.update?.before ?? ''}
            side="after"
          />
        </div>
      </Modal>
    </>
  )
}
function DiffContent({
  title,
  text,
  other,
  side,
}: {
  title: string
  text: string
  other: string
  side: string
}) {
  const otherLines = new Set(other.split('\n').map((line) => line.trim()))
  return (
    <section className={`diff-content diff-${side}`}>
      <h3>{title}</h3>
      <pre>
        {text.split('\n').map((line, i) => (
          <span key={i} className={!otherLines.has(line.trim()) ? 'changed' : ''}>
            <i>{i + 1}</i>
            {line}
            {'\n'}
          </span>
        ))}
      </pre>
    </section>
  )
}
