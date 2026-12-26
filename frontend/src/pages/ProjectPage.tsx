import { useEffect, useRef, useState } from 'react'
import { randomId } from '../utils/browser'
import {
  Alert,
  App,
  Avatar,
  Button,
  Collapse,
  Empty,
  Form,
  Input,
  Modal,
  Segmented,
  Select,
  Spin,
  Tag,
  Typography,
  Upload,
} from 'antd'
import {
  ApiOutlined,
  DeleteOutlined,
  DownOutlined,
  EditOutlined,
  FileTextOutlined,
  PlusOutlined,
  SearchOutlined,
  SettingOutlined,
  TeamOutlined,
  UpOutlined,
  UploadOutlined,
  UserAddOutlined,
  UserDeleteOutlined,
} from '@ant-design/icons'
import DocumentReader from '../components/DocumentReader'
import EnvironmentManager from '../components/EnvironmentManager'
import RatioRing from '../components/RatioRing'
import VersionScopePanel from '../components/VersionScopePanel'
import type {
  DemoRun,
  ProjectVersion,
  ProjectVersionSelection,
  ProjectWorkspace,
} from '../types/platform'
import { isBackendProject } from '../types/platform'
import type { JsonObject } from '../types/library'
import { now, pretty } from '../features/library/workspace'
import {
  addProjectMember,
  listProjectMembers,
  removeProjectMember,
  type ProjectEnvironmentsView,
  type ProjectMemberView,
} from '../features/access/api'
import { ApiError } from '../api/http'
import VersionDocumentsManager from '../components/VersionDocumentsManager'
import {
  parseOpenapiText,
  REQUIREMENTS_MAX_CHARS,
} from '../features/access/documents'
import { getFullLibraryTree } from '../features/library/api'
import type { FullLibraryTreeNode } from '../features/library/types'
import { listTasks } from '../features/task/api'
import { loadProjectRuns } from '../features/task/sync'
import {
  addBackendProjectVersion,
  updateBackendProject,
  versionFromBackend,
} from '../features/access/projects'
function emptyOpenapi(projectName: string, version: string): JsonObject {
  return {
    openapi: '3.0.3',
    info: { title: projectName, version: version.replace(/^v/, '') },
    paths: {},
  }
}
function emptyVersion(projectName: string): ProjectVersion {
  return {
    id: '',
    createdAt: '',
    requirements: [],
    openapi: emptyOpenapi(projectName, ''),
  }
}
function apiEntries(document: JsonObject) {
  const paths = (document.paths ?? {}) as Record<string, Record<string, JsonObject>>
  return Object.entries(paths).flatMap(([path, methods]) =>
    Object.entries(methods)
      .filter(([method]) =>
        ['get', 'post', 'put', 'patch', 'delete', 'head', 'options'].includes(method),
      )
      .map(([method, operation]) => ({ path, method: method.toUpperCase(), operation })),
  )
}
type LocalDocument = { kind: 'requirements' | 'openapi'; text: string }

function versionDocuments(version: ProjectVersion): LocalDocument[] {
  const docs: LocalDocument[] = version.requirements.map((doc) => ({
    kind: 'requirements',
    text: doc.text,
  }))
  if (apiEntries(version.openapi).length > 0) {
    docs.push({ kind: 'openapi', text: JSON.stringify(version.openapi) })
  }
  return docs
}
interface Props {
  project: ProjectWorkspace
  onChange: (project: ProjectWorkspace) => void
  onCreateProject: () => void
  onDeleteProject: () => Promise<void>
  actorId: string
  versionSelection?: ProjectVersionSelection
  onVersionSelection: (selection: ProjectVersionSelection) => void
}
type CountState =
  { status: 'loading' } | { status: 'ready'; value: number } | { status: 'error'; message: string }
type LatestRunState =
  | { status: 'loading' }
  | { status: 'ready'; value?: DemoRun }
  | { status: 'error'; message: string }

