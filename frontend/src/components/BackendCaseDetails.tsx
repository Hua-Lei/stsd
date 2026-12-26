import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import {
  Alert,
  App,
  Button,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  Modal,
  Popover,
  Select,
  Spin,
  Tooltip,
} from 'antd'
import {
  DiffOutlined,
  EditOutlined,
  FileAddOutlined,
  HistoryOutlined,
  InfoCircleOutlined,
  CloseOutlined,
  LockOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  SaveOutlined,
} from '@ant-design/icons'
import {
  freezeRevision,
  getImplementationFiles,
  getLibraryProjectVersions,
  getRevisionHistory,
  getTestPointRevision,
  saveImplementation,
  trialRevision,
  updateDraftRevision,
} from '../features/library/api'
import {
  createK6Draft,
  createPytestDraft,
  implementationText,
  isPytestDraftText,
  prepareImplementation,
} from '../features/library/implementation'
import type {
  ImplementationKind,
  TestPointRevision,
  TestPointTreeNode,
  RevisionTrialResult,
  UpdateDraftRevisionInput,
} from '../features/library/types'
import { PerfMetricsPanel } from './PerfMetricsPanel'
import { RevisionBadge } from './StatusMark'
import {
  listProjectEnvironments,
  listProjectMembers,
  listProjectVersionDocuments,
  type DocumentSummaryView,
} from '../features/access/api'
import {
  CaseSpecCard,
  CaseSpecFormFields,
  RequirementIdTags,
  SourceBadge,
} from './CaseSpecFields'
import { RevisionDiffModal } from './RevisionDiffModal'
import {
  formatEditField,
  missingFreezeItems,
  normalizeRequirementsForSubmit,
  normalizeSpecForSubmit,
} from '../features/library/spec'
import { outcomeKindMeta, resolveOutcomeKind } from '../features/task/outcome'
import {
  snapshotFromBaseline,
  snapshotFromRevision,
  type RevisionSnapshot,
} from '../features/library/diff'

const PytestImplementationEditor = lazy(() => import('./PytestImplementationEditor'))
type Load<T> =
  { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; data: T }
type LoadedRevision = {
  revision: TestPointRevision
  baseline: string
  files: Record<string, string>
}
const errorText = (error: unknown) =>
  error instanceof Error ? error.message : '请求失败，请重试。'

