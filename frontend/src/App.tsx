import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { App as AntApp, Button, Empty, Modal, Popover } from 'antd'
import { CheckOutlined, HistoryOutlined } from '@ant-design/icons'
import AppLayout from './components/AppLayout'
import TopBar from './components/TopBar'
import Sidebar from './components/Sidebar'
import Assistant from './components/Assistant'
import CreationModal from './components/CreationModal'
import type { CreationValues } from './components/CreationModal'
import LibraryPage from './pages/LibraryPage'
import BackendLibraryPage from './pages/BackendLibraryPage'
import type { LibraryProject } from './features/library/types'
import ProjectPage from './pages/ProjectPage'
import TasksPage from './pages/TasksPage'
import AIPage from './pages/AIPage'
import HelpPage from './pages/HelpPage'
import SettingsPage from './pages/SettingsPage'
import { AuthPage, StartPage, WelcomePage } from './pages/LandingPages'
import { useLocalStorage } from './hooks/useLocalStorage'
import { useNavigation } from './hooks/useNavigation'
import {
  emptyProject,
  frozenSnapshot,
  initialPlatform,
  isPlatform,
  makeDemoProject,
  normalizeTasks,
  notification,
  PLATFORM_KEY,
} from './features/platform/store'
import {
  createPoint,
  LIBRARY_KEY,
  newRevision,
  now,
  pretty,
  savePoint,
} from './features/library/workspace'
import { insertNode } from './features/library/tree'
import {
  chatKey,
  initialConversations,
  isConversationStore,
  newConversation,
} from './features/platform/conversations'
import {
  addTaskItems,
  createTask,
  getRun,
  lockTask,
  removeTaskItems,
  renameTask,
} from './features/task/api'
import {
  loadProjectRuns,
  loadProjectTasks,
  projectExists,
  startTaskAndWait,
  toDemoRun,
} from './features/task/sync'
import type { AssistantMode, Proposal } from './types/assistant'
import type { LibrarySetter, LocalTask } from './types/library'
import type {
  Account,
  CreateKind,
  DemoRun,
  Notice,
  PageId,
  ProjectWorkspace,
  RunItem,
} from './types/platform'

const workPages: PageId[] = ['project', 'library', 'tasks', 'ai', 'settings']

const libraryProjectId = import.meta.env.DEV
  ? (import.meta.env.VITE_LIBRARY_PROJECT_ID?.trim() ?? '')
  : ''

const DEMO_PROJECT_ID = 'demo-project'

function projectVisibleTo(
  account: Account | null,
  project: ProjectWorkspace,
): boolean {
  if (!account) return true
  if (project.id === DEMO_PROJECT_ID) return false
  return (
    project.ownerId === account.id ||
    project.members.some((member) => member.id === account.id)
  )
}

