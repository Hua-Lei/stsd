import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { copyText } from '../utils/browser'
import {
  Alert,
  App,
  Button,
  Checkbox,
  Collapse,
  Descriptions,
  Dropdown,
  Empty,
  Form,
  Input,
  Modal,
  Radio,
  Select,
  Segmented,
  Space,
  Spin,
  Table,
  Tag,
  Tooltip,
  Tree,
} from 'antd'
import type { TableColumnsType, TreeDataNode } from 'antd'
import {
  CloseOutlined,
  CopyOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EditOutlined,
  FileTextOutlined,
  FolderOpenOutlined,
  FolderOutlined,
  LockOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
  RobotOutlined,
  SearchOutlined,
  SettingOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons'
import type { DemoRun, ProjectWorkspace, RunCheck, RunItem } from '../types/platform'
import { isBackendProject } from '../types/platform'
import type { LocalTask } from '../types/library'
import type { HttpTraceView, TaskLoadState } from '../features/task/types'
import {
  httpOutcomeMeta,
  httpPhaseLabels,
  outcomeKindMeta,
  resolveHttpOutcome,
  resolveOutcomeKind,
} from '../features/task/outcome'
import { addTaskItems, createTask, getRevisionTraces, getRun } from '../features/task/api'
import { toDemoRun } from '../features/task/sync'
import { listProjectEnvironments, type ProjectEnvironmentView } from '../features/access/api'
import { PerfMetricsPanel } from '../components/PerfMetricsPanel'
import {
  generateRunReport,
  getRunReport,
  getRunReportStatus,
  listAnalyses,
} from '../features/analysis/api'
import { CategoryTag } from '../features/analysis/presentation'
import { statusLabel } from '../features/analysis/labels'
import type { AnalysisSummary, AnalysisView, RunReportStatusView, RunReportView } from '../features/analysis/types'
import AnalysisPanel from '../components/AnalysisPanel'
import RunCompareModal from '../components/RunCompareModal'
import MarkdownText from '../components/MarkdownText'
import { downloadJson } from '../features/library/workspace'
import {
  loadFrozenCandidates,
  localFrozenCandidates,
  type FrozenCandidate,
} from '../features/library/candidates'
import {
  defaultExpandedResultGroups,
  groupRunResultsFailureFirst,
  groupRunsByTask,
  groupTasksByVersion,
  orderRunResultsFailureFirst,
} from '../features/task/grouping'
import RevisionPinPicker from '../components/RevisionPinPicker'
type ResultStatus = RunItem['status'] | RunCheck['status']
const DEFAULT_EXPANDED_GROUP_LIMIT = 3
const SEARCH_EXPANDED_GROUP_LIMIT = 5
const LIST_PAGINATION = {
  pageSize: 20,
  size: 'small' as const,
  showSizeChanger: false,
  hideOnSinglePage: true,
}
const DETAIL_PAGINATION = {
  pageSize: 25,
  size: 'small' as const,
  showSizeChanger: false,
  hideOnSinglePage: true,
}
const resultLabels: Record<ResultStatus, string> = {
  passed: '通过',
  failed: '失败',
  error: '错误',
  not_run: '未运行',
  skipped: '跳过',
}
export function ResultTag({ status }: { status: ResultStatus }) {
  return (
    <Tag
      color={
        status === 'passed'
          ? 'success'
          : status === 'failed'
            ? 'error'
            : status === 'error'
              ? 'orange'
              : status === 'skipped'
                ? 'purple'
                : 'default'
      }
    >
      {resultLabels[status]}
    </Tag>
  )
}
/** 把后端时间统一显示为本地时区的 YYYY/MM/DD HH:mm:ss。 */
function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}
function checkSummary(checks?: RunCheck[]) {
  if (!checks?.length) return ''
  const passed = checks.filter((check) => check.status === 'passed').length
  return `${passed}/${checks.length}`
}
function formatHeaders(headers: Record<string, string>) {
  const entries = Object.entries(headers)
  return entries.length ? entries.map(([key, value]) => `${key}: ${value}`).join('\n') : '（无）'
}
interface TraceState {
  status: 'idle' | 'loading' | 'ready' | 'error'
  items: HttpTraceView[]
  message?: string
}
function runCounts(run: DemoRun) {
  return {
    passed: run.counts?.passed ?? run.results.filter((r) => r.status === 'passed').length,
    failed: run.counts?.failed ?? run.results.filter((r) => r.status === 'failed').length,
    error: run.counts?.error ?? run.results.filter((r) => r.status === 'error').length,
    not_run: run.counts?.not_run ?? run.results.filter((r) => r.status === 'not_run').length,
  }
}
function downloadMarkdown(fileName: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/markdown;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = fileName
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
interface RegressionCase {
  id: string
  name: string
  revision: number
  status?: RunItem['status']
}
interface RegressionSource {
  kind: 'task' | 'run'
  name: string
  projectVersion: string
  all: RegressionCase[]
  failed: RegressionCase[]
  envId?: string | null
  sourceTaskId?: string | null
  sourceRunId?: string | null
}
interface Props {
  project: ProjectWorkspace
  actorId: string
  targetId?: string
  loadState: TaskLoadState
  runsError?: string
  onReload: () => void
  onCreate: () => void
  onRun: (id: string) => void
  onAnalyze: (run: DemoRun) => void
  onCase: (id: string) => void
  onRenameTask: (taskId: string, title: string) => void
  onLockTask: (taskId: string) => void
  onAddItems: (taskId: string, testpointIds: string[], pinVersions?: Record<string, number>) => void
  onRemoveItems: (taskId: string, testpointIds: string[]) => void
  onSetTaskEnvironment: (taskId: string, envId: string | null) => void
  onLoadRun: (runId: string) => void
}
export default function TasksPage({
  project,
  actorId,
  targetId,
  loadState,
  runsError,
  onReload,
  onCreate,
  onRun,
  onAnalyze,
  onCase,
  onRenameTask,
  onLockTask,
  onAddItems,
  onRemoveItems,
  onSetTaskEnvironment,
  onLoadRun,
}: Props) {
  const targetRun = project.runs.find((r) => r.id === targetId),
    [tab, setTab] = useState(targetRun ? '执行记录' : '任务'),
    [taskId, setTaskId] = useState(targetRun ? '' : (targetId ?? '')),
    [runId, setRunId] = useState(targetRun?.id ?? ''),
    [query, setQuery] = useState(''),
    [status, setStatus] = useState('all'),
    [taskFilter, setTaskFilter] = useState('all'),
    [listMode, setListMode] = useState<'grouped' | 'flat'>('grouped'),
    [resultViewMode, setResultViewMode] = useState<'grouped' | 'flat'>('grouped'),
    [taskExpandedByProject, setTaskExpandedByProject] = useState<Record<string, string[]>>({}),
    [runExpandedByProject, setRunExpandedByProject] = useState<Record<string, string[]>>({}),
    [resultExpandedByRun, setResultExpandedByRun] = useState<Record<string, string[]>>({}),
    [selected, setSelected] = useState<React.Key[]>([]),
    [itemId, setItemId] = useState(''),
    [detailView, setDetailView] = useState<'parsed' | 'raw'>('parsed'),
    [config, setConfig] = useState(false),
    [edit, setEdit] = useState(false),
    [add, setAdd] = useState(false),
    [newPoints, setNewPoints] = useState<string[]>([]),
    [addPins, setAddPins] = useState<Record<string, number>>({}),
    [candidates, setCandidates] = useState<FrozenCandidate[]>([]),
    [candidatesLoading, setCandidatesLoading] = useState(false),
    [candidatesError, setCandidatesError] = useState(''),
    [removeIds, setRemoveIds] = useState<React.Key[]>([]),
    [traceState, setTraceState] = useState<TraceState>({ status: 'idle', items: [] }),
    [analyses, setAnalyses] = useState<AnalysisSummary[]>([]),
    [triageItem, setTriageItem] = useState<RunItem | null>(null),
    [triageVisible, setTriageVisible] = useState(false),
    [listOpen, setListOpen] = useState(false),
    [reportBusy, setReportBusy] = useState(false),
    [report, setReport] = useState<RunReportView | null>(null),
    [reportOpen, setReportOpen] = useState(false),
    [taskEnvs, setTaskEnvs] = useState<ProjectEnvironmentView[]>([]),
    [regSource, setRegSource] = useState<RegressionSource | null>(null),
    [regMode, setRegMode] = useState<'all' | 'failed'>('all'),
    [regTitle, setRegTitle] = useState(''),
    [regEnvId, setRegEnvId] = useState(''),
    [regVersion, setRegVersion] = useState(''),
    [regRevisionMode, setRegRevisionMode] = useState<'pinned' | 'latest'>('pinned'),
    [regSelected, setRegSelected] = useState<string[]>([]),
    [regBusy, setRegBusy] = useState(false),
    [regError, setRegError] = useState(''),
    [compareState, setCompareState] = useState<{
      open: boolean
      baseId?: string
      targetId?: string
    }>({ open: false }),
    [form] = Form.useForm(),
    { message, modal } = App.useApp(),
    requestedRuns = useRef(new Set<string>())
  const backend = isBackendProject(project),
    task = project.library.tasks.find((t) => t.id === taskId),
    run = project.runs.find((r) => r.id === runId),
    runSourceTask = run
      ? project.library.tasks.find((item) => item.id === run.taskId)
      : undefined,
    detail = tab === '任务' ? !!task : !!run,
    runResultGroups = useMemo(
      () => groupRunResultsFailureFirst(run?.results ?? []),
      [run?.results],
    ),
    orderedRunResults = useMemo(
      () => orderRunResultsFailureFirst(run?.results ?? []),
      [run?.results],
    ),
    item = run?.results.find((r) => r.id === itemId) ?? orderedRunResults[0],
    { latestRunByTaskId, runningTaskIds } = useMemo(() => {
      const latest = new Map<string, DemoRun>()
      const running = new Set<string>()
      for (const r of project.runs) {
        if (!latest.has(r.taskId)) latest.set(r.taskId, r)
        if (r.status === 'running') running.add(r.taskId)
      }
      return { latestRunByTaskId: latest, runningTaskIds: running }
    }, [project.runs]),
    runsForCurrentTask = useMemo(
      () => (task ? project.runs.filter((r) => r.taskId === task.id) : []),
      [project.runs, task],
    ),
    analysisByKey = useMemo(() => {
      const map = new Map<string, AnalysisSummary>()
      if (!run?.id) return map
      for (const entry of analyses) {
        if (entry.run_id === run.id) {
          map.set(`${entry.testpoint_id}:${entry.revision_ver}`, entry)
        }
      }
      return map
    }, [analyses, run?.id]),
    triageable = run?.results.filter((result) => result.status !== 'passed') ?? [],
    triaged = triageable.filter((result) =>
      analysisByKey.has(`${result.id}:${result.revision}`),
    ).length
  useEffect(() => {
    if (!backend || !project.id) {
      setTaskEnvs([])
      return
    }
    let cancelled = false
    void listProjectEnvironments(project.id)
      .then((view) => {
        if (!cancelled) setTaskEnvs(view.environments)
      })
      .catch(() => {
        if (!cancelled) setTaskEnvs([])
      })
    return () => {
      cancelled = true
    }
  }, [backend, project.id])
  useEffect(() => {
    if (!run || run.status !== 'done' || run.results.length) return
    if (requestedRuns.current.has(run.id)) return
    requestedRuns.current.add(run.id)
    onLoadRun(run.id)
  }, [run, onLoadRun])
  useEffect(() => {
    if (!backend || !run?.id) {
      setAnalyses([])
      return
    }
    let cancelled = false
    listAnalyses(project.id, { run_id: run.id, limit: 200 })
      .then((items) => {
        if (!cancelled) setAnalyses(items)
      })
      .catch(() => {
        if (!cancelled) setAnalyses([])
      })
    return () => {
      cancelled = true
    }
  }, [backend, project.id, run?.id])
  useEffect(() => {
    setTriageVisible(false)
    setListOpen(false)
    setReportOpen(false)
    setReport(null)
  }, [run?.id, taskId, tab])
  const analysisFor = useCallback(
    (row: RunItem) => analysisByKey.get(`${row.id}:${row.revision}`),
    [analysisByKey],
  )
  const openTriage = useCallback((row: RunItem) => {
    setItemId(row.id)
    setTraceState({ status: 'idle', items: [] })
    setTriageItem(row)
    setListOpen(false)
    setTriageVisible(true)
  }, [])
  function closeTriage() {
    setTriageVisible(false)
    setListOpen(false)
  }
  function upsertAnalysis(view: AnalysisView) {
    setAnalyses((previous) => [
      view,
      ...previous.filter((item) => item.analysis_id !== view.analysis_id),
    ])
  }
  function selectItem(next: RunItem) {
    setItemId(next.id)
    setTraceState({ status: 'idle', items: [] })
    if (triageVisible) setTriageItem(next)
  }
  async function loadTraces() {
    if (!run || !item) return
    setTraceState({ status: 'loading', items: [] })
    try {
      const items = await getRevisionTraces(run.id, item.id, item.revision)
      setTraceState({ status: 'ready', items })
    } catch (error) {
      setTraceState({
        status: 'error',
        items: [],
        message: error instanceof Error ? error.message : '读取 HTTP 流量失败',
      })
    }
  }
  function reportError(error: unknown) {
    void message.error(error instanceof Error ? error.message : 'AI 分析报告处理失败')
  }
  async function downloadExistingReport() {
    if (!run) return
    setReportBusy(true)
    try {
      const report = await getRunReport(project.id, run.id)
      downloadMarkdown(report.file_name, report.content)
      if (report.stale) {
        void message.warning('研判已变化，已导出并标注为过期的旧报告')
      } else {
        void message.success('已导出 AI 分析报告')
      }
    } catch (error) {
      reportError(error)
    } finally {
      setReportBusy(false)
    }
  }
  async function generateReport() {
    if (!run) return
    setReportBusy(true)
    try {
      const report = await generateRunReport(project.id, run.id, actorId)
      downloadMarkdown(report.file_name, report.content)
      void message.success('已生成并下载 AI 分析报告')
    } catch (error) {
      reportError(error)
    } finally {
      setReportBusy(false)
    }
  }
  function showPendingModal(status: RunReportStatusView) {
    modal.info({
      title: '还有用例未完成研判',
      width: 520,
      content: (
        <div>
          <p>生成 AI 分析报告前，需要确认全部未通过用例的研判。</p>
          <p className="muted">
            已确认 {status.confirmed_count}/{status.required_count}。
          </p>
          <ul>
            {status.pending.map((item) => (
              <li key={`${item.testpoint_id}-${item.revision_ver}`}>
                {item.testpoint_name || item.testpoint_id}
                <span className="muted">
                  {' '}· r{item.revision_ver} ·{' '}
                  {resultLabels[item.result_status as ResultStatus] ?? item.result_status}
                  {item.reason === 'draft' ? ' · 研判未确认' : ' · 未研判'}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ),
    })
  }
  async function showAiAnalysis() {
    if (!run) return
    setReportBusy(true)
    try {
      const status = await getRunReportStatus(project.id, run.id)
      if (status.has_report) {
        const existing = await getRunReport(project.id, run.id)
        setReport(existing)
        setReportOpen(true)
        return
      }
      if (status.pending.length) {
        showPendingModal(status)
        return
      }
      const generated = await generateRunReport(project.id, run.id, actorId)
      setReport(generated)
      setReportOpen(true)
    } catch (error) {
      reportError(error)
    } finally {
      setReportBusy(false)
    }
  }
  async function regenerateReport() {
    if (!run) return
    setReportBusy(true)
    try {
      const status = await getRunReportStatus(project.id, run.id)
      if (status.pending.length) {
        showPendingModal(status)
        return
      }
      const next = await generateRunReport(project.id, run.id, actorId)
      setReport(next)
      void message.success('已重新生成 AI 分析报告')
    } catch (error) {
      reportError(error)
    } finally {
      setReportBusy(false)
    }
  }
  async function requestRunReport() {
    if (!run) return
    setReportBusy(true)
    try {
      const status = await getRunReportStatus(project.id, run.id)
      if (status.has_report && status.pending.length) {
        modal.confirm({
          title: '仍有用例未确认研判',
          content: `还有 ${status.pending.length} 条未通过用例未确认研判，不能重新生成报告。可以导出之前生成的旧报告，旧报告会标注为过期。`,
          okText: '导出旧报告',
          cancelText: '关闭',
          onOk: () => downloadExistingReport(),
        })
        return
      }
      if (status.pending.length) {
        showPendingModal(status)
        return
      }
      if (!status.has_report) {
        await generateReport()
        return
      }
      modal.confirm({
        title: '已有 AI 分析报告',
        content: status.stale
          ? '报告生成后研判已发生变化，旧报告会标注为过期。可以导出旧报告，或按当前研判重新生成。'
          : '这次运行已生成过 AI 分析报告。可以导出旧报告，或重新生成。',
        okText: '重新生成',
        cancelText: '导出旧报告',
        onOk: () => generateReport(),
        onCancel: () => {
          void downloadExistingReport()
        },
      })
    } catch (error) {
      reportError(error)
    } finally {
      setReportBusy(false)
    }
  }
  async function resolveRegressionEnvs(preferred?: string | null) {
    try {
      const view = await listProjectEnvironments(project.id)
      setTaskEnvs(view.environments)
      const match =
        preferred && view.environments.some((env) => env.id === preferred)
          ? preferred
          : view.default_env_id || view.environments[0]?.id || ''
      setRegEnvId(match)
    } catch {
      setRegEnvId(preferred ?? '')
    }
  }
  async function openRegressionFromTask() {
    if (!task) return
    const all: RegressionCase[] = (task.snapshots ?? []).map((item) => ({
      id: item.id,
      name: item.name,
      revision: item.revision,
    }))
    const latest = latestRunByTaskId.get(task.id)
    let failed: RegressionCase[] = []
    if (latest) {
      let results = latest.results
      if (!results.length && latest.status === 'done' && backend) {
        try {
          results = toDemoRun(await getRun(latest.id)).results
        } catch {
          results = []
        }
      }
      failed = results
        .filter((item) => item.status === 'failed' || item.status === 'error')
        .map((item) => ({
          id: item.id,
          name: item.name,
          revision: item.revision,
          status: item.status,
        }))
    }
    setRegError(all.length ? '' : '原任务没有可复制的用例')
    const sourceVersion = task.projectVersion ?? project.versions[0]?.id ?? ''
    setRegSource({
      kind: 'task',
      name: task.name,
      projectVersion: sourceVersion,
      all,
      failed,
      envId: task.envId ?? null,
      sourceTaskId: task.id,
      sourceRunId: null,
    })
    setRegMode('all')
    setRegVersion(sourceVersion)
    setRegRevisionMode('pinned')
    setRegTitle(`${task.name}-回归`)
    setRegSelected(failed.map((item) => item.id))
    setRegBusy(false)
    await resolveRegressionEnvs(task.envId ?? null)
  }
  async function openRegressionFromRun() {
    if (!run) return
    let full = run
    if (!full.results.length) {
      try {
        full = toDemoRun(await getRun(run.id))
      } catch (error) {
        void message.error(error instanceof Error ? error.message : '读取执行记录失败')
        return
      }
    }
    const all: RegressionCase[] = full.results.map((item) => ({
      id: item.id,
      name: item.name,
      revision: item.revision,
    }))
    const failed: RegressionCase[] = full.results
      .filter((item) => item.status === 'failed' || item.status === 'error')
      .map((item) => ({
        id: item.id,
        name: item.name,
        revision: item.revision,
        status: item.status,
      }))
    const sourceTask = project.library.tasks.find((item) => item.id === run.taskId)
    setRegError(all.length ? '' : '该次执行没有可复制的用例')
    setRegSource({
      kind: 'run',
      name: full.taskName,
      projectVersion: full.projectVersion,
      all,
      failed,
      envId: sourceTask?.envId ?? null,
      sourceTaskId: run.taskId,
      sourceRunId: run.id,
    })
    setRegMode('all')
    setRegVersion(full.projectVersion || project.versions[0]?.id || '')
    setRegRevisionMode('pinned')
    setRegTitle(`${full.taskName}-回归`)
    setRegSelected(failed.map((item) => item.id))
    setRegBusy(false)
    await resolveRegressionEnvs(sourceTask?.envId ?? null)
  }
  async function createRegression() {
    if (!regSource) return
    const title = regTitle.trim()
    if (!title) {
      void message.error('请输入任务名称')
      return
    }
    const cases =
      regMode === 'all'
        ? regSource.all
        : regSource.failed.filter((item) => regSelected.includes(item.id))
    if (!cases.length) {
      void message.error('没有可复制的用例')
      return
    }
    const projectVersion =
      regVersion || regSource.projectVersion || project.versions[0]?.id || ''
    if (!projectVersion) {
      void message.error('来源缺少项目版本')
      return
    }
    setRegBusy(true)
    setRegError('')
    try {
      const created = await createTask(
        project.id,
        projectVersion,
        title,
        regEnvId || undefined,
        {
          sourceTaskId: regSource.sourceTaskId ?? undefined,
          sourceRunId: regSource.sourceRunId ?? undefined,
        },
      )
      const pins: Record<string, number> = {}
      for (const item of cases) pins[item.id] = item.revision
      let rejected = 0
      if (Object.keys(pins).length) {
        const added =
          regRevisionMode === 'pinned'
            ? await addTaskItems(project.id, created.task_id, Object.keys(pins), pins)
            : await addTaskItems(project.id, created.task_id, Object.keys(pins))
        rejected = added.rejected?.length ?? 0
      }
      setRegSource(null)
      setTab('任务')
      setTaskId(created.task_id)
      onReload()
      void message.success(
        rejected
          ? `回归任务已创建为草稿（${rejected} 条用例不可用被跳过）`
          : `回归任务已创建为草稿，共 ${cases.length} 条用例`,
      )
    } catch (error) {
      setRegError(error instanceof Error ? error.message : '回归任务创建失败')
    } finally {
      setRegBusy(false)
    }
  }
  function lock() {
    if (!task) return
    if (!task.snapshots?.length) {
      void message.warning('请先添加已冻结的用例修订')
      return
    }
    modal.confirm({
      title: '锁定任务清单？',
      content: '锁定后清单及引用的修订不再修改，可以反复执行并查看每次的独立记录。',
      okText: '确认锁定',
      onOk: () => onLockTask(task.id),
    })
  }
  async function openAdd() {
    setNewPoints([])
    setAddPins({})
    setCandidates([])
    setCandidatesError('')
    setAdd(true)
    if (!backend) {
      setCandidates(localFrozenCandidates(project.library))
      return
    }
    setCandidatesLoading(true)
    try {
      setCandidates(await loadFrozenCandidates(project.id))
    } catch (error) {
      setCandidatesError(error instanceof Error ? error.message : '读取用例库失败')
    } finally {
      setCandidatesLoading(false)
    }
  }
  const addedIds = new Set(task?.pointIds ?? []),
    candidateTree = candidateNodes(candidates, addedIds),
    candidateIds = new Set(collectCandidateIds(candidates)),
    selectedCandidatePoints = useMemo(
      () => candidatePoints(candidates, new Set(newPoints)),
      [candidates, newPoints],
    )
  function showRun(id: string) {
    setRunId(id)
    setItemId('')
    setTraceState({ status: 'idle', items: [] })
    setTab('执行记录')
  }
  const normalizedQuery = query.trim().toLowerCase()
  const filteredTasks = useMemo(
    () =>
      project.library.tasks.filter((t) => {
        const matchQuery =
          !normalizedQuery ||
          `${t.name} ${t.projectVersion ?? ''}`.toLowerCase().includes(normalizedQuery)
        return matchQuery && (status === 'all' || t.status === status)
      }),
    [project.library.tasks, normalizedQuery, status],
  )
  const taskGroups = useMemo(() => groupTasksByVersion(filteredTasks), [filteredTasks])
  const taskNameById = useMemo(
    () => new Map(project.library.tasks.map((t) => [t.id, t.name])),
    [project.library.tasks],
  )
  const filteredRuns = useMemo(
    () =>
      project.runs.filter((r) => {
        const matchQuery =
          !normalizedQuery ||
          `${r.taskName} ${r.id} ${r.projectVersion ?? ''}`.toLowerCase().includes(normalizedQuery)
        return matchQuery && (taskFilter === 'all' || r.taskId === taskFilter)
      }),
    [project.runs, normalizedQuery, taskFilter],
  )
  const runGroups = useMemo(
    () => groupRunsByTask(filteredRuns, taskNameById),
    [filteredRuns, taskNameById],
  )
  const expandLimit = normalizedQuery ? SEARCH_EXPANDED_GROUP_LIMIT : DEFAULT_EXPANDED_GROUP_LIMIT
  const storedTaskExpanded = taskExpandedByProject[project.id]
  const activeTaskGroupKeys = useMemo(() => {
    const valid = new Set(taskGroups.map((group) => group.key))
    if (storedTaskExpanded !== undefined) {
      return storedTaskExpanded.filter((key) => valid.has(key))
    }
    const keys = taskGroups.slice(0, expandLimit).map((group) => group.key)
    if (taskId) {
      const owner = taskGroups.find((group) => group.items.some((t) => t.id === taskId))
      if (owner && !keys.includes(owner.key)) keys.push(owner.key)
    }
    return keys
  }, [taskGroups, storedTaskExpanded, expandLimit, taskId])
  const storedRunExpanded = runExpandedByProject[project.id]
  const activeRunGroupKeys = useMemo(() => {
    const valid = new Set(runGroups.map((group) => group.key))
    if (storedRunExpanded !== undefined) {
      return storedRunExpanded.filter((key) => valid.has(key))
    }
    const keys = runGroups.slice(0, expandLimit).map((group) => group.key)
    if (runId) {
      const owner = runGroups.find((group) => group.items.some((r) => r.id === runId))
      if (owner && !keys.includes(owner.key)) keys.push(owner.key)
    }
    return keys
  }, [runGroups, storedRunExpanded, expandLimit, runId])
  const allTaskGroupsExpanded =
    taskGroups.length > 0 && activeTaskGroupKeys.length === taskGroups.length
  const allRunGroupsExpanded =
    runGroups.length > 0 && activeRunGroupKeys.length === runGroups.length
  const taskColumns = useMemo<TableColumnsType<LocalTask>>(
    () => [
      {
        title: '编号',
        dataIndex: 'id',
        width: 95,
        render: (id: string) => <code title={id}>{id.length > 15 ? id.slice(0, 8) : id}</code>,
      },
      { title: '名称', dataIndex: 'name', ellipsis: true },
      { title: '项目版本', dataIndex: 'projectVersion', width: 95 },
      {
        title: '清单状态',
        dataIndex: 'status',
        width: 90,
        render: (s: string) => (
          <Tag color={s === 'locked' ? 'blue' : 'default'}>
            {s === 'locked' ? '已冻结' : '可编辑'}
          </Tag>
        ),
      },
      { title: '用例', width: 60, render: (_: unknown, t: LocalTask) => t.snapshots?.length ?? 0 },
      {
        title: '最近通过',
        width: 85,
        render: (_: unknown, t: LocalTask) => {
          const last = latestRunByTaskId.get(t.id)
          return last
            ? `${runCounts(last).passed}/${last.counts?.total ?? last.results.length}`
            : '—'
        },
      },
    ],
    [latestRunByTaskId],
  )
  const groupedTaskColumns = useMemo(
    () => taskColumns.filter((col) => ('dataIndex' in col ? col.dataIndex !== 'projectVersion' : true)),
    [taskColumns],
  )
  const runColumns = useMemo<TableColumnsType<DemoRun>>(
    () => [
      {
        title: '执行编号',
        dataIndex: 'id',
        width: 135,
        render: (id: string) => (
          <code title={id}>{id.length > 14 ? `${id.slice(0, 12)}…` : id}</code>
        ),
      },
      { title: '所属任务', dataIndex: 'taskName', width: 180, ellipsis: true },
      {
        title: '记录时间',
        dataIndex: 'createdAt',
        width: 155,
        render: (value: string) => formatDateTime(value),
      },
      {
        title: '总数',
        width: 55,
        render: (_: unknown, r: DemoRun) => r.counts?.total ?? r.results.length,
      },
      ...(['passed', 'failed', 'error', 'not_run'] as const).map((s) => ({
        title: resultLabels[s],
        width: 58,
        render: (_: unknown, r: DemoRun) => runCounts(r)[s],
      })),
    ],
    [],
  )
  const groupedRunColumns = useMemo(
    () => runColumns.filter((col) => ('dataIndex' in col ? col.dataIndex !== 'taskName' : true)),
    [runColumns],
  )
  const runResultColumns = useMemo<TableColumnsType<RunItem>>(
    () => [
      {
        title: '编号',
        dataIndex: 'id',
        width: 90,
        render: (id: string) => (
          <code title={id}>{id.length > 15 ? id.slice(0, 8) : id}</code>
        ),
      },
      { title: '名称', dataIndex: 'name', ellipsis: true },
      {
        title: '修订',
        dataIndex: 'revision',
        width: 52,
        render: (r: number) => `r${r}`,
      },
      {
        title: '结果',
        dataIndex: 'status',
        width: 72,
        render: (s: RunItem['status']) => <ResultTag status={s} />,
      },
      {
        title: '交互分类',
        width: 88,
        render: (_: unknown, row: RunItem) => {
          const kind = resolveOutcomeKind(row)
          const meta = outcomeKindMeta[kind]
          return (
            <Tooltip title={row.outcomeReason || meta.description}>
              <Tag color={meta.color} style={{ marginInlineEnd: 0 }}>
                {meta.label}
              </Tag>
            </Tooltip>
          )
        },
      },
      {
        title: '检查项',
        dataIndex: 'checks',
        width: 72,
        render: (_: unknown, row: RunItem) =>
          row.checks?.length ? checkSummary(row.checks) : '—',
      },
      {
        title: '流量',
        dataIndex: 'traceCount',
        width: 68,
        render: (_: unknown, row: RunItem) =>
          row.traceCount ? `${row.traceCount} 条` : '—',
      },
      {
        title: '研判',
        width: 115,
        render: (_: unknown, row: RunItem) => {
          if (row.status === 'passed') {
            return <span className="muted">无需研判</span>
          }
          const analysis = analysisFor(row)
          return (
            <Button
              size="small"
              type="text"
              onClick={(event) => {
                event.stopPropagation()
                openTriage(row)
              }}
            >
              {analysis ? (
                <>
                  <CategoryTag category={analysis.category} />
                  <span className="muted">{statusLabel(analysis.status)}</span>
                </>
              ) : (
                <Tag>未研判</Tag>
              )}
            </Button>
          )
        },
      },
    ],
    [analysisFor, openTriage],
  )
  const groupedRunResultColumns = useMemo(
    () => runResultColumns.filter((col) => ('dataIndex' in col ? col.dataIndex !== 'status' : true)),
    [runResultColumns],
  )
  const defaultResultKeys = useMemo(
    () => defaultExpandedResultGroups(runResultGroups),
    [runResultGroups],
  )
  const currentRunKey = run ? `${run.id}:${run.results.length}` : ''
  const activeResultGroupKeys =
    currentRunKey && resultExpandedByRun[currentRunKey]
      ? resultExpandedByRun[currentRunKey]
      : defaultResultKeys
  const allResultGroupsExpanded =
    runResultGroups.length > 0 && activeResultGroupKeys.length === runResultGroups.length
  if (backend && loadState.status !== 'ready')
    return (
      <div className="tasks-page">
        <section className="glass-card task-load-state">
          {loadState.status === 'loading' ? (
            <>
              <Spin size="large" />
              <p className="muted">正在读取任务…</p>
            </>
          ) : (
            <Alert
              type="error"
              showIcon
              title="任务加载失败"
              description={loadState.message}
              action={<Button onClick={onReload}>重试</Button>}
            />
          )}
        </section>
      </div>
    )
  return (
    <div className="tasks-page">
      <div className="page-title-row">
        <div>
          <span className="eyebrow">TASKS & EXECUTIONS</span>
          <h1>任务与结果</h1>
        </div>
        <Segmented
          value={tab}
          options={['任务', '执行记录']}
          onChange={(v) => {
            setTab(v)
            setQuery('')
          }}
        />
      </div>
      <div
        className={`tasks-split ${detail ? 'has-detail' : ''} ${
          triageVisible ? 'is-triaging' : ''
        } ${triageVisible && listOpen ? 'is-list-open' : ''}`}
      >
        <section
          className="glass-card task-list-panel"
          aria-hidden={triageVisible && !listOpen}
        >
          <header className="task-list-heading">
            <div className="task-list-title-row">
              <h2>
                {tab === '任务' ? '任务' : '执行记录'}{' '}
                <span className="count-pill">
                  {tab === '任务' ? project.library.tasks.length : project.runs.length}
                </span>
              </h2>
              <Space size={6} wrap>
                {listMode === 'grouped' &&
                  (tab === '任务' ? taskGroups.length > 1 : runGroups.length > 1) && (
                    <Button
                      size="small"
                      type="text"
                      onClick={() => {
                        if (tab === '任务') {
                          const next = allTaskGroupsExpanded ? [] : taskGroups.map((g) => g.key)
                          setTaskExpandedByProject((prev) => ({ ...prev, [project.id]: next }))
                        } else {
                          const next = allRunGroupsExpanded ? [] : runGroups.map((g) => g.key)
                          setRunExpandedByProject((prev) => ({ ...prev, [project.id]: next }))
                        }
                      }}
                    >
                      {(tab === '任务' ? allTaskGroupsExpanded : allRunGroupsExpanded)
                        ? '全部折叠'
                        : '全部展开'}
                    </Button>
                  )}
                <Segmented
                  size="small"
                  value={listMode}
                  onChange={(value) => setListMode(value as 'grouped' | 'flat')}
                  options={[
                    { value: 'grouped', label: '分组' },
                    { value: 'flat', label: '列表' },
                  ]}
                />
              </Space>
            </div>
            <div className="table-tools">
              <Input
                aria-label="搜索任务或执行"
                prefix={<SearchOutlined aria-hidden="true" />}
                value={query}
                onChange={(e) => {
                  const nextValue = e.target.value
                  const wasEmpty = query.trim().length === 0
                  const willBeEmpty = nextValue.trim().length === 0
                  setQuery(nextValue)
                  if (wasEmpty !== willBeEmpty) {
                    setTaskExpandedByProject((prev) => {
                      if (!(project.id in prev)) return prev
                      const next = { ...prev }
                      delete next[project.id]
                      return next
                    })
                    setRunExpandedByProject((prev) => {
                      if (!(project.id in prev)) return prev
                      const next = { ...prev }
                      delete next[project.id]
                      return next
                    })
                  }
                }}
                allowClear
                placeholder={tab === '任务' ? '搜索任务名称' : '搜索执行编号或任务'}
              />
              {tab === '任务' ? (
                <>
                  <Select
                    aria-label="任务状态"
                    value={status}
                    onChange={setStatus}
                    options={[
                      { value: 'all', label: '全部状态' },
                      { value: 'draft', label: '可编辑' },
                      { value: 'locked', label: '已冻结' },
                    ]}
                  />
                  <Button
                    type="primary"
                    icon={<PlusOutlined aria-hidden="true" />}
                    onClick={onCreate}
                  >
                    添加任务
                  </Button>
                </>
              ) : (
                <>
                  <Select
                    aria-label="执行记录任务筛选"
                    value={taskFilter}
                    onChange={setTaskFilter}
                    options={[
                      { value: 'all', label: '全部任务' },
                      ...project.library.tasks.map((t) => ({ value: t.id, label: t.name })),
                    ]}
                  />
                  <Button
                    icon={<ReloadOutlined aria-hidden="true" />}
                    onClick={() => void message.success('已读取最新的本地执行记录')}
                  >
                    刷新
                  </Button>
                  {backend && (
                    <Button
                      icon={<CopyOutlined aria-hidden="true" />}
                      disabled={project.runs.length < 2}
                      onClick={() => setCompareState({ open: true })}
                    >
                      对比执行
                    </Button>
                  )}
                </>
              )}
            </div>
          </header>
          {tab === '任务' ? (
            listMode === 'grouped' ? (
              <div className="grouped-list-scroll">
                {taskGroups.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无符合条件的任务" />
                ) : (
                  <Collapse
                    className="grouped-collapse"
                    destroyOnHidden
                    activeKey={activeTaskGroupKeys}
                    onChange={(keys) => {
                      const next = (Array.isArray(keys) ? keys : [keys]).map(String)
                      setTaskExpandedByProject((prev) => ({ ...prev, [project.id]: next }))
                    }}
                    items={taskGroups.map((group) => {
                      const isOpen = activeTaskGroupKeys.includes(group.key)
                      const groupIds = new Set(group.items.map((t) => t.id))
                      return {
                        key: group.key,
                        label: (
                          <div className="group-header">
                            <span className="group-header-main">
                              {isOpen ? (
                                <FolderOpenOutlined aria-hidden="true" />
                              ) : (
                                <FolderOutlined aria-hidden="true" />
                              )}
                              <span className="group-title" title={group.label}>
                                {group.label}
                              </span>
                              <span className="count-pill">{group.items.length}</span>
                            </span>
                            <span className="group-header-meta">
                              {group.lockedCount > 0 && (
                                <Tag color="blue" style={{ marginInlineEnd: 0 }}>
                                  已冻结 {group.lockedCount}
                                </Tag>
                              )}
                              {group.draftCount > 0 && (
                                <Tag style={{ marginInlineEnd: 0 }}>
                                  可编辑 {group.draftCount}
                                </Tag>
                              )}
                            </span>
                          </div>
                        ),
                        children: (
                          <Table<LocalTask>
                            rowKey="id"
                            size="small"
                            columns={groupedTaskColumns}
                            dataSource={group.items}
                            rowSelection={{
                              selectedRowKeys: selected.filter((key) => groupIds.has(String(key))),
                              onChange: (keys) =>
                                setSelected((prev) => [
                                  ...prev.filter((key) => !groupIds.has(String(key))),
                                  ...keys,
                                ]),
                            }}
                            pagination={LIST_PAGINATION}
                            rowClassName={(t) => (t.id === taskId ? 'selected-table-row' : '')}
                            onRow={(t) => ({
                              onClick: (e) => {
                                if (!(e.target as HTMLElement).closest('.ant-checkbox-wrapper')) {
                                  setTaskId(t.id)
                                  setRemoveIds([])
                                }
                              },
                            })}
                          />
                        ),
                      }
                    })}
                  />
                )}
              </div>
            ) : (
              <Table<LocalTask>
                rowKey="id"
                size="middle"
                columns={taskColumns}
                dataSource={filteredTasks}
                rowSelection={{ selectedRowKeys: selected, onChange: setSelected }}
                pagination={LIST_PAGINATION}
                scroll={{ x: 680 }}
                rowClassName={(t) => (t.id === taskId ? 'selected-table-row' : '')}
                onRow={(t) => ({
                  onClick: (e) => {
                    if (!(e.target as HTMLElement).closest('.ant-checkbox-wrapper')) {
                      setTaskId(t.id)
                      setRemoveIds([])
                    }
                  },
                })}
              />
            )
          ) : listMode === 'grouped' ? (
            <div className="grouped-list-scroll">
              {runGroups.length === 0 ? (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无符合条件的执行记录" />
              ) : (
                <Collapse
                  className="grouped-collapse"
                  destroyOnHidden
                  activeKey={activeRunGroupKeys}
                  onChange={(keys) => {
                    const next = (Array.isArray(keys) ? keys : [keys]).map(String)
                    setRunExpandedByProject((prev) => ({ ...prev, [project.id]: next }))
                  }}
                  items={runGroups.map((group) => {
                    const isOpen = activeRunGroupKeys.includes(group.key)
                    const latestCounts = runCounts(group.latest)
                    const latestTotal = group.latest.counts?.total ?? group.latest.results.length
                    const latestFailed = latestCounts.failed + latestCounts.error
                    return {
                      key: group.key,
                      label: (
                        <div className="group-header">
                          <span className="group-header-main">
                            {isOpen ? (
                              <FolderOpenOutlined aria-hidden="true" />
                            ) : (
                              <FolderOutlined aria-hidden="true" />
                            )}
                            <span className="group-title" title={group.taskName}>
                              {group.taskName}
                            </span>
                            {group.projectVersion && (
                              <Tag style={{ marginInlineEnd: 0 }}>{group.projectVersion}</Tag>
                            )}
                            <span className="count-pill">{group.items.length} 次</span>
                          </span>
                          <span className="group-header-meta">
                            {group.latest.status === 'running' ? (
                              <Tag color="processing" style={{ marginInlineEnd: 0 }}>
                                {group.latest.executionStatus === 'pending' ? '排队中' : '执行中'}
                              </Tag>
                            ) : (
                              <Tag
                                color={latestFailed === 0 && latestTotal > 0 ? 'success' : 'warning'}
                                style={{ marginInlineEnd: 0 }}
                              >
                                最近 {latestCounts.passed}/{latestTotal} 通过
                              </Tag>
                            )}
                          </span>
                        </div>
                      ),
                      children: (
                        <Table<DemoRun>
                          rowKey="id"
                          size="small"
                          columns={groupedRunColumns}
                          dataSource={group.items}
                          pagination={LIST_PAGINATION}
                          rowClassName={(r) => (r.id === runId ? 'selected-table-row' : '')}
                          onRow={(r) => ({
                            onClick: () => showRun(r.id),
                          })}
                        />
                      ),
                    }
                  })}
                />
              )}
            </div>
          ) : (
            <Table<DemoRun>
              rowKey="id"
              size="middle"
              columns={runColumns}
              dataSource={filteredRuns}
              pagination={LIST_PAGINATION}
              scroll={{ x: 780 }}
              rowClassName={(r) => (r.id === runId ? 'selected-table-row' : '')}
              onRow={(r) => ({
                onClick: () => showRun(r.id),
              })}
            />
          )}
          <footer className="table-footer">
            {tab === '任务'
              ? `已选择 ${selected.length} 项 · 点击条目查看详情`
              : '每次执行保留独立的配置与结果快照'}
          </footer>
        </section>
        <section
          className={`glass-card task-detail-panel ${detail ? 'is-open' : ''}`}
          aria-hidden={!detail}
          aria-label={tab === '任务' ? '任务详细信息' : '执行记录详细信息'}
        >
          {detail && (
            <>
              <header className="detail-panel-heading">
                <div>
                  <span className="eyebrow">{tab === '任务' ? 'TASK DETAILS' : 'RUN DETAILS'}</span>
                  <h2>{tab === '任务' ? task?.name : run?.taskName}</h2>
                  <span className="muted">{tab === '任务' ? task?.id : run?.id}</span>
                </div>
                <Space>
                  {triageVisible ? (
                    <Button
                      size="small"
                      icon={<UnorderedListOutlined aria-hidden="true" />}
                      onClick={() => setListOpen((value) => !value)}
                    >
                      {listOpen ? '收起记录' : '执行记录'}
                    </Button>
                  ) : null}
                  <Button
                    aria-label="收起详情"
                    type="text"
                    icon={<CloseOutlined aria-hidden="true" />}
                    onClick={() => {
                      if (tab === '任务') setTaskId('')
                      else setRunId('')
                      closeTriage()
                    }}
                  />
                </Space>
              </header>
              {tab === '任务' && task ? (
                <div className="task-detail-scroll">
                  <div className="detail-actions">
                    <Tag color={task.status === 'locked' ? 'blue' : 'default'}>
                      {task.status === 'locked' ? '已冻结' : '可编辑'}
                    </Tag>
                    <Button
                      type="primary"
                      icon={<PlayCircleOutlined aria-hidden="true" />}
                      disabled={
                        task.status !== 'locked' || runningTaskIds.has(task.id)
                      }
                      onClick={() => onRun(task.id)}
                    >
                      运行
                    </Button>
                    <Button
                      icon={<EditOutlined aria-hidden="true" />}
                      disabled={task.status === 'locked'}
                      onClick={() => {
                        form.setFieldsValue({ name: task.name })
                        setEdit(true)
                      }}
                    >
                      编辑
                    </Button>
                    <Button
                      icon={<LockOutlined aria-hidden="true" />}
                      disabled={task.status === 'locked'}
                      onClick={lock}
                    >
                      锁定
                    </Button>
                    {backend && (task.snapshots?.length ?? 0) > 0 && (
                      <Button
                        icon={<CopyOutlined aria-hidden="true" />}
                        onClick={() => void openRegressionFromTask()}
                      >
                        创建回归任务
                      </Button>
                    )}
                    {backend &&
                      task.sourceRunId &&
                      (() => {
                        const latest = latestRunByTaskId.get(task.id)
                        return latest ? (
                          <Button
                            icon={<CopyOutlined aria-hidden="true" />}
                            onClick={() =>
                              setCompareState({
                                open: true,
                                baseId: task.sourceRunId ?? undefined,
                                targetId: latest.id,
                              })
                            }
                          >
                            与来源执行对比
                          </Button>
                        ) : null
                      })()}
                  </div>
                  <Collapse
                    defaultActiveKey={['config']}
                    ghost
                    items={[
                      {
                        key: 'config',
                        label: '配置',
                        children: (
                          <Descriptions
                            size="small"
                            column={1}
                            items={[
                              { key: 'version', label: '项目版本', children: task.projectVersion },
                              {
                                key: 'created',
                                label: '创建时间',
                                children: formatDateTime(task.createdAt),
                              },
                              {
                                key: 'revision',
                                label: '清单修订',
                                children: `r${task.revision ?? 0}`,
                              },
                              ...(backend
                                ? [
                                    {
                                      key: 'env',
                                      label: '执行环境',
                                      children:
                                        task.status === 'draft' ? (
                                          <Select
                                            size="small"
                                            aria-label="任务执行环境"
                                            style={{ minWidth: 180 }}
                                            value={task.envId ?? undefined}
                                            allowClear
                                            placeholder="默认环境"
                                            options={taskEnvs.map((env) => ({
                                              value: env.id,
                                              label: `${env.name || env.id}${
                                                env.target_version
                                                  ? ` · ${env.target_version}`
                                                  : ''
                                              }`,
                                            }))}
                                            onChange={(value) =>
                                              onSetTaskEnvironment(task.id, value ?? null)
                                            }
                                          />
                                        ) : task.envId ? (
                                          taskEnvs.find((env) => env.id === task.envId)?.name ??
                                          task.envId
                                        ) : (
                                          '默认环境'
                                        ),
                                    },
                                  ]
                                : []),
                              ...(task.sourceTaskId
                                ? [
                                    {
                                      key: 'source_task',
                                      label: '来源任务',
                                      children: (
                                        <Space size={4}>
                                          <span>
                                            {project.library.tasks.find(
                                              (item) => item.id === task.sourceTaskId,
                                            )?.name ?? task.sourceTaskId}
                                          </span>
                                          <Button
                                            size="small"
                                            type="link"
                                            onClick={() => {
                                              setTab('任务')
                                              setTaskId(task.sourceTaskId ?? '')
                                            }}
                                          >
                                            查看
                                          </Button>
                                        </Space>
                                      ),
                                    },
                                  ]
                                : []),
                              ...(task.sourceRunId
                                ? [
                                    {
                                      key: 'source_run',
                                      label: '来源执行',
                                      children: (
                                        <Space size={4}>
                                          <code>{task.sourceRunId}</code>
                                          <Button
                                            size="small"
                                            type="link"
                                            onClick={() => {
                                              setTab('执行记录')
                                              showRun(task.sourceRunId ?? '')
                                            }}
                                          >
                                            查看
                                          </Button>
                                        </Space>
                                      ),
                                    },
                                  ]
                                : []),
                            ]}
                          />
                        ),
                      },
                    ]}
                  />
                  <div className="section-title">
                    <h3>
                      用例明细 <span className="count-pill">{task.snapshots?.length ?? 0}</span>
                    </h3>
                    <div>
                      <Button
                        size="small"
                        icon={<PlusOutlined aria-hidden="true" />}
                        disabled={task.status === 'locked'}
                        onClick={() => void openAdd()}
                      >
                        添加用例
                      </Button>
                      <Button
                        size="small"
                        icon={<DeleteOutlined aria-hidden="true" />}
                        disabled={task.status === 'locked' || !removeIds.length}
                        onClick={() => {
                          onRemoveItems(task.id, removeIds.map(String))
                          setRemoveIds([])
                        }}
                      >
                        移除用例
                      </Button>
                    </div>
                  </div>
                  <Table
                    rowKey="id"
                    size="small"
                    pagination={DETAIL_PAGINATION}
                    dataSource={task.snapshots ?? []}
                    rowSelection={
                      task.status === 'locked'
                        ? undefined
                        : { selectedRowKeys: removeIds, onChange: setRemoveIds }
                    }
                    columns={[
                      { title: '编号', dataIndex: 'id', width: 80 },
                      {
                        title: '名称',
                        dataIndex: 'name',
                        render: (name: string, row: { id: string }) => (
                          <Button
                            type="link"
                            size="small"
                            disabled={!project.library.testPoints[row.id]}
                            onClick={() => onCase(row.id)}
                          >
                            {name}
                          </Button>
                        ),
                      },
                      {
                        title: '引用修订',
                        dataIndex: 'revision',
                        width: 80,
                        render: (r: number) => `r${r}`,
                      },
                    ]}
                    locale={{ emptyText: '请添加已冻结的用例修订' }}
                  />
                  <div className="section-title">
                    <h3>历史执行记录</h3>
                  </div>
                  {runsError && (
                    <Alert
                      className="task-runs-error"
                      type="error"
                      showIcon
                      title="执行记录加载失败"
                      description={runsError}
                      action={
                        <Button size="small" onClick={onReload}>
                          重试
                        </Button>
                      }
                    />
                  )}
                  <div className="run-history">
                    {runsForCurrentTask.map((r) => (
                        <button key={r.id} onClick={() => showRun(r.id)}>
                          <strong>{r.id}</strong>
                          <span>{formatDateTime(r.createdAt)}</span>
                          <Tag
                            color={
                              r.status === 'running'
                                ? 'processing'
                                : runCounts(r).passed === (r.counts?.total ?? r.results.length)
                                  ? 'success'
                                  : 'warning'
                            }
                          >
                            {r.status === 'running'
                              ? r.executionStatus === 'pending'
                                ? '排队中'
                                : '执行中'
                              : `${runCounts(r).passed}/${r.counts?.total ?? r.results.length} 通过`}
                          </Tag>
                        </button>
                      ))}
                    {runsForCurrentTask.length === 0 && (
                      <Empty
                        image={Empty.PRESENTED_IMAGE_SIMPLE}
                        description="这个任务还没有执行记录"
                      />
                    )}
                  </div>
                </div>
              ) : run ? (
                <div className="task-detail-scroll">
                  <div className="detail-actions">
                    <Dropdown
                      menu={{
                        items: [
                          { key: 'raw', label: '原始报告' },
                          {
                            key: 'ai',
                            label: 'AI分析报告',
                            disabled: backend
                              ? run.status !== 'done' || !run.results.length
                              : !run.analysis,
                          },
                        ],
                        onClick: ({ key }) => {
                          if (key === 'raw') {
                            downloadJson(`${run.id}-raw`, run)
                          } else if (backend) {
                            void requestRunReport()
                          } else {
                            downloadJson(`${run.id}-ai`, { runId: run.id, analysis: run.analysis })
                          }
                        },
                      }}
                    >
                      <Button
                        icon={<DownloadOutlined aria-hidden="true" />}
                        loading={reportBusy}
                      >
                        下载
                      </Button>
                    </Dropdown>
                    {backend &&
                      runSourceTask?.sourceRunId &&
                      runSourceTask.sourceRunId !== run.id && (
                        <Button
                          icon={<CopyOutlined aria-hidden="true" />}
                          onClick={() =>
                            setCompareState({
                              open: true,
                              baseId: runSourceTask.sourceRunId ?? undefined,
                              targetId: run.id,
                            })
                          }
                        >
                          与来源执行对比
                        </Button>
                      )}
                    {backend && run.status === 'done' && (
                      <Button
                        icon={<CopyOutlined aria-hidden="true" />}
                        onClick={() => void openRegressionFromRun()}
                      >
                        创建回归任务
                      </Button>
                    )}
                    <Button
                      icon={<SettingOutlined aria-hidden="true" />}
                      onClick={() => setConfig(!config)}
                    >
                      查看配置
                    </Button>
                    <Button
                      icon={<RobotOutlined aria-hidden="true" />}
                      loading={reportBusy}
                      disabled={backend && (run.status !== 'done' || !run.results.length)}
                      onClick={() => (backend ? void showAiAnalysis() : onAnalyze(run))}
                    >
                      AI分析
                    </Button>
                    <Button
                      disabled={!item}
                      onClick={() => item && openTriage(item)}
                    >
                      研判
                    </Button>
                  </div>
                  {config && (
                    <Descriptions
                      className="run-config"
                      column={1}
                      size="small"
                      items={[
                        { key: 'version', label: '项目版本', children: run.projectVersion },
                        {
                          key: 'time',
                          label: '执行时间',
                          children: formatDateTime(run.createdAt),
                        },
                        {
                          key: 'status',
                          label: '执行状态',
                          children:
                            run.status === 'done'
                              ? '已完成'
                              : run.executionStatus === 'pending'
                                ? '排队中'
                                : run.executionStatus === 'failed'
                                  ? '失败'
                                  : '执行中',
                        },
                        { key: 'task', label: '任务编号', children: run.taskId },
                        ...(runSourceTask?.sourceTaskId
                          ? [
                              {
                                key: 'source_task',
                                label: '来源任务',
                                children: (
                                  <Space size={4}>
                                    <span>
                                      {project.library.tasks.find(
                                        (item) => item.id === runSourceTask.sourceTaskId,
                                      )?.name ?? runSourceTask.sourceTaskId}
                                    </span>
                                    <Button
                                      size="small"
                                      type="link"
                                      onClick={() => {
                                        setTab('任务')
                                        setTaskId(runSourceTask.sourceTaskId ?? '')
                                      }}
                                    >
                                      查看
                                    </Button>
                                  </Space>
                                ),
                              },
                            ]
                          : []),
                        ...(runSourceTask?.sourceRunId
                          ? [
                              {
                                key: 'source_run',
                                label: '来源执行',
                                children: (
                                  <Space size={4}>
                                    <code>{runSourceTask.sourceRunId}</code>
                                    <Button
                                      size="small"
                                      type="link"
                                      onClick={() => {
                                        setTab('执行记录')
                                        showRun(runSourceTask.sourceRunId ?? '')
                                      }}
                                    >
                                      查看
                                    </Button>
                                  </Space>
                                ),
                              },
                            ]
                          : []),
                        {
                          key: 'target',
                          label: '执行目标',
                          children: [
                            run.envName,
                            run.targetVersion,
                            run.targetBaseUrl || project.baseUrl,
                          ]
                            .filter(Boolean)
                            .join(' · ') || '—',
                        },
                      ]}
                    />
                  )}
                  <div className="result-summary">
                    {(['passed', 'failed', 'error', 'not_run'] as const).map((s) => (
                      <div key={s}>
                        <strong>{runCounts(run)[s]}</strong>
                        <span>{resultLabels[s]}</span>
                      </div>
                    ))}
                    <div>
                      <strong>
                        {triaged}/{triageable.length}
                      </strong>
                      <span>已研判</span>
                    </div>
                  </div>
                  <div className="section-title">
                    <h3>
                      本次执行的用例 <span className="count-pill">{run.results.length}</span>
                    </h3>
                    <Space size={6} wrap>
                      {resultViewMode === 'grouped' && runResultGroups.length > 1 && (
                        <Button
                          size="small"
                          type="text"
                          onClick={() => {
                            if (!currentRunKey) return
                            const next = allResultGroupsExpanded
                              ? defaultResultKeys
                              : runResultGroups.map((group) => group.status)
                            setResultExpandedByRun((prev) => ({
                              ...prev,
                              [currentRunKey]: next,
                            }))
                          }}
                        >
                          {allResultGroupsExpanded ? '仅看异常' : '全部展开'}
                        </Button>
                      )}
                      <Segmented
                        size="small"
                        value={resultViewMode}
                        onChange={(value) => setResultViewMode(value as 'grouped' | 'flat')}
                        options={[
                          { value: 'grouped', label: '失败优先' },
                          { value: 'flat', label: '全部列表' },
                        ]}
                      />
                    </Space>
                  </div>
                  {resultViewMode === 'grouped' && runResultGroups.length > 0 ? (
                    <Collapse
                      className="grouped-collapse grouped-results-collapse"
                      size="small"
                      destroyOnHidden
                      activeKey={activeResultGroupKeys}
                      onChange={(keys) => {
                        if (!currentRunKey) return
                        const next = (Array.isArray(keys) ? keys : [keys]).map(String)
                        setResultExpandedByRun((prev) => ({
                          ...prev,
                          [currentRunKey]: next,
                        }))
                      }}
                      items={runResultGroups.map((group) => {
                        const isOpen = activeResultGroupKeys.includes(group.status)
                        const pending =
                          group.status === 'passed'
                            ? 0
                            : group.items.filter((row) => !analysisFor(row)).length
                        return {
                          key: group.status,
                          label: (
                            <div className="group-header">
                              <span className="group-header-main">
                                {isOpen ? (
                                  <FolderOpenOutlined aria-hidden="true" />
                                ) : (
                                  <FolderOutlined aria-hidden="true" />
                                )}
                                <ResultTag status={group.status} />
                                <span className="count-pill">{group.items.length} 条</span>
                              </span>
                              <span className="group-header-meta">
                                {group.status === 'passed' ? (
                                  <span className="muted">
                                    {isOpen ? '已展开' : '点击展开查看'}
                                  </span>
                                ) : (
                                  <Tag
                                    color={pending ? 'warning' : 'success'}
                                    style={{ marginInlineEnd: 0 }}
                                  >
                                    {pending ? `待研判 ${pending}` : '已全部研判'}
                                  </Tag>
                                )}
                              </span>
                            </div>
                          ),
                          children: (
                            <Table<RunItem>
                              rowKey="id"
                              size="small"
                              pagination={DETAIL_PAGINATION}
                              dataSource={group.items}
                              rowClassName={(r) => (r.id === item?.id ? 'selected-table-row' : '')}
                              onRow={(r) => ({ onClick: () => selectItem(r) })}
                              columns={groupedRunResultColumns}
                            />
                          ),
                        }
                      })}
                    />
                  ) : (
                    <Table<RunItem>
                      rowKey="id"
                      size="small"
                      pagination={DETAIL_PAGINATION}
                      dataSource={orderedRunResults}
                      rowClassName={(r) => (r.id === item?.id ? 'selected-table-row' : '')}
                      onRow={(r) => ({ onClick: () => selectItem(r) })}
                      columns={runResultColumns}
                    />
                  )}
                  <div className="result-details">
                    <div className="section-title">
                      <h3>结果明细</h3>
                      <Segmented
                        size="small"
                        value={detailView}
                        onChange={(value) => setDetailView(value as 'parsed' | 'raw')}
                        options={[
                          { value: 'parsed', label: '解析数据' },
                          { value: 'raw', label: '原始数据' },
                        ]}
                      />
                    </div>
                    {item ? (
                      <>
                        <p>
                          <strong>{item.name}</strong>{' '}
                          <code>
                            {item.id} · r{item.revision}
                          </code>
                        </p>
                        {detailView === 'parsed' ? (
                          <>
                            <Descriptions
                              className="result-parsed"
                              size="small"
                              column={1}
                              items={[
                                {
                                  key: 'status',
                                  label: '结果状态',
                                  children: <ResultTag status={item.status} />,
                                },
                                {
                                  key: 'outcomeKind',
                                  label: '交互分类',
                                  children: (() => {
                                    const kind = resolveOutcomeKind(item)
                                    const meta = outcomeKindMeta[kind]
                                    return (
                                      <Space size={6} wrap>
                                        <Tag color={meta.color} style={{ marginInlineEnd: 0 }}>
                                          {meta.label}
                                        </Tag>
                                        <span className="muted">
                                          {item.outcomeReason || meta.description}
                                        </span>
                                      </Space>
                                    )
                                  })(),
                                },
                                {
                                  key: 'duration',
                                  label: '执行耗时',
                                  children: `${item.duration.toFixed(1)} ms`,
                                },
                                {
                                  key: 'target',
                                  label: '执行目标',
                                  children: [
                                    run.envName,
                                    run.targetVersion,
                                    run.targetBaseUrl || project.baseUrl,
                                  ]
                                    .filter(Boolean)
                                    .join(' · ') || '—',
                                },
                                {
                                  key: 'checks',
                                  label: '检查项',
                                  children: item.checks?.length
                                    ? checkSummary(item.checks)
                                    : '平台未提供',
                                },
                              ]}
                            />
                            {item.perfMetrics && (
                              <PerfMetricsPanel metrics={item.perfMetrics} />
                            )}
                            <div className="result-evidence">
                              <div className="section-title">
                                <h3>子检查项</h3>
                                {item.checks?.length ? (
                                  <span className="muted">{item.checks.length} 项</span>
                                ) : null}
                              </div>
                              {item.checks?.length ? (
                                <Table<RunCheck>
                                  rowKey={(record) =>
                                    `${record.name}:${record.status}:${record.duration}`
                                  }
                                  size="small"
                                  pagination={DETAIL_PAGINATION}
                                  dataSource={item.checks}
                                  columns={[
                                    { title: '检查项', dataIndex: 'name' },
                                    {
                                      title: '结果',
                                      dataIndex: 'status',
                                      width: 80,
                                      render: (status: RunCheck['status']) => (
                                        <ResultTag status={status} />
                                      ),
                                    },
                                    {
                                      title: '耗时',
                                      dataIndex: 'duration',
                                      width: 95,
                                      render: (duration: number) => `${duration.toFixed(1)} ms`,
                                    },
                                    {
                                      title: '失败信息',
                                      dataIndex: 'message',
                                      render: (text: string) =>
                                        text ? (
                                          <pre className="result-check-message">{text}</pre>
                                        ) : (
                                          '—'
                                        ),
                                    },
                                  ]}
                                />
                              ) : (
                                <Empty
                                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                                  description="平台未提供子检查项明细"
                                />
                              )}
                            </div>
                            <div className="result-evidence">
                              <div className="section-title">
                                <h3>HTTP 流量</h3>
                                <span className="muted">
                                  {item.traceCount ? `${item.traceCount} 条留证` : '没有留证'}
                                </span>
                              </div>
                              {!item.traceCount ? (
                                <Empty
                                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                                  description="本次执行没有 HTTP 留证"
                                />
                              ) : traceState.status === 'idle' ? (
                                <div className="result-evidence-actions">
                                  <span className="muted">
                                    流量正文按需读取，不随结果列表返回。
                                  </span>
                                  <Button size="small" onClick={() => void loadTraces()}>
                                    查看 HTTP 流量
                                  </Button>
                                </div>
                              ) : traceState.status === 'loading' ? (
                                <div className="result-evidence-actions muted">
                                  <Spin size="small" /> 正在读取 HTTP 流量…
                                </div>
                              ) : traceState.status === 'error' ? (
                                <Alert
                                  type="error"
                                  showIcon
                                  title="读取 HTTP 流量失败"
                                  description={traceState.message}
                                  action={
                                    <Button size="small" onClick={() => void loadTraces()}>
                                      重试
                                    </Button>
                                  }
                                />
                              ) : (
                                <>
                                  <div className="result-evidence-actions">
                                    <span className="muted">
                                      已读取 {traceState.items.length} 条
                                    </span>
                                    <div>
                                      <Button
                                        size="small"
                                        icon={<DownloadOutlined aria-hidden="true" />}
                                        onClick={() =>
                                          downloadJson(
                                            `${run.id}-${item.id}-traces`,
                                            traceState.items,
                                          )
                                        }
                                      >
                                        下载
                                      </Button>
                                      <Button
                                        size="small"
                                        type="link"
                                        onClick={() => void loadTraces()}
                                      >
                                        刷新
                                      </Button>
                                    </div>
                                  </div>
                                  <Collapse
                                    className="trace-collapse"
                                    size="small"
                                    items={traceState.items.map((trace, index) => ({
                                      key: `${index}`,
                                      label: (
                                        <span className="trace-heading">
                                          <Tag
                                            color={
                                              trace.error
                                                ? 'error'
                                                : trace.status_code && trace.status_code < 400
                                                  ? 'success'
                                                  : 'warning'
                                            }
                                          >
                                            {trace.method}
                                          </Tag>
                                          <code>{trace.status_code ?? 'ERR'}</code>
                                          {(() => {
                                            const httpOutcome = resolveHttpOutcome(trace)
                                            if (httpOutcome === 'unknown') return null
                                            const meta = httpOutcomeMeta[httpOutcome]
                                            return (
                                              <Tag
                                                color={meta.color}
                                                style={{ marginInlineEnd: 0, fontSize: 11 }}
                                              >
                                                {meta.label}
                                              </Tag>
                                            )
                                          })()}
                                          <span className="trace-url" title={trace.url}>
                                            {trace.url}
                                          </span>
                                          {trace.phase && httpPhaseLabels[trace.phase] && (
                                            <Tag
                                              color={httpPhaseLabels[trace.phase].color}
                                              style={{ marginInlineEnd: 0, fontSize: 11 }}
                                            >
                                              {httpPhaseLabels[trace.phase].label}
                                            </Tag>
                                          )}
                                          <span className="muted">
                                            {trace.check_name || '模块级'}
                                          </span>
                                          <span className="muted">
                                            {trace.duration_ms.toFixed(1)} ms
                                          </span>
                                        </span>
                                      ),
                                      children: (
                                        <div className="trace-detail">
                                          {trace.error ? (
                                            <Alert
                                              type="error"
                                              showIcon
                                              title="请求失败"
                                              description={trace.error}
                                            />
                                          ) : null}
                                          <div className="trace-exchange">
                                            <div className="trace-block trace-request-head">
                                              <h4>请求头</h4>
                                              <pre>{formatHeaders(trace.request_headers)}</pre>
                                            </div>
                                            <div className="trace-block trace-response-head">
                                              <h4>响应头</h4>
                                              <pre>{formatHeaders(trace.response_headers)}</pre>
                                            </div>
                                            <div className="trace-block trace-request-body">
                                              <h4>请求体</h4>
                                              <pre>{trace.request_body || '（空）'}</pre>
                                            </div>
                                            <div className="trace-block trace-response-body">
                                              <h4>响应体</h4>
                                              <pre>{trace.response_body || '（空）'}</pre>
                                            </div>
                                          </div>
                                        </div>
                                      ),
                                    }))}
                                  />
                                </>
                              )}
                            </div>
                          </>
                        ) : (
                          <>
                            <div className="result-raw-status">
                              <span className="muted">结果状态</span>
                              <ResultTag status={item.status} />
                              <code>{item.status}</code>
                              <span className="muted">耗时 {item.duration} ms</span>
                            </div>
                            <pre aria-label="原始输出">{item.output}</pre>
                          </>
                        )}
                      </>
                    ) : (
                      <Empty description="暂无用例结果" />
                    )}
                  </div>
                  {run.analysis && (
                    <div className="analysis-summary">
                      <h3>已有 AI 分析</h3>
                      <p>{run.analysis}</p>
                    </div>
                  )}
                </div>
              ) : null}
            </>
          )}
        </section>
        <section
          className={`glass-card analysis-panel ${triageVisible ? 'is-open' : ''}`}
          aria-hidden={!triageVisible}
          aria-label="失败研判"
        >
          {run && triageItem ? (
            <AnalysisPanel
              open={triageVisible}
              projectId={project.id}
              actorId={actorId}
              run={run}
              item={triageItem}
              summary={analysisFor(triageItem)}
              onClose={closeTriage}
              onChanged={upsertAnalysis}
            />
          ) : null}
        </section>
      </div>
      <Modal
        title="编辑任务名称"
        open={edit}
        onCancel={() => setEdit(false)}
        onOk={() => form.submit()}
      >
        <Form
          name="edit-task"
          form={form}
          layout="vertical"
          onFinish={({ name }: { name: string }) => {
            if (task) onRenameTask(task.id, name.trim())
            setEdit(false)
          }}
        >
          <Form.Item
            name="name"
            label="任务名称"
            rules={[{ required: true, whitespace: true, message: '请填写任务名称' }]}
          >
            <Input maxLength={80} />
          </Form.Item>
        </Form>
      </Modal>
      <Modal
        title="添加已冻结的用例修订"
        open={add}
        onCancel={() => setAdd(false)}
        okText="加入任务"
        onOk={() => {
          if (task) onAddItems(task.id, newPoints, addPins)
          setAdd(false)
        }}
        okButtonProps={{ disabled: !newPoints.length }}
        destroyOnHidden
      >
        <p className="muted">
          默认固定已有的最近冻结修订，也可以为每条用例指定要加入的修订；后续编辑用例不会改动此引用。
        </p>
        {candidatesLoading ? (
          <div className="candidate-tree-loading">
            <Spin />
          </div>
        ) : candidatesError ? (
          <Alert
            type="error"
            showIcon
            title="读取用例库失败"
            description={candidatesError}
            action={
              <Button size="small" onClick={() => void openAdd()}>
                重试
              </Button>
            }
          />
        ) : candidateTree.length ? (
          <div className="candidate-tree" aria-label="添加冻结用例">
            <Tree
              checkable
              defaultExpandAll
              showIcon
              selectable={false}
              treeData={candidateTree}
              checkedKeys={newPoints}
              onCheck={(keys) =>
                setNewPoints(
                  (Array.isArray(keys) ? keys : keys.checked)
                    .map(String)
                    .filter((id) => candidateIds.has(id)),
                )
              }
            />
          </div>
        ) : (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="当前项目没有可加入的已冻结用例"
          />
        )}
        {backend && newPoints.length > 0 && (
          <RevisionPinPicker
            testpoints={selectedCandidatePoints}
            value={addPins}
            onChange={setAddPins}
            disabled={candidatesLoading}
          />
        )}
      </Modal>
      <Modal
        title="AI 分析报告"
        open={reportOpen}
        onCancel={() => setReportOpen(false)}
        width={980}
        style={{ top: 28, maxWidth: 'calc(100vw - 32px)' }}
        destroyOnHidden
        footer={
          <Space wrap>
            <Button
              icon={<ReloadOutlined aria-hidden="true" />}
              loading={reportBusy}
              onClick={() => void regenerateReport()}
            >
              重新生成
            </Button>
            <Button
              icon={<CopyOutlined aria-hidden="true" />}
              disabled={!report}
              onClick={() => {
                if (!report) return
                void copyText(report.content).then((ok) =>
                  ok
                    ? message.success('报告 Markdown 已复制')
                    : message.error('复制失败，请手动选择复制'),
                )
              }}
            >
              复制 Markdown
            </Button>
            <Button
              icon={<DownloadOutlined aria-hidden="true" />}
              disabled={!report}
              onClick={() => {
                if (report) downloadMarkdown(report.file_name, report.content)
              }}
            >
              下载 Markdown
            </Button>
            <Button type="primary" onClick={() => setReportOpen(false)}>
              关闭
            </Button>
          </Space>
        }
      >
        {report && (
          <div className="run-report">
            {run?.counts &&
              (() => {
                const total = run.counts.total ?? 0
                const passed = run.counts.passed ?? 0
                const failed = run.counts.failed ?? 0
                const errorCount = run.counts.error ?? 0
                return (
                  <div className="run-report-kpis">
                    <div className="run-report-kpi">
                      <span className="run-report-kpi-label">总用例</span>
                      <strong>{total}</strong>
                    </div>
                    <div className="run-report-kpi is-ok">
                      <span className="run-report-kpi-label">通过</span>
                      <strong>{passed}</strong>
                    </div>
                    <div className={`run-report-kpi ${failed > 0 ? 'is-bad' : ''}`}>
                      <span className="run-report-kpi-label">失败</span>
                      <strong>{failed}</strong>
                    </div>
                    <div className={`run-report-kpi ${errorCount > 0 ? 'is-bad' : ''}`}>
                      <span className="run-report-kpi-label">错误</span>
                      <strong>{errorCount}</strong>
                    </div>
                    <div className="run-report-kpi">
                      <span className="run-report-kpi-label">通过率</span>
                      <strong>
                        {total > 0 ? `${((passed / total) * 100).toFixed(1)}%` : '—'}
                      </strong>
                    </div>
                  </div>
                )
              })()}
            <div className="run-report-meta muted">
              生成于 {report.generated_at || '—'} · 操作者 {report.generated_by}
            </div>
            {report.stale && (
              <Alert
                type="warning"
                showIcon
                title="报告基于旧研判"
                description="生成后相关研判已被撤回或修改，以下内容可能已过期。"
              />
            )}
            <div className="run-report-body">
              <MarkdownText text={report.content} className="run-report-markdown" />
            </div>
          </div>
        )}
      </Modal>
      <Modal
        title="创建回归任务"
        open={regSource !== null}
        width={620}
        okText="创建草稿任务"
        confirmLoading={regBusy}
        okButtonProps={{
          disabled:
            regMode === 'failed' &&
            !regSource?.failed.some((item) => regSelected.includes(item.id)),
        }}
        onCancel={() => {
          if (!regBusy) setRegSource(null)
        }}
        onOk={() => void createRegression()}
        destroyOnHidden
      >
        {regSource && (
          <div className="regression-form">
            <p className="muted">
              来源：{regSource.name} · 项目版本 {regSource.projectVersion || '—'}。新任务为可编辑草稿，
              创建后可继续修改用例、执行环境等配置。
            </p>
            {regError && <Alert type="error" showIcon title={regError} />}
            <div className="regression-field">
              <label htmlFor="regression-title">新任务名称</label>
              <Input
                id="regression-title"
                maxLength={80}
                value={regTitle}
                onChange={(event) => setRegTitle(event.target.value)}
              />
            </div>
            <div className="regression-field">
              <label>复制模式</label>
              <Radio.Group
                value={regMode}
                onChange={(event) => setRegMode(event.target.value as 'all' | 'failed')}
              >
                <Space direction="vertical">
                  <Radio value="all">
                    复制全部用例（{regSource.all.length} 条）
                  </Radio>
                  <Radio value="failed" disabled={!regSource.failed.length}>
                    仅复制上次失败用例（{regSource.failed.length} 条）
                  </Radio>
                </Space>
              </Radio.Group>
            </div>
            {regMode === 'failed' && (
              <div className="regression-field">
                {regSource.failed.length ? (
                  <>
                    <label>勾选要复制的失败用例</label>
                    <Checkbox.Group
                      value={regSelected}
                      onChange={(values) => setRegSelected(values.map(String))}
                      style={{ display: 'flex', flexDirection: 'column', gap: 4 }}
                    >
                      {regSource.failed.map((item) => (
                        <Checkbox key={item.id} value={item.id}>
                          {item.name} · r{item.revision} ·{' '}
                          {resultLabels[item.status ?? 'failed']}
                        </Checkbox>
                      ))}
                    </Checkbox.Group>
                  </>
                ) : (
                  <Alert
                    type="info"
                    showIcon
                    title="上次执行没有失败用例，可改用“复制全部用例”。"
                  />
                )}
              </div>
            )}
            <div className="regression-field">
              <label htmlFor="regression-version">目标项目版本</label>
              <Select
                id="regression-version"
                style={{ width: '100%' }}
                value={regVersion || undefined}
                placeholder="选择项目版本"
                options={project.versions.map((version) => ({
                  value: version.id,
                  label: version.id,
                }))}
                onChange={(value) => setRegVersion(value ?? '')}
              />
            </div>
            <div className="regression-field">
              <label>用例修订解析方式</label>
              <Radio.Group
                value={regRevisionMode}
                onChange={(event) =>
                  setRegRevisionMode(event.target.value as 'pinned' | 'latest')
                }
              >
                <Space direction="vertical">
                  <Radio value="pinned">
                    固定原修订（严格复测来源中的精确修订号）
                  </Radio>
                  <Radio value="latest">
                    使用最新冻结修订（用例重审后自动取最新已冻结修订）
                  </Radio>
                </Space>
              </Radio.Group>
            </div>
            {backend && taskEnvs.length > 0 && (
              <div className="regression-field">
                <label htmlFor="regression-env">执行环境（草稿阶段可再修改）</label>
                <Select
                  id="regression-env"
                  style={{ width: '100%' }}
                  value={regEnvId || undefined}
                  allowClear
                  placeholder="默认环境"
                  options={taskEnvs.map((env) => ({
                    value: env.id,
                    label: `${env.name || env.id}${
                      env.target_version ? ` · ${env.target_version}` : ''
                    }${
                      env.allow_trial === false ? '（不允许试跑）' : ''
                    }`,
                  }))}
                  onChange={(value) => setRegEnvId(value ?? '')}
                />
              </div>
            )}
          </div>
        )}
      </Modal>
      <RunCompareModal
        open={compareState.open}
        projectId={project.id}
        actorId={actorId}
        runs={project.runs}
        initialBaseId={compareState.baseId}
        initialTargetId={compareState.targetId}
        onClose={() => setCompareState({ open: false })}
      />
    </div>
  )
}
function candidatePoints(
  nodes: FrozenCandidate[],
  ids: Set<string>,
): { id: string; name: string }[] {
  return nodes.flatMap((node) => {
    if (node.children) return candidatePoints(node.children, ids)
    return ids.has(node.id) ? [{ id: node.id, name: node.name }] : []
  })
}
function candidateNodes(nodes: FrozenCandidate[], added: Set<string>): TreeDataNode[] {
  return nodes.flatMap((node): TreeDataNode[] => {
    if (node.children) {
      const children = candidateNodes(node.children, added)
      return children.length
        ? [
            {
              key: node.id,
              title: node.name,
              icon: <FolderOutlined aria-hidden="true" />,
              selectable: false,
              children,
            },
          ]
        : []
    }
    if (added.has(node.id)) return []
    return [
      {
        key: node.id,
        title: `${node.name} · r${node.frozenRevision}`,
        icon: <FileTextOutlined aria-hidden="true" />,
        isLeaf: true,
      },
    ]
  })
}
function collectCandidateIds(nodes: FrozenCandidate[]): string[] {
  return nodes.flatMap((node) => (node.children ? collectCandidateIds(node.children) : [node.id]))
}