/** 修订与文件从后端读取；未提交的编辑按项目、用例和修订号暂存在本机。 */
export default function BackendCaseDetails({
  projectName,
  point,
  onChanged,
  onClose,
  actorId,
  actorName,
  onAddToTask,
  onCreateRevision,
  trialRequest,
  onTrialStarted,
  onTrialFinished,
}: {
  projectName: string
  point: TestPointTreeNode
  onChanged: () => Promise<void>
  onClose: () => void
  actorId: string
  actorName?: string
  onAddToTask: () => void
  onCreateRevision: () => void
  trialRequest?: number
  onTrialStarted: (testpointId: string) => void
  onTrialFinished: (testpointId: string, result?: RevisionTrialResult) => void
}) {
  const { message } = App.useApp()
  const [version, setVersion] = useState(point.latest_revision_ver)
  const [reload, setReload] = useState(0)
  const [loaded, setLoaded] = useState<Load<LoadedRevision>>({ status: 'loading' })
  const [text, setText] = useState('')
  const [editorOpen, setEditorOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [cacheError, setCacheError] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [history, setHistory] = useState<Load<TestPointRevision[]>>({ status: 'loading' })
  const [historyReload, setHistoryReload] = useState(0)
  const [freezeOpen, setFreezeOpen] = useState(false)
  const [editOpen, setEditOpen] = useState(false)
  const [editSaving, setEditSaving] = useState(false)
  const [editError, setEditError] = useState('')
  const [editVersions, setEditVersions] = useState<string[]>([])
  const [editDocs, setEditDocs] = useState<DocumentSummaryView[]>([])
  const [editForm] = Form.useForm<UpdateDraftRevisionInput>()
  const editProjVer = Form.useWatch('proj_ver', editForm) as string | undefined
  const [diffState, setDiffState] = useState<{
    open: boolean
    title: string
    beforeLabel: string
    afterLabel: string
    before: RevisionSnapshot | null
    after: RevisionSnapshot | null
    loading: boolean
    error: string
  }>({
    open: false,
    title: '',
    beforeLabel: '',
    afterLabel: '',
    before: null,
    after: null,
    loading: false,
    error: '',
  })
  const [savingImplementation, setSavingImplementation] = useState(false)
  const [trialRunning, setTrialRunning] = useState(false)
  const [trial, setTrial] = useState<RevisionTrialResult | null>(null)
  const [trialEnvironments, setTrialEnvironments] = useState<
    { id: string; name: string; target_version: string; allow_trial: boolean }[]
  >([])
  const [trialEnvId, setTrialEnvId] = useState('')
  const [revisionInfoOpen, setRevisionInfoOpen] = useState(false)
  const [creatorNames, setCreatorNames] = useState<Load<Record<string, string>>>({
    status: 'loading',
  })
  const [creatorReload, setCreatorReload] = useState(0)
  const handledTrialRequest = useRef<number | undefined>(undefined)
  const trialResultRef = useRef<HTMLElement | null>(null)
  const writeLock = useRef(false)
  const cacheKey = `testflow:backend-draft:${point.project_id}:${point.node_id}:${version}:pytest`
  const revision = loaded.status === 'ready' ? loaded.data.revision : null
  const dirty = loaded.status === 'ready' && text !== loaded.data.baseline
  const readOnly = revision?.status === 'frozen' || revision?.testpoint_deleted === true
  const latestVersion = Math.max(point.latest_revision_ver, version)

  useEffect(() => {
    if (!editOpen || !editProjVer) return
    const controller = new AbortController()
    listProjectVersionDocuments(point.project_id, editProjVer, { signal: controller.signal })
      .then((docs) => {
        if (!controller.signal.aborted) setEditDocs(docs)
      })
      .catch(() => {
        if (!controller.signal.aborted) setEditDocs([])
      })
    return () => controller.abort()
  }, [editOpen, editProjVer, point.project_id])

  function openEditDraft() {
    if (!revision || readOnly) return
    setEditError('')
    editForm.setFieldsValue({
      name: revision.name,
      description: revision.description,
      proj_ver: revision.proj_ver,
      requirements: revision.requirements ?? [],
      spec: revision.spec ?? undefined,
    })
    setEditOpen(true)
    void getLibraryProjectVersions(point.project_id)
      .then(setEditVersions)
      .catch(() => setEditVersions(revision.proj_ver ? [revision.proj_ver] : []))
  }

  async function submitEditDraft(values: UpdateDraftRevisionInput) {
    if (!revision || readOnly || editSaving) return
    setEditSaving(true)
    setEditError('')
    try {
      const updated = await updateDraftRevision(
        point.node_id,
        revision.revision_ver,
        {
          name: values.name.trim(),
          description: values.description?.trim() ?? '',
          proj_ver: values.proj_ver || revision.proj_ver,
          requirements: normalizeRequirementsForSubmit(values.requirements),
          spec: normalizeSpecForSubmit(values.spec),
        },
        { actorId },
      )
      setLoaded((current) =>
        current.status === 'ready'
          ? { status: 'ready', data: { ...current.data, revision: updated } }
          : current,
      )
      setEditOpen(false)
      void message.success(`已更新草稿 r${updated.revision_ver}`)
      await onChanged()
    } catch (error: unknown) {
      setEditError(errorText(error))
    } finally {
      setEditSaving(false)
    }
  }

  const freezeWarnings = missingFreezeItems(revision)

  useEffect(() => {
    if (
      !revisionInfoOpen ||
      revision?.created_by === 'web-console' ||
      revision?.created_by === 'local-library-debug'
    )
      return
    const controller = new AbortController()
    listProjectMembers(point.project_id, { signal: controller.signal })
      .then((members) => {
        if (!controller.signal.aborted)
          setCreatorNames({
            status: 'ready',
            data: Object.fromEntries(
              members
                .filter((member) => member.project_id === point.project_id && member.name.trim())
                .map((member) => [member.user_id, member.name]),
            ),
          })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          setCreatorNames({ status: 'error', message: errorText(error) })
      })
    return () => controller.abort()
  }, [revisionInfoOpen, point.project_id, creatorReload, revision?.created_by])

  useEffect(() => {
    if (trial) trialResultRef.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [trial])

  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }
    getTestPointRevision(point.node_id, version, options)
      .then(async (item) => {
        if (
          item.project_id !== point.project_id ||
          item.testpoint_id !== point.node_id ||
          item.revision_ver !== version
        )
          throw new Error('返回的修订与当前用例不一致。')
        const files = item.implementation
          ? await getImplementationFiles(point.node_id, version, options)
          : {}
        if (controller.signal.aborted) return
        setTrial(null)
        const baseline = item.implementation ? implementationText(item.implementation, files) : ''
        let restored = baseline
        if (item.status === 'draft' && !item.testpoint_deleted) {
          try {
            const raw = localStorage.getItem(cacheKey)
            const cached: unknown = raw ? JSON.parse(raw) : null
            if (
              cached &&
              typeof cached === 'object' &&
              'baseline' in cached &&
              cached.baseline === baseline &&
              'text' in cached &&
              typeof cached.text === 'string' &&
              isPytestDraftText(cached.text)
            )
              restored = cached.text
          } catch {
            /* 本机缓存不可用时仍读取后端保存的内容。 */
          }
        }
        setText(restored)
        setEditorOpen(item.implementation !== null || restored.length > 0)
        setLoaded({
          status: 'ready',
          data: {
            revision: item,
            baseline,
            files,
          },
        })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setLoaded({ status: 'error', message: errorText(error) })
      })
    return () => controller.abort()
  }, [point.node_id, point.project_id, version, reload, cacheKey])

  useEffect(() => {
    if (!historyOpen) return
    const controller = new AbortController()
    getRevisionHistory(point.node_id, latestVersion, { signal: controller.signal })
      .then((items) => {
        if (!controller.signal.aborted) setHistory({ status: 'ready', data: items })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setHistory({ status: 'error', message: errorText(error) })
      })
    return () => controller.abort()
  }, [historyOpen, point.node_id, latestVersion, historyReload])

  function persistText(value: string): boolean {
    if (loaded.status !== 'ready') return false
    try {
      localStorage.setItem(
        cacheKey,
        JSON.stringify({ baseline: loaded.data.baseline, text: value }),
      )
      return true
    } catch {
      setCacheError(true)
      return false
    }
  }

  function updateText(value: string) {
    if (readOnly || busy) return
    setText(value)
    setTrial(null)
    persistText(value)
  }

  function addImplementation(kind: ImplementationKind = 'pytest') {
    if (loaded.status !== 'ready' || readOnly || revision?.implementation) return
    const value = JSON.stringify(
      kind === 'k6' ? createK6Draft() : createPytestDraft(),
      null,
      2,
    )
    setEditorOpen(true)
    setText(value)
    setActionError('')
    persistText(value)
  }

  function clearDraft() {
    try {
      localStorage.removeItem(cacheKey)
    } catch {
      setCacheError(true)
    }
  }

  const showRevision = useCallback((nextVersion: number) => {
    setLoaded({ status: 'loading' })
    setActionError('')
    setVersion(nextVersion)
    setReload((value) => value + 1)
    setHistoryOpen(false)
  }, [])

  async function save() {
    if (!revision || readOnly || !text.trim() || writeLock.current) return
    writeLock.current = true
    setBusy(true)
    setSavingImplementation(true)
    setActionError('')
    let saved = false
    try {
      const input = await prepareImplementation(text)
      const result = await saveImplementation(point.node_id, version, input, {
        actorId,
      })
      saved = true
      if (!result.implementation) throw new Error('保存响应中缺少实现声明，请刷新核对。')
      const baseline = implementationText(result.implementation, input.files)
      setLoaded({ status: 'ready', data: { revision: result, baseline, files: input.files } })
      setText(baseline)
      setTrial(null)
      const files = await getImplementationFiles(point.node_id, version)
      const confirmed = implementationText(result.implementation, files)
      setLoaded({ status: 'ready', data: { revision: result, baseline: confirmed, files } })
      setText(confirmed)
      clearDraft()
      void message.success('实现草稿已保存到后端并回读')
      await onChanged()
    } catch (error: unknown) {
      setActionError(`${saved ? '后端已接受保存，但后续回读未完成：' : ''}${errorText(error)}`)
    } finally {
      writeLock.current = false
      setBusy(false)
      setSavingImplementation(false)
    }
  }

  const runTrial = useCallback(async () => {
    if (writeLock.current) return
    if (dirty || !revision?.implementation || revision.testpoint_deleted) {
      setActionError(dirty ? '请先保存当前草稿，再试跑。' : '当前修订没有可试跑的实现。')
      onTrialFinished(point.node_id)
      return
    }
    writeLock.current = true
    setBusy(true)
    setTrialRunning(true)
    setActionError('')
    setTrial(null)
    onTrialStarted(point.node_id)
    let outcome: RevisionTrialResult | undefined
    try {
      const result = await trialRevision(
        point.node_id,
        version,
        { actorId },
        trialEnvId || undefined,
      )
      if (result.testpoint_id !== point.node_id || result.revision_ver !== version)
        throw new Error('试跑结果与当前修订不一致。')
      outcome = result
      setTrial(result)
    } catch (error: unknown) {
      setActionError(errorText(error))
    } finally {
      writeLock.current = false
      setBusy(false)
      setTrialRunning(false)
      onTrialFinished(point.node_id, outcome)
    }
  }, [revision, dirty, point.node_id, point.project_id, version, actorId, trialEnvId, onTrialStarted, onTrialFinished])

  useEffect(() => {
    let cancelled = false
    void listProjectEnvironments(point.project_id)
      .then((view) => {
        if (cancelled) return
        const options = view.environments.filter((env) => env.allow_trial)
        setTrialEnvironments(options)
        const preferred =
          options.find((env) => env.id === view.default_env_id)?.id ?? options[0]?.id ?? ''
        setTrialEnvId((current) =>
          current && options.some((env) => env.id === current) ? current : preferred,
        )
      })
      .catch(() => {
        if (!cancelled) setTrialEnvironments([])
      })
    return () => {
      cancelled = true
    }
  }, [point.project_id])

  useEffect(() => {
    if (!trialRequest || loaded.status !== 'ready' || handledTrialRequest.current === trialRequest)
      return
    handledTrialRequest.current = trialRequest
    void runTrial()
  }, [trialRequest, loaded.status, runTrial])

  async function freeze() {
    if (!revision || readOnly || dirty || !revision.implementation || writeLock.current) return
    writeLock.current = true
    setBusy(true)
    setActionError('')
    try {
      const result = await freezeRevision(point.node_id, version, {
        actorId,
      })
      setLoaded((current) =>
        current.status === 'ready'
          ? { status: 'ready', data: { ...current.data, revision: result } }
          : current,
      )
      clearDraft()
      setFreezeOpen(false)
      void message.success('修订已冻结')
      await onChanged()
    } catch (error: unknown) {
      setFreezeOpen(false)
      setActionError(errorText(error))
    } finally {
      writeLock.current = false
      setBusy(false)
    }
  }

  if (loaded.status === 'loading')
    return (
      <>
        <header className="detail-panel-heading backend-case-heading">
          <h2>{point.name}</h2>
          <Button
            type="text"
            aria-label="收起用例详情"
            icon={<CloseOutlined aria-hidden="true" />}
            onClick={onClose}
          />
        </header>
        <div className="backend-library-loading">
          <Spin aria-label="正在读取修订详情" />
        </div>
      </>
    )
  if (loaded.status === 'error')
    return (
      <>
        <header className="detail-panel-heading backend-case-heading">
          <h2>{point.name}</h2>
          <Button
            type="text"
            aria-label="收起用例详情"
            icon={<CloseOutlined aria-hidden="true" />}
            onClick={onClose}
          />
        </header>
        <div className="task-detail-scroll backend-library-detail-body">
          <Alert
            type="error"
            showIcon
            title="读取修订失败"
            description={loaded.message}
            action={
              <Button size="small" onClick={() => showRevision(version)}>
                重试
              </Button>
            }
          />
        </div>
      </>
    )
  if (!revision) return null
  const creatorName =
    creatorNames.status === 'ready' ? creatorNames.data[revision.created_by] : undefined
  const knownCreatorName = creatorName || (revision.created_by === actorId ? actorName : undefined)
  const creatorDisplay =
    revision.created_by === 'web-console'
      ? '系统操作（无用户账号）'
      : revision.created_by === 'local-library-debug'
        ? '历史联调标识（无对应用户）'
        : knownCreatorName ||
          (creatorNames.status === 'loading'
            ? '正在读取…'
            : creatorNames.status === 'error'
              ? '用户名读取失败'
              : '当前项目成员中未找到此用户')

  const resolveActorLabel = (uid?: string | null) => {
    if (!uid) return '—'
    if (creatorNames.status === 'ready' && creatorNames.data[uid]) {
      return `${creatorNames.data[uid]} (${uid})`
    }
    if (uid === actorId && actorName) return `${actorName} (${uid})`
    return uid
  }

  function openAiBaselineDiff() {
    if (loaded.status !== 'ready' || !loaded.data.revision.ai_baseline) return
    const currentRev = loaded.data.revision
    setDiffState({
      open: true,
      title: `AI 初稿与当前修订对比 · r${currentRev.revision_ver}`,
      beforeLabel: currentRev.provenance?.model
        ? `AI 初稿（${currentRev.provenance.model}）`
        : 'AI 初稿',
      afterLabel: `当前 r${currentRev.revision_ver}（${currentRev.status === 'frozen' ? '已冻结' : '草稿'}）`,
      before: snapshotFromBaseline(currentRev.ai_baseline!),
      after: snapshotFromRevision(currentRev, loaded.data.files),
      loading: false,
      error: '',
    })
  }

  async function openRevisionCompare(other: TestPointRevision) {
    if (loaded.status !== 'ready') return
    const currentRev = loaded.data.revision
    const currentFiles = loaded.data.files
    const olderFirst = other.revision_ver < currentRev.revision_ver
    const beforeLabel = olderFirst ? `r${other.revision_ver}` : `r${currentRev.revision_ver}`
    const afterLabel = olderFirst ? `r${currentRev.revision_ver}` : `r${other.revision_ver}`
    setDiffState({
      open: true,
      title: `修订差异对比 · ${beforeLabel} → ${afterLabel}`,
      beforeLabel,
      afterLabel,
      before: null,
      after: null,
      loading: true,
      error: '',
    })
    try {
      const otherFiles = other.implementation
        ? await getImplementationFiles(point.node_id, other.revision_ver)
        : {}
      const otherSnap = snapshotFromRevision(other, otherFiles)
      const currentSnap = snapshotFromRevision(currentRev, currentFiles)
      setDiffState((prev) => ({
        ...prev,
        before: olderFirst ? otherSnap : currentSnap,
        after: olderFirst ? currentSnap : otherSnap,
        loading: false,
      }))
    } catch (error: unknown) {
      setDiffState((prev) => ({
        ...prev,
        loading: false,
        error: errorText(error),
      }))
    }
  }

  const provenance = revision.provenance
  const editEntries = provenance?.edits ?? []

  return (
    <>
      <header className="detail-panel-heading backend-case-heading">
        <div className="backend-case-heading-content">
          <div className="case-title-row">
            <h2>{revision.name}</h2>
            <span className="revision-number">r{revision.revision_ver}</span>
          </div>
          <div className="backend-revision-toolbar">
            <div className="backend-revision-status">
              <RevisionBadge status={revision.status} />
              <SourceBadge
                source={provenance?.source}
                model={provenance?.model}
                promptVersion={provenance?.prompt_version}
              />
              <span>项目版本：{revision.proj_ver}</span>
              {dirty && <span className="draft-indicator">未保存</span>}
              {revision.ai_baseline && (
                <Button
                  type="link"
                  size="small"
                  icon={<DiffOutlined aria-hidden="true" />}
                  onClick={openAiBaselineDiff}
                >
                  与 AI 初稿对比
                </Button>
              )}
              <Popover
                open={revisionInfoOpen}
                onOpenChange={(open) => {
                  setRevisionInfoOpen(open)
                  if (open) setCreatorNames({ status: 'loading' })
                }}
                trigger="click"
                placement="bottomLeft"
                title="修订信息与留痕"
                content={
                  <div style={{ maxWidth: 420 }}>
                    <Descriptions
                      size="small"
                      column={1}
                      items={[
                        { key: 'project', label: '项目', children: projectName },
                        { key: 'projectId', label: '项目 ID', children: revision.project_id },
                        { key: 'id', label: '用例 ID', children: revision.testpoint_id },
                        {
                          key: 'source',
                          label: '来源',
                          children: (
                            <SourceBadge
                              source={provenance?.source}
                              model={provenance?.model}
                              promptVersion={provenance?.prompt_version}
                            />
                          ),
                        },
                        ...(provenance?.model
                          ? [{ key: 'model', label: '生成模型', children: <code>{provenance.model}</code> }]
                          : []),
                        ...(provenance?.prompt_version
                          ? [
                              {
                                key: 'promptVersion',
                                label: '提示词版本',
                                children: <code>{provenance.prompt_version}</code>,
                              },
                            ]
                          : []),
                        ...(provenance?.generated_at
                          ? [
                              {
                                key: 'generatedAt',
                                label: '模型生成时间',
                                children: new Date(provenance.generated_at).toLocaleString('zh-CN'),
                              },
                            ]
                          : []),
                        ...(provenance?.agent_session_id
                          ? [
                              {
                                key: 'agentSession',
                                label: '来源会话',
                                children: <code>{provenance.agent_session_id}</code>,
                              },
                            ]
                          : []),
                        {
                          key: 'authorName',
                          label: '创建/入库人',
                          children: (
                            <>
                              <span>{creatorDisplay}</span>
                              {creatorNames.status === 'error' && !knownCreatorName && (
                                <Button
                                  size="small"
                                  type="link"
                                  title={creatorNames.message}
                                  onClick={() => {
                                    setCreatorNames({ status: 'loading' })
                                    setCreatorReload((value) => value + 1)
                                  }}
                                >
                                  重试
                                </Button>
                              )}
                            </>
                          ),
                        },
                        { key: 'author', label: '操作人标识', children: revision.created_by },
                        {
                          key: 'created',
                          label: '创建时间',
                          children: new Date(revision.created_at).toLocaleString('zh-CN'),
                        },
                        ...(provenance?.frozen_by
                          ? [
                              {
                                key: 'frozenBy',
                                label: '审核冻结人',
                                children: resolveActorLabel(provenance.frozen_by),
                              },
                            ]
                          : []),
                        ...(provenance?.frozen_at
                          ? [
                              {
                                key: 'frozenAt',
                                label: '冻结时间',
                                children: new Date(provenance.frozen_at).toLocaleString('zh-CN'),
                              },
                            ]
                          : []),
                      ]}
                    />
                    {editEntries.length > 0 && (
                      <div
                        style={{
                          marginTop: 10,
                          paddingTop: 8,
                          borderTop: '1px solid #f0f0f0',
                        }}
                      >
                        <div style={{ fontSize: 12, fontWeight: 500, marginBottom: 6 }}>
                          人工修改记录（{editEntries.length} 次）
                        </div>
                        <div
                          style={{
                            maxHeight: 160,
                            overflow: 'auto',
                            display: 'flex',
                            flexDirection: 'column',
                            gap: 6,
                            fontSize: 12,
                          }}
                        >
                          {editEntries.map((entry, idx) => (
                            <div
                              key={`${entry.edited_at}-${idx}`}
                              style={{
                                padding: '4px 8px',
                                background: '#fafafa',
                                borderRadius: 4,
                                border: '1px solid #f0f0f0',
                              }}
                            >
                              <div style={{ color: 'rgba(0,0,0,0.85)' }}>
                                {resolveActorLabel(entry.actor_id)} ·{' '}
                                <span style={{ color: 'rgba(0,0,0,0.45)' }}>
                                  {new Date(entry.edited_at).toLocaleString('zh-CN')}
                                </span>
                              </div>
                              <div style={{ color: 'rgba(0,0,0,0.65)', marginTop: 2 }}>
                                修改项：{entry.fields.map(formatEditField).join('、')}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                }
              >
                <Button
                  type="link"
                  size="small"
                  aria-label="修订信息"
                  title="修订信息"
                  icon={<InfoCircleOutlined aria-hidden="true" />}
                >
                  <span className="backend-revision-info-label">修订信息</span>
                </Button>
              </Popover>
            </div>
            <div className="backend-revision-actions">
              {trialEnvironments.length > 0 && (
                <span
                  className="backend-trial-env-field"
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}
                >
                  <span
                    className="muted backend-trial-env-label"
                    style={{ fontSize: 12, whiteSpace: 'nowrap' }}
                  >
                    环境选择
                  </span>
                  <Select
                    size="small"
                    aria-label="试跑环境选择"
                    title="选择试跑使用的环境"
                    className="backend-trial-env"
                    style={{ minWidth: 120 }}
                    disabled={busy || trialRunning}
                    value={trialEnvId || undefined}
                    allowClear
                    placeholder="选择环境"
                    options={trialEnvironments.map((env) => ({
                      value: env.id,
                      label: env.target_version
                        ? `${env.name || env.id} · ${env.target_version}`
                        : env.name || env.id,
                    }))}
                    onChange={(value) => setTrialEnvId(value ?? '')}
                  />
                </span>
              )}
              <Tooltip title="试跑">
                <span className="backend-revision-action">
                  <Button
                    size="small"
                    aria-label="试跑"
                    icon={<PlayCircleOutlined aria-hidden="true" />}
                    disabled={
                      busy || dirty || !revision.implementation || revision.testpoint_deleted
                    }
                    loading={trialRunning}
                    onClick={() => void runTrial()}
                  >
                    <span className="backend-action-label">试跑</span>
                  </Button>
                </span>
              </Tooltip>
              <Tooltip title="保存草稿">
                <span className="backend-revision-action">
                  <Button
                    size="small"
                    aria-label="保存草稿"
                    icon={<SaveOutlined aria-hidden="true" />}
                    disabled={busy || readOnly || !editorOpen || !text.trim()}
                    loading={savingImplementation}
                    onClick={() => void save()}
                  >
                    <span className="backend-action-label">保存</span>
                  </Button>
                </span>
              </Tooltip>
              <Tooltip title={readOnly ? '已冻结修订不可修改' : '编辑草稿要素'}>
                <span className="backend-revision-action">
                  <Button
                    size="small"
                    aria-label="编辑草稿要素"
                    icon={<EditOutlined aria-hidden="true" />}
                    disabled={busy || readOnly}
                    onClick={openEditDraft}
                  >
                    <span className="backend-action-label">编辑要素</span>
                  </Button>
                </span>
              </Tooltip>
              <Tooltip title="加入任务">
                <span className="backend-revision-action">
                  <Button
                    aria-label="加入任务"
                    size="small"
                    icon={<PlusOutlined aria-hidden="true" />}
                    disabled={busy || revision.testpoint_deleted}
                    onClick={onAddToTask}
                  >
                    <span className="backend-action-label">加入任务</span>
                  </Button>
                </span>
              </Tooltip>
              <Tooltip title="冻结">
                <span className="backend-revision-action">
                  <Button
                    aria-label="冻结"
                    size="small"
                    icon={<LockOutlined aria-hidden="true" />}
                    disabled={busy || readOnly || dirty || !revision.implementation}
                    onClick={() => setFreezeOpen(true)}
                  >
                    <span className="backend-action-label">冻结</span>
                  </Button>
                </span>
              </Tooltip>
              <Tooltip title="新建修订">
                <span className="backend-revision-action">
                  <Button
                    aria-label="新建修订"
                    size="small"
                    icon={<FileAddOutlined aria-hidden="true" />}
                    disabled={busy || revision.testpoint_deleted}
                    onClick={onCreateRevision}
                  >
                    <span className="backend-action-label">新修订</span>
                  </Button>
                </span>
              </Tooltip>
              <Tooltip title="修订历史">
                <span className="backend-revision-action">
                  <Button
                    aria-label="修订历史"
                    size="small"
                    icon={<HistoryOutlined aria-hidden="true" />}
                    disabled={busy}
                    onClick={() => {
                      setHistory({ status: 'loading' })
                      setHistoryOpen(true)
                    }}
                  >
                    <span className="backend-action-label">历史</span>
                  </Button>
                </span>
              </Tooltip>
            </div>
          </div>
        </div>
        <Button
          type="text"
          aria-label="收起用例详情"
          icon={<CloseOutlined aria-hidden="true" />}
          disabled={busy}
          onClick={onClose}
        />
      </header>
      <div className="task-detail-scroll backend-library-detail-body">
        <CaseSpecCard requirements={revision.requirements} spec={revision.spec} />
        {revision.description && <p className="case-description">{revision.description}</p>}
        {actionError && (
          <Alert
            className="backend-library-form-notice"
            type="error"
            showIcon
            title="操作失败"
            description={actionError}
          />
        )}
        {cacheError && (
          <Alert
            className="backend-library-form-notice"
            type="warning"
            title="本机暂存不可用，请先复制编辑内容，避免丢失。"
          />
        )}
        {editorOpen ? (
          <Suspense fallback={<Spin />}>
            <PytestImplementationEditor
              key={`${point.node_id}:${version}`}
              value={text}
              readOnly={readOnly || busy}
              onChange={updateText}
            />
          </Suspense>
        ) : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="此修订尚未保存测试实现">
            <div style={{ display: 'inline-flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
              <Button disabled={readOnly || busy} onClick={() => addImplementation('pytest')}>
                添加 pytest 实现
              </Button>
              <Button disabled={readOnly || busy} onClick={() => addImplementation('k6')}>
                添加 k6 性能实现
              </Button>
            </div>
          </Empty>
        )}
        {trial && (
          <section ref={trialResultRef} className="backend-trial-result" aria-label="真实试跑结果">
            <Alert
              showIcon
              type={
                trial.status === 'passed'
                  ? 'success'
                  : trial.status === 'failed' || trial.status === 'error'
                    ? 'error'
                    : 'warning'
              }
              title={`r${trial.revision_ver} 试跑：${{ passed: '通过', failed: '断言失败', error: '执行出错', not_run: '未运行' }[trial.status]}`}
              description={(() => {
                const kindLabel =
                  outcomeKindMeta[
                    resolveOutcomeKind({
                      status: trial.status,
                      outcomeKind: trial.outcome_kind,
                      output: trial.output,
                    })
                  ].label
                const reason = trial.outcome_reason ? `（${trial.outcome_reason}）` : ''
                return `交互分类：${kindLabel}${reason} · 耗时 ${trial.duration_ms.toFixed(1)} ms`
              })()}
            />
            {trial.perf_metrics && <PerfMetricsPanel metrics={trial.perf_metrics} />}
            <pre>{trial.output || '暂无输出'}</pre>
          </section>
        )}
      </div>
      <Drawer title="修订历史" open={historyOpen} onClose={() => setHistoryOpen(false)} width={420}>
        {history.status === 'loading' ? (
          <Spin aria-label="正在读取修订历史" />
        ) : history.status === 'error' ? (
          <Alert
            type="error"
            showIcon
            title="读取历史失败"
            description={history.message}
            action={
              <Button
                size="small"
                onClick={() => {
                  setHistory({ status: 'loading' })
                  setHistoryReload((value) => value + 1)
                }}
              >
                重试
              </Button>
            }
          />
        ) : (
          <div className="backend-revision-history">
            {history.data.map((item) => (
              <div
                key={item.revision_ver}
                style={{ display: 'flex', flexDirection: 'column', gap: 4 }}
              >
                <button
                  disabled={busy}
                  onClick={() => showRevision(item.revision_ver)}
                >
                  <strong>
                    r{item.revision_ver} · {item.name}
                  </strong>
                  <span style={{ display: 'inline-flex', alignItems: 'center', flexWrap: 'wrap', gap: 4 }}>
                    {item.proj_ver} <RevisionBadge status={item.status} />
                    <SourceBadge
                      source={item.provenance?.source}
                      model={item.provenance?.model}
                      promptVersion={item.provenance?.prompt_version}
                      compact
                    />
                    <RequirementIdTags
                      requirementIds={item.requirements?.map((ref) => ref.req_id)}
                      category={item.spec?.category}
                    />
                  </span>
                  <span>{item.description || item.spec?.expected || '暂无描述'}</span>
                </button>
                {item.revision_ver !== version && (
                  <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: -2 }}>
                    <Button
                      type="link"
                      size="small"
                      icon={<DiffOutlined aria-hidden="true" />}
                      onClick={() => void openRevisionCompare(item)}
                    >
                      与 r{version} 对比
                    </Button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </Drawer>
      <Modal
        title={`编辑草稿要素 · r${version}`}
        open={editOpen}
        width={680}
        forceRender
        okText="保存修改"
        cancelText="取消"
        confirmLoading={editSaving}
        closable={!editSaving}
        maskClosable={!editSaving}
        keyboard={!editSaving}
        cancelButtonProps={{ disabled: editSaving }}
        onCancel={() => {
          if (!editSaving) setEditOpen(false)
        }}
        onOk={() => editForm.submit()}
      >
        {editError && (
          <Alert
            className="backend-library-form-notice"
            type="error"
            showIcon
            title="保存草稿要素失败"
            description={editError}
          />
        )}
        <Form
          form={editForm}
          layout="vertical"
          disabled={editSaving}
          onFinish={(values) => void submitEditDraft(values)}
        >
          <Form.Item
            name="proj_ver"
            label="项目版本"
            rules={[{ required: true, message: '请选择项目版本' }]}
          >
            <Select
              aria-label="编辑项目版本"
              options={editVersions.map((ver) => ({ value: ver, label: ver }))}
            />
          </Form.Item>
          <Form.Item
            name="name"
            label="修订名称"
            rules={[{ required: true, whitespace: true, message: '请填写名称' }]}
          >
            <Input maxLength={80} />
          </Form.Item>
          <Form.Item name="description" label="补充说明">
            <Input.TextArea rows={2} />
          </Form.Item>
          <CaseSpecFormFields versionDocs={editDocs} disabled={editSaving} />
        </Form>
      </Modal>
      <Modal
        title="冻结修订"
        open={freezeOpen}
        okText="确认冻结"
        cancelText="取消"
        confirmLoading={busy}
        closable={!busy}
        maskClosable={!busy}
        keyboard={!busy}
        cancelButtonProps={{ disabled: busy }}
        onCancel={() => setFreezeOpen(false)}
        onOk={() => void freeze()}
      >
        <p>冻结 r{version} 后，其要素与实现均不可修改。后续修改需要新建修订。</p>
        {freezeWarnings.length > 0 && (
          <Alert
            type="warning"
            showIcon
            style={{ marginTop: 10 }}
            title="以下建议要素尚未填写（不阻断冻结，建议审改补齐）"
            description={freezeWarnings.join('、')}
          />
        )}
      </Modal>
      <RevisionDiffModal
        open={diffState.open}
        onClose={() => setDiffState((prev) => ({ ...prev, open: false }))}
        title={diffState.title}
        beforeLabel={diffState.beforeLabel}
        afterLabel={diffState.afterLabel}
        before={diffState.before}
        after={diffState.after}
        loading={diffState.loading}
        error={diffState.error}
      />
    </>
  )
}