export default function App() {
  const { message, modal } = AntApp.useApp(),
    [state, setState, storageError] = useLocalStorage(PLATFORM_KEY, initialPlatform, isPlatform),
    [route, navigate] = useNavigation(),
    [createKind, setCreateKind] = useState<CreateKind | null>(null),
    [notifications, setNotifications] = useState(false),
    [activeId, setActiveId] = useState(''),
    [query, setQuery] = useState(''),
    [mode, setMode] = useState<AssistantMode>('minimized'),
    [updateId, setUpdateId] = useState<string | null>(null),
    [targetId, setTargetId] = useState(''),
    [aiReference, setAiReference] = useState<string>(),
    [backendProject, setBackendProject] = useState<LibraryProject | null>(null)
  const live = useRef(state),
    timers = useRef<ReturnType<typeof setTimeout>[]>([]),
    serverTaskProjects = useRef(new Set<string>())
  useLayoutEffect(() => {
    live.current = state
  }, [state])
  useEffect(() => () => timers.current.forEach(clearTimeout), [])

  const visibleProjects = state.projects.filter((p) =>
      projectVisibleTo(state.account, p),
    ),
    project = state.projects.find(
      (p) =>
        p.id === state.activeProjectId &&
        projectVisibleTo(state.account, p),
    ),
    backendLibrary = route === 'library' && !!libraryProjectId,
    page = workPages.includes(route) && !project && !backendLibrary ? 'start' : route,
    
    workspace = workPages.includes(page),
    library = project?.library,
    point = library?.testPoints[activeId] ?? Object.values(library?.testPoints ?? {})[0],
    updatePoint = updateId ? library?.testPoints[updateId] : undefined
  useEffect(() => {
    if (library)
      try {
        localStorage.setItem(LIBRARY_KEY, JSON.stringify(library))
      } catch {
        /* 主存储提示由 useLocalStorage 统一提供。 */
      }
  }, [library])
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
  const taskProjectId = page === 'tasks' ? project?.id : undefined
  useEffect(() => {
    if (!taskProjectId) return
    let cancelled = false
    void loadProjectTasks(taskProjectId).then(async (tasks) => {
      if (cancelled) return
      if (tasks === null) {
        serverTaskProjects.current.delete(taskProjectId)
        return
      }
      serverTaskProjects.current.add(taskProjectId)
      setLibrary((current) => ({ ...current, tasks }))
      const runs = await loadProjectRuns(tasks.map((task) => task.id))
      if (cancelled || runs === null) return
      setState((current) => ({
        ...current,
        projects: current.projects.map((item) =>
          item.id === taskProjectId ? { ...item, runs } : item,
        ),
      }))
    })
    return () => {
      cancelled = true
    }
  }, [taskProjectId, setLibrary, setState])
  const activeProjectId = project?.id
  useEffect(() => {
    if (!activeProjectId) return
    let cancelled = false
    void projectExists(activeProjectId).then((exists) => {
      if (cancelled) return
      if (exists) serverTaskProjects.current.add(activeProjectId)
      else serverTaskProjects.current.delete(activeProjectId)
    })
    return () => {
      cancelled = true
    }
  }, [activeProjectId])
  useEffect(() => {
    if (!state.account || project) return
    const first = state.projects.find((item) =>
      projectVisibleTo(state.account, item),
    )
    if (first)
      setState((current) =>
        current.activeProjectId === first.id
          ? current
          : { ...current, activeProjectId: first.id },
      )
  }, [state.account, state.projects, project, setState])
  function changeProject(next: ProjectWorkspace) {
    setState((s) => ({ ...s, projects: s.projects.map((p) => (p.id === next.id ? next : p)) }))
  }
  function usesServerTasks(projectId: string): boolean {
    return serverTaskProjects.current.has(projectId)
  }
  async function renameProjectTask(taskId: string, title: string) {
    if (!project) return
    if (!usesServerTasks(project.id)) {
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) =>
          task.id === taskId ? { ...task, name: title } : task,
        ),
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
    if (!usesServerTasks(project.id)) {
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
  async function addProjectTaskItems(taskId: string, testpointIds: string[]) {
    if (!project) return
    if (!usesServerTasks(project.id)) {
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
      const result = await addTaskItems(project.id, taskId, testpointIds)
      setLibrary((current) => ({
        ...current,
        tasks: current.tasks.map((task) =>
          task.id === taskId
            ? {
                ...task,
                revision: result.rev,
                pointIds: [
                  ...new Set([
                    ...task.pointIds,
                    ...result.added.map((item) => item.testpoint_id),
                  ]),
                ],
                snapshots: [
                  ...(task.snapshots ?? []).filter(
                    (item) =>
                      !result.added.some((added) => added.testpoint_id === item.id),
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
        void message.warning(
          `有 ${result.rejected.length} 个用例未加入：需要先冻结修订`,
        )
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
    if (!usesServerTasks(project.id)) {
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
    setTargetId('')
    if (next !== 'ai') setAiReference(undefined)
    navigate(next)
  }
  function selectProject(id: string) {
    const target = state.projects.find((item) => item.id === id)
    if (!target || !projectVisibleTo(state.account, target)) return
    setState((s) => ({ ...s, activeProjectId: id }))
    setActiveId('')
    setQuery('')
    setTargetId('')
    setMode('minimized')
  }
  function openCreate(kind: CreateKind) {
    if (kind !== 'project' && !project) {
      void message.info('先使用示例项目，或创建自己的项目')
      go('start')
      return
    }
    if (
      kind === 'project' &&
      !state.account &&
      state.projects.filter((p) => p.id !== 'demo-project').length >= 3
    ) {
      void message.warning('游客最多创建 3 个自己的项目，可登录演示账户后继续')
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
      const next = emptyProject(name, values.baseUrl!.trim())
      if (state.account) {
        next.ownerId = state.account.id
        next.members = [state.account]
      }
      setState((s) => ({ ...s, projects: [...s.projects, next], activeProjectId: next.id }))
      setActiveId('')
      go('project')
      success('项目已创建', name, 'project', next.id)
    } else if (project && createKind === 'task') {
      const version = values.version ?? project.versions[0]?.id ?? 'v0.1'
      void (async () => {
        const server =
          usesServerTasks(project.id) || (await projectExists(project.id))
        if (!server) {
          const id = crypto.randomUUID()
          addLocalTask(id, name, version)
          setTargetId(id)
          navigate('tasks')
          success('任务已创建', `${name}，接下来可以添加冻结用例。`, 'tasks', project.id, id)
          return
        }
        try {
          const result = await createTask(project.id, version, name)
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
    } else if (project && createKind === 'document') {
      let document: Record<string, unknown> | undefined
      if (values.documentType === 'api') {
        try {
          const parsed: unknown = JSON.parse(values.content!)
          if (
            !parsed ||
            typeof parsed !== 'object' ||
            Array.isArray(parsed) ||
            !('paths' in parsed) ||
            typeof parsed.paths !== 'object' ||
            !parsed.paths
          )
            throw new Error('需要包含 paths 对象的 OpenAPI 文档')
          document = parsed as Record<string, unknown>
          if (
            Array.isArray(document.paths) ||
            Object.values(document.paths as Record<string, unknown>).some(
              (item) =>
                !item ||
                typeof item !== 'object' ||
                Array.isArray(item) ||
                Object.entries(item).some(
                  ([method, operation]) =>
                    ['get', 'post', 'put', 'patch', 'delete', 'head', 'options'].includes(method) &&
                    (!operation || typeof operation !== 'object' || Array.isArray(operation)),
                ),
            )
          )
            throw new Error('接口路径与请求方法需要是对象')
        } catch (error) {
          void message.error(error instanceof Error ? error.message : '接口文档不是有效的 JSON')
          return
        }
      }
      changeProject({
        ...project,
        versions: project.versions.map((v) =>
          v.id === values.version
            ? {
                ...v,
                requirements:
                  values.documentType === 'requirements'
                    ? [...v.requirements, { id: crypto.randomUUID(), name, text: values.content! }]
                    : v.requirements,
                openapi: document ?? v.openapi,
              }
            : v,
        ),
      })
      go('project')
      success('文档已添加', `${name} · ${values.version}`, 'project', project.id)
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
    setState((s) => {
      const projects = s.projects.map((p) =>
        p.id !== DEMO_PROJECT_ID &&
        (!p.ownerId || p.ownerId === 'guest')
          ? {
              ...p,
              ownerId: account.id,
              members: p.members.some((m) => m.id === account.id)
                ? p.members
                : [account, ...p.members],
            }
          : p,
      )
      const visible = projects.filter((p) =>
        projectVisibleTo(account, p),
      )
      return {
        ...s,
        account,
        projects,
        activeProjectId: visible.some(
          (p) => p.id === s.activeProjectId,
        )
          ? s.activeProjectId
          : (visible[0]?.id ?? ''),
      }
    })
    modal.success({
      okText: '确定',
      title: '登录成功',
      content: '点击确定进入工作空间。',
      onOk: () =>
        go(
          live.current.projects.some((p) =>
            projectVisibleTo(account, p),
          )
            ? 'project'
            : 'start',
        ),
    })
  }
  function showUpdate(id: string) {
    if (!library?.testPoints[id]?.update) {
      void message.info('这个用例没有可查看的写入更新')
      return
    }
    setActiveId(id)
    setUpdateId(id)
  }
  function write(proposal: Proposal) {
    const p = live.current.projects.find((p) => p.id === live.current.activeProjectId),
      current = p?.library.testPoints[proposal.pointId]
    if (!p || !current) {
      void message.error('目标用例已不存在')
      return false
    }
    if (
      current.revision !== proposal.revision ||
      pretty(current.json) !== proposal.base ||
      (current.status === 'frozen') !== proposal.frozen
    ) {
      void message.warning('用例已变化，请重新生成建议')
      return false
    }
    try {
      const drafts = JSON.parse(localStorage.getItem('stsd.editor-drafts.v2') ?? '{}')
      const draft = drafts[`${current.id}:${current.revision}`]
      if (typeof draft === 'string' && draft !== pretty(current.json)) {
        void message.warning('请先保存或放弃未保存的编辑')
        return false
      }
    } catch {
      /* 编辑器会恢复损坏的本地草稿。 */
    }
    const after = pretty(proposal.json)
    if (after === proposal.base) {
      void message.info('内容相同，无需重复写入')
      return false
    }
    const changed = savePoint(
      current.status === 'frozen' ? newRevision(current) : current,
      structuredClone(proposal.json),
      '智能助手补充用例断言',
    )
    changed.unread = true
    changed.update = { before: proposal.base, after, summary: '智能助手补充了用例断言', at: now() }
    setLibrary((s) => ({ ...s, testPoints: { ...s.testPoints, [current.id]: changed } }))
    setActiveId(current.id)
    return true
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
    if (!project || !usesServerTasks(project.id)) return
    try {
      const view = await getRun(runId)
      const run = toDemoRun(view)
      setState((current) => ({
        ...current,
        projects: current.projects.map((item) =>
          item.id === project.id
            ? {
                ...item,
                runs: item.runs.map((entry) =>
                  entry.id === runId ? run : entry,
                ),
              }
            : item,
        ),
      }))
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '执行结果加载失败')
    }
  }
  async function runServerTask(project: ProjectWorkspace, task: LocalTask) {
    const knownRunIds = project.runs
      .filter((run) => run.taskId === task.id)
      .map((run) => run.id)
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
        item.id === project.id
          ? { ...item, runs: [placeholder, ...item.runs] }
          : item,
      ),
    }))
    const hideLoading = message.loading('任务已提交，等待执行结果…', 0)
    try {
      const result = await startTaskAndWait(
        project.id,
        task.id,
        state.account?.email || 'web-console',
        knownRunIds,
        (status) => {
          setState((current) => ({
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
          }))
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
        void message.error(
          `执行失败：${result.status.last_error ?? '未知错误'}`,
        )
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
                runs: [
                  run,
                  ...item.runs.filter((entry) => entry.id !== placeholderId),
                ],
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
    if (usesServerTasks(p.id)) {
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
      (n) =>
        !n.read &&
        (!n.projectId ||
          visibleProjects.some((p) => p.id === n.projectId)),
    ),
  ].sort((a, b) => b.createdAt.localeCompare(a.createdAt))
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
        allowAdd={!['start', 'auth'].includes(page) && !backendLibrary}
        dataSourceLabel={backendLibrary ? '用例库 · 本机后端' : undefined}
        unreadCount={notices.length}
        onAdd={openCreate}
        onNotifications={() => setNotifications(true)}
        onHelp={() => go('help')}
        onSettings={() => go('settings')}
        onLogin={() => go('auth')}
      />
    )
  let content
  if (page === 'welcome') content = <WelcomePage onNavigate={go} />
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
        onWorkspace={() => go(project ? 'project' : 'start')}
      />
    )
  else if (project && page === 'project')
    content = (
      <ProjectPage
        key={project.id}
        project={project}
        onChange={changeProject}
        onCreateProject={() => openCreate('project')}
        actorId={state.account?.email || 'web-console'}
      />
    )
  else if (backendLibrary)
    content = (
      <BackendLibraryPage
        key={libraryProjectId}
        projectId={libraryProjectId}
        onProjectLoaded={setBackendProject}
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
        targetId={targetId}
        onCreate={() => openCreate('task')}
        onRun={runTask}
        onRenameTask={renameProjectTask}
        onLockTask={lockProjectTask}
        onAddItems={addProjectTaskItems}
        onRemoveItems={removeProjectTaskItems}
        onLoadRun={(runId) => void loadRunDetail(runId)}
        onAnalyze={(run) => {
          try {
            const saved: unknown = JSON.parse(localStorage.getItem(chatKey(project.id)) ?? 'null')
            const chats = isConversationStore(saved) ? saved : initialConversations(project.id)
            const next = { ...newConversation(), title: `分析 ${run.id}` }
            localStorage.setItem(
              chatKey(project.id),
              JSON.stringify({
                ...chats,
                activeId: next.id,
                conversations: [next, ...chats.conversations],
              }),
            )
          } catch {
            void message.info('无法保存新会话，将在当前会话中展示引用。')
          }
          setAiReference(`run:${run.id}`)
          navigate('ai')
        }}
        onCase={(id) => {
          setActiveId(id)
          navigate('library')
        }}
      />
    )
  else if (project && page === 'ai')
    content = (
      <AIPage
        key={`${project.id}:${aiReference ?? ''}`}
        project={project}
        preferences={state.preferences}
        reference={aiReference}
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
    )
  else if (page === 'settings')
    content = (
      <SettingsPage
        account={state.account}
        preferences={state.preferences}
        onAccount={(account) =>
          setState((s) => ({
            ...s,
            account: { ...account, id: s.account?.id ?? account.id },
          }))
        }
        onPreferences={(preferences) => setState((s) => ({ ...s, preferences }))}
        onLogin={() => go('auth')}
        onLogout={() => {
          setState((s) => ({ ...s, account: null }))
          go('start')
        }}
      />
    )
  return (
    <>
      <AppLayout
        page={page}
        docked={workspace && page !== 'ai' && mode === 'docked' && !backendLibrary}
        topbar={topbar}
        sidebar={
          workspace ? (
            <Sidebar
              page={page}
              projects={
                backendLibrary
                  ? [{ id: libraryProjectId, name: backendProject?.name ?? '本机配置的项目' }]
                  : visibleProjects
              }
              projectId={backendLibrary ? libraryProjectId : (project?.id ?? '')}
              projectLocked={backendLibrary}
              width={state.preferences.navWidth}
              onProject={selectProject}
              onWidth={(width) =>
                setState((s) => ({ ...s, preferences: { ...s.preferences, navWidth: width } }))
              }
              onNavigate={go}
            />
          ) : undefined
        }
        assistant={
          workspace && page !== 'ai' && project && !backendLibrary ? (
            <Assistant
              key={project.id}
              projectId={project.id}
              onReply={(title) =>
                setState((s) => ({
                  ...s,
                  notifications: s.preferences.notifyAI
                    ? [notification('助手有新消息', title, 'ai', project.id), ...s.notifications]
                    : s.notifications,
                }))
              }
              point={point}
              mode={mode}
              onMode={setMode}
              onWrite={write}
              onUpdate={(id) => {
                navigate('library')
                showUpdate(id)
              }}
            />
          ) : undefined
        }
      >
        {content}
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
        guest={!state.account}
        projectCount={state.projects.filter((p) => p.id !== 'demo-project').length}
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
