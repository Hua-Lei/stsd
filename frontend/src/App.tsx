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
import type { AssistantMode, Proposal } from './types/assistant'
import type { LibrarySetter } from './types/library'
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
// 项目模块接入前，仅在开发环境使用本机配置的真实项目。
const libraryProjectId = import.meta.env.DEV
  ? (import.meta.env.VITE_LIBRARY_PROJECT_ID?.trim() ?? '')
  : ''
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
    timers = useRef<ReturnType<typeof setTimeout>[]>([])
  useLayoutEffect(() => {
    live.current = state
  }, [state])
  useEffect(() => () => timers.current.forEach(clearTimeout), [])
  const project = state.projects.find((p) => p.id === state.activeProjectId),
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
  function changeProject(next: ProjectWorkspace) {
    setState((s) => ({ ...s, projects: s.projects.map((p) => (p.id === next.id ? next : p)) }))
  }
  function go(next: PageId) {
    setTargetId('')
    if (next !== 'ai') setAiReference(undefined)
    navigate(next)
  }
  function selectProject(id: string) {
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
        next.owner = state.account.email
        next.members = [state.account]
      }
      setState((s) => ({ ...s, projects: [...s.projects, next], activeProjectId: next.id }))
      setActiveId('')
      go('project')
      success('项目已创建', name, 'project', next.id)
    } else if (project && createKind === 'task') {
      const id = crypto.randomUUID()
      setLibrary((current) => ({
        ...current,
        tasks: [
          ...current.tasks,
          {
            id,
            name,
            projectVersion: values.version,
            status: 'draft',
            revision: 1,
            createdAt: now(),
            pointIds: [],
            snapshots: [],
          },
        ],
      }))
      setTargetId(id)
      navigate('tasks')
      success('任务已创建', `${name}，接下来可以添加冻结用例。`, 'tasks', project.id, id)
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
    const existing = state.projects.find((p) => p.id === 'demo-project')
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
    setState((s) => ({
      ...s,
      account,
      projects: s.projects.map((p) =>
        p.owner === 'guest'
          ? {
              ...p,
              owner: account.email,
              members: p.members.some((m) => m.email === account.email)
                ? p.members
                : [account, ...p.members],
            }
          : p,
      ),
    }))
    modal.success({
      okText: '确定',
      title: '已进入本地演示账户',
      content: '已有游客项目和修改已保留。点击确定进入工作空间。',
      onOk: () => go(live.current.projects.length ? 'project' : 'start'),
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
  function runTask(id: string) {
    const p = live.current.projects.find((p) => p.id === live.current.activeProjectId),
      task = p?.library.tasks.find((t) => t.id === id)
    if (!p || !task || task.status !== 'locked' || !task.snapshots?.length) return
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
    ? state.projects.flatMap((p) =>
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
  const notices = [...caseNotices, ...state.notifications.filter((n) => !n.read)].sort((a, b) =>
    b.createdAt.localeCompare(a.createdAt),
  )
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
        onUpload={() => openCreate('document')}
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
        onChange={changeProject}
        onCreate={() => openCreate('task')}
        onRun={runTask}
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
        onAccount={(account) => setState((s) => ({ ...s, account }))}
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
                  : state.projects
              }
              projectId={backendLibrary ? libraryProjectId : state.activeProjectId}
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