function countTestPoints(nodes: FullLibraryTreeNode[]): number {
  return nodes.reduce(
    (total, node) => total + (node.node_type === 'testpoint' ? 1 : countTestPoints(node.children)),
    0,
  )
}
export default function ProjectPage({
  project,
  onChange,
  onCreateProject,
  onDeleteProject,
  actorId,
  versionSelection,
  onVersionSelection,
}: Props) {
  const backend = isBackendProject(project)
  const [testPointCount, setTestPointCount] = useState<CountState>({ status: 'loading' })
  const [countReload, setCountReload] = useState(0)
  const [taskCount, setTaskCount] = useState<CountState>({ status: 'loading' })
  const [latestRun, setLatestRun] = useState<LatestRunState>({ status: 'loading' })
  const [taskStatsReload, setTaskStatsReload] = useState(0)
  const [collapsed, setCollapsed] = useState(false),
    [view, setView] = useState('接口列表'),
    [query, setQuery] = useState(''),
    [method, setMethod] = useState('全部方法'),
    [edit, setEdit] = useState(false),
    [envManagerOpen, setEnvManagerOpen] = useState(false),
    [newVersion, setNewVersion] = useState(false),
    [docBusy, setDocBusy] = useState(false),
    [deleteBusy, setDeleteBusy] = useState(false),
    [selectedDocs, setSelectedDocs] = useState<string[]>([]),
    [docMode, setDocMode] = useState<'documents' | 'outline'>('outline'),
    [documentId, setDocumentId] = useState(''),
    [memberDialog, setMemberDialog] = useState<'add' | 'remove' | null>(null),
    [removeMemberId, setRemoveMemberId] = useState(''),
    [form] = Form.useForm(),
    [versionForm] = Form.useForm<{
      name: string
      requirements?: string
      requirementsName?: string
      openapi?: string
      scopeSummary?: string
    }>(),
    [memberForm] = Form.useForm<{ id: string }>(),
    [membersLoad, setMembersLoad] = useState<'loading' | 'ready' | 'error'>(
      backend ? 'loading' : 'ready',
    ),
    [membersError, setMembersError] = useState(''),
    [membersReload, setMembersReload] = useState(0),
    { message, modal } = App.useApp(),
    latestProject = useRef(project),
    changeRef = useRef(onChange)
  useEffect(() => {
    latestProject.current = project
    changeRef.current = onChange
  })
  useEffect(() => {
    if (!backend) return
    const controller = new AbortController()
    setTestPointCount({ status: 'loading' })
    getFullLibraryTree(project.id, { signal: controller.signal })
      .then((tree) => {
        if (!controller.signal.aborted)
          setTestPointCount({ status: 'ready', value: countTestPoints(tree) })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          setTestPointCount({
            status: 'error',
            message: error instanceof Error ? error.message : '读取用例数量失败',
          })
      })
    return () => controller.abort()
  }, [project.id, backend, countReload])
  useEffect(() => {
    if (!backend) return
    const controller = new AbortController()
    // oxlint-disable-next-line react/set-state-in-effect
    setTaskCount({ status: 'loading' })
    setLatestRun({ status: 'loading' })
    void (async () => {
      try {
        const tasks = await listTasks(project.id, { signal: controller.signal })
        if (controller.signal.aborted) return
        setTaskCount({ status: 'ready', value: tasks.length })
        try {
          const runs = await loadProjectRuns(tasks.map((task) => task.task_id))
          if (!controller.signal.aborted) setLatestRun({ status: 'ready', value: runs[0] })
        } catch (error: unknown) {
          if (!controller.signal.aborted)
            setLatestRun({
              status: 'error',
              message: error instanceof Error ? error.message : '读取最新测试结果失败',
            })
        }
      } catch (error: unknown) {
        if (controller.signal.aborted) return
        const message = error instanceof Error ? error.message : '读取任务统计失败'
        setTaskCount({ status: 'error', message })
        setLatestRun({ status: 'error', message })
      }
    })()
    return () => controller.abort()
  }, [project.id, backend, taskStatsReload])
  useEffect(() => {
    if (!backend) {
      // oxlint-disable-next-line react/set-state-in-effect
      setMembersLoad('ready')
      return
    }
    let cancelled = false
    setMembersLoad('loading')
    setMembersError('')
    void listProjectMembers(project.id)
      .then((members) => {
        if (cancelled) return
        changeRef.current({
          ...latestProject.current,
          members: members.map((member) => ({
            id: member.user_id,
            name: member.name,
            email: member.email ?? '',
          })),
        })
        setMembersLoad('ready')
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setMembersLoad('error')
        setMembersError(error instanceof Error ? error.message : '成员读取失败')
      })
    return () => {
      cancelled = true
    }
  }, [project.id, backend, membersReload])
  const placeholder = emptyVersion(project.name),
    versionIds = project.versions.map((entry) => entry.id),
    fallbackVersion = versionIds[0] ?? '',
    currentVersion =
      versionSelection && versionIds.includes(versionSelection.current)
        ? versionSelection.current
        : fallbackVersion,
    reqVersion =
      versionSelection && versionIds.includes(versionSelection.requirements)
        ? versionSelection.requirements
        : currentVersion,
    apiVersion =
      versionSelection && versionIds.includes(versionSelection.api)
        ? versionSelection.api
        : currentVersion,
    versions = project.versions.map((v) => ({ value: v.id, label: v.id })),
    req = project.versions.find((v) => v.id === reqVersion) ?? project.versions[0] ?? placeholder,
    api = project.versions.find((v) => v.id === apiVersion) ?? project.versions[0] ?? placeholder,
    activeVersion =
      project.versions.find((v) => v.id === currentVersion) ?? project.versions[0] ?? placeholder,
    activeEndpointOptions = apiEntries(activeVersion.openapi).map((e) => ({
      value: `${e.method} ${e.path}`,
      label: `${e.method} ${e.path}${e.operation.summary ? ` · ${String(e.operation.summary)}` : ''}`,
    })),
    document = req.requirements.find((doc) => doc.id === documentId) ?? req.requirements[0],
    modalVersion = project.versions.find((v) => v.id === currentVersion),
    modalDocuments = modalVersion ? versionDocuments(modalVersion) : []
  const documentOptions = modalVersion
    ? modalDocuments.map((doc, index) => ({
        value: String(index),
        label:
          doc.kind === 'requirements'
            ? `需求文档 · ${modalVersion.requirements[index]?.name ?? `文档 ${index + 1}`}`
            : `接口文档 · ${String((modalVersion.openapi.info as JsonObject)?.title ?? 'OpenAPI')}`,
      }))
    : []
  function selectCurrentVersion(id: string) {
    onVersionSelection({ current: id, requirements: id, api: id })
  }
  function selectRequirementsVersion(id: string) {
    onVersionSelection({
      current: currentVersion,
      requirements: id,
      api: apiVersion,
    })
  }
  function openDocument(id: string) {
    setDocumentId(id)
    setDocMode('outline')
  }
  function selectApiVersion(id: string) {
    onVersionSelection({
      current: currentVersion,
      requirements: reqVersion,
      api: id,
    })
  }
  function replaceVersion(id: string, next: ProjectVersion) {
    onChange({
      ...project,
      versions: project.versions.map((entry) => (entry.id === id ? next : entry)),
    })
  }
  function deleteSelectedDocuments() {
    if (!modalVersion || !selectedDocs.length) return
    const removed = new Set(selectedDocs)
    let requirementsIndex = 0
    const requirements = modalVersion.requirements.filter(() => {
      const keep = !removed.has(String(requirementsIndex))
      requirementsIndex += 1
      return keep
    })
    const openapiIndex = modalVersion.requirements.length
    const removeOpenapi =
      removed.has(String(openapiIndex)) && apiEntries(modalVersion.openapi).length > 0
    replaceVersion(modalVersion.id, {
      ...modalVersion,
      requirements,
      openapi: removeOpenapi
        ? emptyOpenapi(project.name, modalVersion.id)
        : modalVersion.openapi,
    })
    setSelectedDocs([])
    void message.success('已删除选中的文档')
  }
  const entries = apiEntries(api.openapi).filter(
    (e) =>
      (method === '全部方法' || method === e.method) &&
      `${e.path} ${e.operation.summary ?? ''}`.toLowerCase().includes(query.toLowerCase()),
  )
  const latest = backend
      ? latestRun.status === 'ready'
        ? latestRun.value
        : undefined
      : project.runs[0],
    passed =
      latest?.counts?.passed ?? latest?.results.filter((r) => r.status === 'passed').length ?? 0,
    total = latest?.counts?.total ?? latest?.results.length ?? 0,
    percent = total ? Math.round((passed / total) * 100) : 0
  function applyEnvironments(view: ProjectEnvironmentsView) {
    const environments = view.environments.map((env) => ({ ...env }))
    const defaultEnv =
      environments.find((env) => env.id === view.default_env_id) ?? environments[0]
    onChange({
      ...project,
      baseUrl: defaultEnv?.base_url ?? '',
      webConfig: { default_env_id: view.default_env_id, environments },
    })
  }
  function confirmDeleteProject() {
    modal.confirm({
      title: `删除项目「${project.name}」？`,
      content: '项目及其版本、文档、用例、任务和会话记录将一并删除，且不可恢复。',
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        setDeleteBusy(true)
        try {
          await onDeleteProject()
          setEdit(false)
        } catch (error) {
          void message.error(error instanceof Error ? error.message : '项目删除失败')
        } finally {
          setDeleteBusy(false)
        }
      },
    })
  }
  function openAddMember() {
    memberForm.resetFields()
    setMemberDialog('add')
  }
  function openNewVersion() {
    versionForm.resetFields()
    setNewVersion(true)
  }
  function memberFromView(view: ProjectMemberView) {
    return {
      id: view.user_id,
      name: view.name,
      email: view.email ?? '',
    }
  }
  async function addMember(values: { id: string }) {
    const id = values.id.trim()
    if (!id) return
    if (project.members.some((member) => member.id === id)) {
      void message.warning('成员已在项目中')
      return
    }
    if (!backend) {
      onChange({
        ...project,
        members: [...project.members, { id, name: id, email: '' }],
      })
      setMemberDialog(null)
      void message.success('成员已添加')
      return
    }
    try {
      const member = memberFromView(await addProjectMember(project.id, id, actorId))
      onChange({
        ...project,
        members: [...project.members.filter((entry) => entry.id !== member.id), member],
      })
      setMemberDialog(null)
      void message.success('成员已添加')
    } catch (error) {
      if (error instanceof ApiError && error.code === 'USER_NOT_FOUND') {
        void message.error('用户 ID 不存在，请确认该用户已创建')
        return
      }
      void message.error(error instanceof Error ? error.message : '添加成员失败')
    }
  }
  async function removeMember() {
    if (!removeMemberId) return
    const member = project.members.find((entry) => entry.id === removeMemberId)
    const settle = (text: string) => {
      onChange({
        ...project,
        members: project.members.filter((entry) => entry.id !== removeMemberId),
      })
      setMemberDialog(null)
      setRemoveMemberId('')
      void message.success(text)
    }
    if (!backend) {
      settle('成员已移除')
      return
    }
    try {
      const result = await removeProjectMember(project.id, member?.id ?? removeMemberId, actorId)
      settle(result.removed ? '成员已移除' : '成员已不在项目中')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '移除成员失败')
    }
  }
  return (
    <div className="project-page">
      <section className="glass-card project-overview">
        <div className="overview-header">
          <div>
            <span className="eyebrow">PROJECT OVERVIEW</span>
            <h1>{project.name}</h1>
            <span className="muted service-address">被测服务：{project.baseUrl || '未配置'}</span>
            <span className="muted project-id">
              项目 ID：
              <Typography.Text copyable={{ text: project.id }}>{project.id}</Typography.Text>
            </span>
          </div>
          <div className="overview-actions">
            <Button
              icon={
                collapsed ? <DownOutlined aria-hidden="true" /> : <UpOutlined aria-hidden="true" />
              }
              onClick={() => setCollapsed(!collapsed)}
            >
              {collapsed ? '展开概览' : '收起概览'}
            </Button>
            <Button icon={<PlusOutlined aria-hidden="true" />} onClick={onCreateProject}>
              新建项目
            </Button>
            <Button
              icon={<EditOutlined aria-hidden="true" />}
              onClick={() => {
                form.resetFields()
                form.setFieldsValue(
                  backend
                    ? { name: project.name }
                    : { name: project.name, baseUrl: project.baseUrl },
                )
                setSelectedDocs([])
                setEdit(true)
              }}
            >
              修改项目
            </Button>
            {backend && (
              <Button
                icon={<SettingOutlined aria-hidden="true" />}
                onClick={() => setEnvManagerOpen(true)}
              >
                环境配置
              </Button>
            )}
            <Button icon={<UserAddOutlined aria-hidden="true" />} onClick={openAddMember}>
              添加成员
            </Button>
            <Button
              icon={<UserDeleteOutlined aria-hidden="true" />}
              onClick={() => {
                setRemoveMemberId('')
                setMemberDialog('remove')
              }}
            >
              移除成员
            </Button>
            <Button icon={<PlusOutlined aria-hidden="true" />} onClick={openNewVersion}>
              新建版本
            </Button>
            <Select
              aria-label="项目版本"
              value={currentVersion}
              options={versions}
              onChange={selectCurrentVersion}
            />
          </div>
        </div>
        <div
          className={`overview-collapse ${collapsed ? 'is-collapsed' : ''}`}
          aria-hidden={collapsed}
        >
          <div className="overview-collapse-inner">
            <div className="overview-cards">
              <div className="overview-tile">
                <h3>
                  <TeamOutlined aria-hidden="true" />
                  项目成员 <span>{project.members.length} 人</span>
                </h3>
                <div className="member-list">
                  {backend && membersLoad === 'loading' ? (
                    <Spin size="small" />
                  ) : backend && membersLoad === 'error' ? (
                    <Alert
                      type="error"
                      showIcon
                      title="成员读取失败"
                      description={membersError}
                      action={
                        <Button size="small" onClick={() => setMembersReload((value) => value + 1)}>
                          重试
                        </Button>
                      }
                    />
                  ) : project.members.length ? (
                    project.members.map((m) => (
                      <div key={m.id}>
                        <Avatar size={27}>{m.name.slice(0, 1)}</Avatar>
                        <strong>{m.name}</strong>
                        <span>{m.email || '未提供邮箱'}</span>
                      </div>
                    ))
                  ) : (
                    <span className="muted">暂无成员</span>
                  )}
                </div>
              </div>
              <div className="overview-tile">
                <h3>
                  <FileTextOutlined aria-hidden="true" />
                  项目资产统计
                </h3>
                <div className="asset-stats">
                  <span>
                    需求文档
                    <strong>
                      {req.requirements.length}
                      <small>份</small>
                    </strong>
                  </span>
                  <span>
                    接口资产
                    <strong>
                      {apiEntries(api.openapi).length}
                      <small>项</small>
                    </strong>
                  </span>
                  <span className="project-testpoint-stat">
                    测试点
                    <strong
                      aria-live="polite"
                      aria-busy={backend && testPointCount.status === 'loading'}
                    >
                      {backend
                        ? testPointCount.status === 'ready'
                          ? testPointCount.value
                          : '—'
                        : Object.keys(project.library.testPoints).length}
                      <small>个</small>
                    </strong>
                    {backend && testPointCount.status === 'error' && (
                      <Button
                        type="link"
                        size="small"
                        className="project-count-retry"
                        title={testPointCount.message}
                        onClick={() => setCountReload((value) => value + 1)}
                      >
                        读取失败，重试
                      </Button>
                    )}
                  </span>
                  <span className="project-task-stat">
                    任务
                    <strong
                      aria-live="polite"
                      aria-busy={backend && taskCount.status === 'loading'}
                    >
                      {backend
                        ? taskCount.status === 'ready'
                          ? taskCount.value
                          : '—'
                        : project.library.tasks.length}
                      <small>个</small>
                    </strong>
                    {backend && taskCount.status === 'error' && (
                      <Button
                        type="link"
                        size="small"
                        className="project-count-retry"
                        aria-label="重试任务统计"
                        title={taskCount.message}
                        onClick={() => setTaskStatsReload((value) => value + 1)}
                      >
                        读取失败，重试
                      </Button>
                    )}
                  </span>
                </div>
                <p className="muted">已保留 {project.versions.length} 个项目版本</p>
              </div>
              <div className="overview-tile project-run-stat">
                <h3>
                  最新测试结果
                  <span>
                    {backend && latestRun.status !== 'ready'
                      ? latestRun.status === 'loading'
                        ? '正在读取…'
                        : '读取失败'
                      : (latest?.id.toUpperCase() ?? '暂无执行')}
                  </span>
                </h3>
                {backend && latestRun.status === 'loading' ? (
                  <Spin size="small" aria-label="正在读取最新测试结果" />
                ) : backend && latestRun.status === 'error' ? (
                  <Alert
                    type="error"
                    showIcon
                    title="最新测试结果读取失败"
                    description={latestRun.message}
                    action={
                      <Button
                        size="small"
                        aria-label="重试最新测试结果"
                        onClick={() => setTaskStatsReload((value) => value + 1)}
                      >
                        重试
                      </Button>
                    }
                  />
                ) : (
                  <div className="test-summary">
                    <RatioRing percent={percent} />
                    <div>
                      <p>
                        <i className="legend-dot failed" />
                        其他 <strong>{total - passed}</strong>
                      </p>
                      <p>
                        <i className="legend-dot passed" />
                        通过 <strong>{passed}</strong>
                      </p>
                      <span className="muted">共 {total} 条用例</span>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      </section>
      {project.versions.length ? (
        <>
          <VersionScopePanel
            project={project}
            version={activeVersion}
            endpointOptions={activeEndpointOptions}
            backend={backend}
            actorId={actorId}
            onChange={onChange}
            onOpenEnvironments={backend ? () => setEnvManagerOpen(true) : undefined}
          />
          <div className="project-assets">
          <section className="glass-card asset-panel">
            <header className="asset-heading">
              <h2>
                <FileTextOutlined aria-hidden="true" />
                文档资产
              </h2>
              <div>
                <Segmented
                  size="small"
                  value={docMode}
                  onChange={(value) => setDocMode(value as 'documents' | 'outline')}
                  options={[
                    { label: '文档', value: 'documents' },
                    { label: '目录', value: 'outline' },
                  ]}
                />
                <Select
                  aria-label="文档版本"
                  value={reqVersion}
                  options={versions}
                  onChange={selectRequirementsVersion}
                />
              </div>
            </header>
            <DocumentReader
              key={document?.id ?? reqVersion}
              text={document?.text ?? ''}
              documents={
                docMode === 'documents'
                  ? req.requirements.map((doc) => ({ id: doc.id, name: doc.name }))
                  : undefined
              }
              activeDocumentId={document?.id}
              onSelectDocument={openDocument}
            />
          </section>
          <section className="glass-card asset-panel">
            <header className="asset-heading">
              <h2>
                <ApiOutlined aria-hidden="true" />
                接口资产
              </h2>
              <div>
                <Select
                  aria-label="接口文档版本"
                  value={apiVersion}
                  options={versions}
                  onChange={selectApiVersion}
                />
              </div>
            </header>
            <div className="asset-toolbar">
              <Segmented
                size="small"
                value={view}
                onChange={setView}
                options={['接口列表', '文档原文']}
              />
            </div>
            <div className="api-filters">
              <Input
                aria-label="搜索接口"
                prefix={<SearchOutlined aria-hidden="true" />}
                placeholder="搜索接口路径或说明"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                allowClear
              />
              <Select
                aria-label="筛选请求方法"
                value={method}
                onChange={setMethod}
                options={['全部方法', 'GET', 'POST', 'PATCH', 'PUT', 'DELETE'].map((value) => ({
                  value,
                  label: value,
                }))}
              />
            </div>
            {view === '文档原文' ? (
              <DocumentReader
                text={`# ${String((api.openapi.info as JsonObject)?.title ?? '接口文档')}\n\n${apiEntries(
                  api.openapi,
                )
                  .map(
                    (e) =>
                      `## ${e.method} ${e.path}\n\n${String(e.operation.summary ?? '')}\n\n${pretty(e.operation)}`,
                  )
                  .join('\n\n')}`}
              />
            ) : (
              <div className="api-list">
                {entries.length ? (
                  <Collapse
                    ghost
                    items={entries.map((e) => ({
                      key: `${e.method}${e.path}`,
                      label: (
                        <div className="api-row">
                          <Tag color={e.method === 'GET' ? 'blue' : 'cyan'}>{e.method}</Tag>
                          <code>{e.path}</code>
                          <span>{String(e.operation.summary ?? '')}</span>
                        </div>
                      ),
                      children: (
                        <div className="api-operation">
                          {[
                            ['请求参数', e.operation.parameters],
                            ['请求体', e.operation.requestBody],
                            ['响应示例', e.operation.responses],
                          ].map(([label, value]) => (
                            <div key={String(label)}>
                              <h4>{String(label)}</h4>
                              <pre>{value ? pretty(value) : '无'}</pre>
                            </div>
                          ))}
                        </div>
                      ),
                    }))}
                  />
                ) : (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的接口" />
                )}
              </div>
            )}
          </section>
        </div>
        </>
      ) : (
        <section className="glass-card asset-panel project-empty-state">
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="当前项目还没有版本。新建版本并上传需求文档或接口文档后，即可查看项目资产。"
          >
            <Button
              type="primary"
              icon={<PlusOutlined aria-hidden="true" />}
              onClick={openNewVersion}
            >
              新建版本
            </Button>
          </Empty>
        </section>
      )}
      {backend && (
        <EnvironmentManager
          open={envManagerOpen}
          projectId={project.id}
          projectName={project.name}
          actorId={actorId}
          onClose={() => setEnvManagerOpen(false)}
          onChanged={applyEnvironments}
        />
      )}
      <Modal
        title="修改项目"
        open={edit}
        okText="保存"
        confirmLoading={docBusy || deleteBusy}
        onCancel={() => setEdit(false)}
        onOk={() => form.submit()}
      >
        <Form
          name="edit-project"
          form={form}
          layout="vertical"
          onFinish={async ({
            name,
            baseUrl,
            requirements,
            requirementsName,
            openapi,
          }: {
            name: string
            baseUrl?: string
            requirements?: string
            requirementsName?: string
            openapi?: string
          }) => {
            const nextName = name.trim()
            const requirementText = requirements?.trim()
            const openapiText = openapi?.trim()
            let parsedOpenapi: JsonObject | null = null
            if (!backend && openapiText) {
              try {
                parsedOpenapi = parseOpenapiText(openapiText)
              } catch (error) {
                void message.error(error instanceof Error ? error.message : '接口文档无效')
                return
              }
            }
            setDocBusy(true)
            try {
              if (backend) {
                // 后端版本的文档由 VersionDocumentsManager 按 doc_id 独立管理，
                // 环境地址与钩子统一在“环境配置”里维护，这里只保存项目名称。
                onChange(await updateBackendProject(project, nextName, undefined, actorId))
              } else {
                onChange({
                  ...project,
                  name: nextName,
                  baseUrl: baseUrl ?? project.baseUrl,
                  versions:
                    modalVersion && (requirementText || parsedOpenapi)
                      ? project.versions.map((version) =>
                          version.id !== modalVersion.id
                            ? version
                            : {
                                ...version,
                                requirements: requirementText
                                  ? [
                                      ...version.requirements,
                                      {
                                        id: randomId(),
                                        name: requirementsName?.trim() || `需求文档 ${version.id}`,
                                        text: requirementText,
                                      },
                                    ]
                                  : version.requirements,
                                openapi: parsedOpenapi ?? version.openapi,
                              },
                        )
                      : project.versions,
                  library: {
                    ...project.library,
                    project: { ...project.library.project, name: nextName },
                  },
                })
              }
              setEdit(false)
              setSelectedDocs([])
              void message.success('项目已保存')
            } catch (error) {
              void message.error(error instanceof Error ? error.message : '项目保存失败')
            } finally {
              setDocBusy(false)
            }
          }}
        >
          <Form.Item
            name="name"
            label="项目名称"
            rules={[{ required: true, whitespace: true, message: '请输入项目名称' }]}
          >
            <Input maxLength={60} />
          </Form.Item>
          {!backend && (
            <Form.Item
              name="baseUrl"
              label="被测服务地址"
              rules={[
                { required: true, message: '请输入地址' },
                { type: 'url', message: '请输入完整的 http 或 https 地址' },
              ]}
            >
              <Input />
            </Form.Item>
          )}
          {backend && (
            <p className="muted">
              被测地址、身份变量与执行钩子请在“环境配置”中按环境维护。
            </p>
          )}
          {modalVersion && backend && (
            <VersionDocumentsManager
              project={project}
              version={modalVersion}
              actorId={actorId}
              onChange={onChange}
            />
          )}
          {modalVersion && !backend && (
            <div className="document-manage">
              <h4>文档管理（当前版本 {modalVersion.id}）</h4>
              <p className="muted">
                勾选要删除的文档后点击“确认删除”；下方上传需求文档会追加到当前版本，上传接口文档会替换现有接口文档。
              </p>
              <div className="document-manage-row">
                <Select
                  mode="multiple"
                  aria-label="选择要删除的文档"
                  placeholder="选择要删除的文档（可多选）"
                  value={selectedDocs}
                  onChange={setSelectedDocs}
                  options={documentOptions}
                  allowClear
                  maxTagCount="responsive"
                  disabled={!documentOptions.length || docBusy}
                />
                <Button
                  danger
                  icon={<DeleteOutlined aria-hidden="true" />}
                  disabled={!selectedDocs.length || docBusy}
                  onClick={deleteSelectedDocuments}
                >
                  确认删除
                </Button>
              </div>
              <Upload
                accept=".md,.txt"
                showUploadList={false}
                beforeUpload={async (file) => {
                  form.setFieldsValue({
                    requirements: await file.text(),
                    requirementsName: file.name,
                  })
                  return false
                }}
              >
                <Button
                  size="small"
                  icon={<UploadOutlined aria-hidden="true" />}
                  disabled={docBusy}
                >
                  上传需求文档
                </Button>
              </Upload>
              <Form.Item name="requirements" label="需求文档（可选）">
                <Input.TextArea
                  rows={4}
                  showCount
                  maxLength={REQUIREMENTS_MAX_CHARS}
                  placeholder="粘贴 Markdown 或文本，保存后追加为当前版本的一份需求文档"
                />
              </Form.Item>
              <Upload
                accept=".json"
                showUploadList={false}
                beforeUpload={async (file) => {
                  form.setFieldValue('openapi', await file.text())
                  return false
                }}
              >
                <Button
                  size="small"
                  icon={<UploadOutlined aria-hidden="true" />}
                  disabled={docBusy}
                >
                  上传 OpenAPI JSON
                </Button>
              </Upload>
              <Form.Item name="openapi" label="接口文档 OpenAPI JSON（可选）">
                <Input.TextArea rows={4} placeholder='留空表示不修改；填写时需包含 "paths" 对象' />
              </Form.Item>
            </div>
          )}
          <div className="project-danger">
            <h4>删除项目</h4>
            <p className="muted">删除后，该项目及其版本、文档、用例、任务和会话记录将不可恢复。</p>
            <Button
              danger
              icon={<DeleteOutlined aria-hidden="true" />}
              loading={deleteBusy}
              disabled={docBusy}
              onClick={confirmDeleteProject}
            >
              删除项目
            </Button>
          </div>
        </Form>
      </Modal>
      <Modal
        title="新建项目版本"
        open={newVersion}
        onCancel={() => setNewVersion(false)}
        onOk={() => versionForm.submit()}
      >
        <p className="muted">
          新版本继承当前查看版本的接口文档；需求文档按版本独立保存，不会复制旧版本的需求文档。
        </p>
        <Form
          name="create-project-version"
          form={versionForm}
          layout="vertical"
          onFinish={async ({
            name,
            requirements,
            requirementsName,
            openapi,
            scopeSummary,
          }: {
            name: string
            requirements?: string
            requirementsName?: string
            openapi?: string
            scopeSummary?: string
          }) => {
            const nextName = name.trim()
            if (project.versions.some((v) => v.id === nextName)) {
              void message.error('版本名称已存在')
              return
            }
            const source = project.versions.find((v) => v.id === currentVersion) ?? placeholder
            let nextOpenapi = structuredClone(source.openapi)
            if (openapi?.trim()) {
              try {
                const parsed: unknown = JSON.parse(openapi)
                if (
                  !parsed ||
                  typeof parsed !== 'object' ||
                  Array.isArray(parsed) ||
                  !('paths' in parsed) ||
                  typeof parsed.paths !== 'object' ||
                  !parsed.paths ||
                  Array.isArray(parsed.paths)
                )
                  throw new Error('需要包含 paths 对象的 OpenAPI 文档')
                nextOpenapi = parsed as JsonObject
              } catch (error) {
                void message.error(
                  error instanceof Error ? error.message : '接口文档不是有效的 JSON',
                )
                return
              }
            }
            // 需求文档按版本独立保存：新版本只包含本次提供的需求文档，
            // 不复制旧版本的内容。
            const nextRequirements = requirements?.trim()
              ? [
                  {
                    id: randomId(),
                    name: requirementsName?.trim() || `需求文档 ${nextName}`,
                    text: requirements.trim(),
                  },
                ]
              : []
            const paths = nextOpenapi.paths
            const hasApiAsset =
              !!paths && typeof paths === 'object' && Object.keys(paths).length > 0
            if (!nextRequirements.length && !hasApiAsset) {
              void message.error('版本至少需要一份需求文档或包含接口的 OpenAPI 文档')
              return
            }
            const trimmedScopeSummary = scopeSummary?.trim()
            const next: ProjectVersion = {
              ...structuredClone(source),
              id: nextName,
              createdAt: now(),
              requirements: nextRequirements,
              openapi: nextOpenapi,
              documents: undefined,
              scope: trimmedScopeSummary
                ? { summary: trimmedScopeSummary, in_scope: [], exclusions: [] }
                : undefined,
            }
            let created: ProjectVersion = next
            if (backend) {
              try {
                const view = await addBackendProjectVersion(project, nextName, next, actorId)
                created = versionFromBackend(view, project.name)
              } catch (error) {
                void message.error(error instanceof Error ? error.message : '版本创建失败')
                return
              }
            }
            onChange({
              ...project,
              versions: [created, ...project.versions],
              library: {
                ...project.library,
                project: {
                  ...project.library.project,
                  versions: [
                    { value: next.id, label: next.id },
                    ...project.library.project.versions,
                  ],
                },
              },
            })
            onVersionSelection({
              current: created.id,
              requirements: created.id,
              api: created.id,
            })
            setNewVersion(false)
            void message.success('已创建新的文档版本')
          }}
        >
          <Form.Item
            name="name"
            label="版本名称"
            rules={[{ required: true, whitespace: true, message: '请输入版本名称' }]}
          >
            <Input maxLength={24} placeholder="例如 v1.3" />
          </Form.Item>
          <Upload
            accept=".md,.txt"
            showUploadList={false}
            beforeUpload={async (file) => {
              versionForm.setFieldsValue({
                requirements: await file.text(),
                requirementsName: file.name,
              })
              return false
            }}
          >
            <Button size="small" icon={<UploadOutlined aria-hidden="true" />}>
              上传需求文档
            </Button>
          </Upload>
          <Form.Item name="requirements" label="需求文档（可选）">
            <Input.TextArea
              rows={4}
              showCount
              maxLength={REQUIREMENTS_MAX_CHARS}
              placeholder="粘贴 Markdown 或文本，作为当前版本独立的需求文档"
            />
          </Form.Item>
          <Upload
            accept=".json"
            showUploadList={false}
            beforeUpload={async (file) => {
              versionForm.setFieldValue('openapi', await file.text())
              return false
            }}
          >
            <Button size="small" icon={<UploadOutlined aria-hidden="true" />}>
              上传 OpenAPI JSON
            </Button>
          </Upload>
          <Form.Item name="openapi" label="接口文档 OpenAPI JSON（可选）">
            <Input.TextArea rows={4} placeholder='留空则继承当前版本；填写时需包含 "paths" 对象' />
          </Form.Item>
          <Form.Item name="scopeSummary" label="本轮测试范围简述（可选）">
            <Input.TextArea
              rows={2}
              maxLength={4000}
              placeholder="简述本轮测试范围与目标；详细纳入条目与排除项可在创建后编辑"
            />
          </Form.Item>
        </Form>
      </Modal>
      <Modal
        title="添加成员"
        open={memberDialog === 'add'}
        onCancel={() => setMemberDialog(null)}
        onOk={() => memberForm.submit()}
      >
        <p className="muted">输入已有成员的 ID，确认后加入当前项目。</p>
        <Form name="add-project-member" form={memberForm} layout="vertical" onFinish={addMember}>
          <Form.Item
            name="id"
            label="成员 ID"
            rules={[{ required: true, whitespace: true, message: '请输入成员 ID' }]}
          >
            <Input maxLength={64} placeholder="例如 u-1006" />
          </Form.Item>
        </Form>
      </Modal>
      <Modal
        title="移除成员"
        open={memberDialog === 'remove'}
        onCancel={() => setMemberDialog(null)}
        okText="确认删除"
        okButtonProps={{ danger: true, disabled: !removeMemberId }}
        onOk={removeMember}
      >
        {project.members.length ? (
          <>
            <p className="muted">选择要移出项目的成员。</p>
            <div className="member-pick-list">
              {project.members.map((member) => (
                <button
                  key={member.id}
                  type="button"
                  className={`member-pick ${removeMemberId === member.id ? 'is-selected' : ''}`}
                  onClick={() => setRemoveMemberId(member.id)}
                >
                  <span className="member-avatar">{member.name.slice(0, 1)}</span>
                  <span className="member-text">
                    <span className="member-name">{member.name}</span>
                    <span className="member-email">{member.email || '未提供邮箱'}</span>
                  </span>
                  <span className="member-id">{member.id}</span>
                </button>
              ))}
            </div>
          </>
        ) : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="项目中暂无成员" />
        )}
      </Modal>
    </div>
  )
}
