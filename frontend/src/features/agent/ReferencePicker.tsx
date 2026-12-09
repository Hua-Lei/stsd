import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Alert, Button, Empty, Input, Popover, Segmented, Spin, Tag } from 'antd'
import { LinkOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons'
import { getFullLibraryTree, getLibraryProjectVersions, getRevisionHistory } from '../library/api'
import type { FullLibraryTreeNode, TestPointRevision, TestPointTreeNode } from '../library/types'
import { listRuns, listTasks } from '../task/api'
import type { RunSummary, TaskSummary } from '../task/types'
import { errorText } from './useAgentConversation'
import {
  pickedReferenceKey,
  referenceKindNames,
  type PickedReference,
  type ReferenceKind,
} from './references'

type PickerKind = Exclude<ReferenceKind, 'testpoint_revision'>

type LoadState<T> =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'ready'; value: T }
  | { status: 'error'; message: string }

interface BaseData {
  versions: string[]
  tree: FullLibraryTreeNode[]
  tasks: TaskSummary[]
}

interface SectionEntry {
  id: string
  name: string
  path: string
}

interface PointEntry {
  node: TestPointTreeNode
  path: string
}

function flattenLibrary(
  nodes: FullLibraryTreeNode[],
  parentPath = '',
  sections: SectionEntry[] = [],
  points: PointEntry[] = [],
) {
  for (const node of nodes) {
    const path = parentPath ? `${parentPath} / ${node.name}` : node.name
    if (node.node_type === 'section') {
      sections.push({ id: node.node_id, name: node.name, path })
      flattenLibrary(node.children, path, sections, points)
    } else {
      points.push({ node, path: parentPath || '根目录' })
    }
  }
  return { sections, points }
}

function runTime(value: string | null) {
  if (!value) return '时间未知'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? '时间未知'
    : date.toLocaleString('zh-CN', {
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      })
}

function referenceKey(kind: ReferenceKind, targetId: string, revisionVer?: number) {
  return kind === 'testpoint_revision'
    ? `${kind}:${targetId}:v${revisionVer}`
    : `${kind}:${targetId}`
}

function OptionButton({
  title,
  detail,
  selected,
  side,
  onClick,
}: {
  title: string
  detail?: string
  selected: boolean
  side?: ReactNode
  onClick: () => void
}) {
  return (
    <button
      type="button"
      className={`reference-option${selected ? ' selected' : ''}`}
      onClick={onClick}
    >
      <span className="reference-option-main">
        <strong>{title}</strong>
        {detail && <small>{detail}</small>}
      </span>
      <span className="reference-option-side">{selected ? '已选' : (side ?? '引用')}</span>
    </button>
  )
}

/** AI 会话输入框旁的引用选择器；候选全部来自当前项目的真实接口。 */
export default function ReferencePicker({
  projectId,
  value,
  onChange,
  disabled = false,
  compact = false,
}: {
  projectId: string
  value: PickedReference[]
  onChange: (next: PickedReference[]) => void
  disabled?: boolean
  compact?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [kind, setKind] = useState<PickerKind>('testpoint')
  const [query, setQuery] = useState('')
  const [base, setBase] = useState<LoadState<BaseData>>({ status: 'idle' })
  const [runs, setRuns] = useState<LoadState<RunSummary[]>>({ status: 'idle' })
  const [revisionTarget, setRevisionTarget] = useState('')
  const [revisions, setRevisions] = useState<LoadState<TestPointRevision[]> | null>(null)
  const baseLoading = useRef(false)
  const runsLoading = useRef(false)
  const revisionSequence = useRef(0)
  const abort = useRef<AbortController | null>(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      abort.current?.abort()
    }
  }, [])

  const library = useMemo<ReturnType<typeof flattenLibrary>>(
    () =>
      base.status === 'ready' ? flattenLibrary(base.value.tree) : { sections: [], points: [] },
    [base],
  )

  async function loadBase(force = false) {
    if (baseLoading.current || (!force && base.status === 'ready')) return
    baseLoading.current = true
    abort.current?.abort()
    const controller = new AbortController()
    abort.current = controller
    setBase({ status: 'loading' })
    try {
      const [versions, tree, tasks] = await Promise.all([
        getLibraryProjectVersions(projectId, { signal: controller.signal }),
        getFullLibraryTree(projectId, { signal: controller.signal }),
        listTasks(projectId, { signal: controller.signal }),
      ])
      if (!mounted.current || controller.signal.aborted) return
      setBase({ status: 'ready', value: { versions, tree, tasks } })
    } catch (error: unknown) {
      if (mounted.current && !controller.signal.aborted)
        setBase({ status: 'error', message: errorText(error) })
    } finally {
      baseLoading.current = false
    }
  }

  async function loadRuns(tasks: TaskSummary[]) {
    if (runsLoading.current) return
    runsLoading.current = true
    setRuns({ status: 'loading' })
    try {
      const groups = await Promise.all(tasks.map((task) => listRuns(task.task_id)))
      if (!mounted.current) return
      const taskIds = new Set(tasks.map((task) => task.task_id))
      const items = groups
        .flat()
        .filter((run) => taskIds.has(run.task_id))
        .sort((a, b) => (b.received_at ?? '').localeCompare(a.received_at ?? ''))
      setRuns({ status: 'ready', value: items })
    } catch (error: unknown) {
      if (mounted.current) setRuns({ status: 'error', message: errorText(error) })
    } finally {
      runsLoading.current = false
    }
  }

  useEffect(() => {
    if (!open || kind !== 'task_run' || base.status !== 'ready' || runs.status !== 'idle') return
    void Promise.resolve().then(() => loadRuns(base.value.tasks))
  }, [open, kind, base, runs.status])

  function refresh() {
    setRuns({ status: 'idle' })
    setRevisionTarget('')
    setRevisions(null)
    void loadBase(true)
  }

  function openChanged(next: boolean) {
    if (disabled && next) return
    setOpen(next)
    if (next) void loadBase()
  }

  async function toggleRevisions(node: TestPointTreeNode) {
    if (revisionTarget === node.node_id) {
      revisionSequence.current += 1
      setRevisionTarget('')
      setRevisions(null)
      return
    }
    const sequence = ++revisionSequence.current
    setRevisionTarget(node.node_id)
    setRevisions({ status: 'loading' })
    try {
      const items = await getRevisionHistory(node.node_id, node.latest_revision_ver)
      if (mounted.current && sequence === revisionSequence.current)
        setRevisions({ status: 'ready', value: items })
    } catch (error: unknown) {
      if (mounted.current && sequence === revisionSequence.current)
        setRevisions({ status: 'error', message: errorText(error) })
    }
  }

  function isSelected(kind: ReferenceKind, targetId: string, revisionVer?: number) {
    const key = referenceKey(kind, targetId, revisionVer)
    return value.some((item) => pickedReferenceKey(item) === key)
  }

  function toggle(reference: PickedReference) {
    const key = pickedReferenceKey(reference)
    if (value.some((item) => pickedReferenceKey(item) === key)) {
      onChange(value.filter((item) => pickedReferenceKey(item) !== key))
      return
    }
    // 同一用例的“最新”和“指定修订”只保留一种，避免重复展开。
    const replacesPoint = reference.kind === 'testpoint' || reference.kind === 'testpoint_revision'
    const kept = value.filter((item) => {
      if (!replacesPoint) return true
      if (item.kind !== 'testpoint' && item.kind !== 'testpoint_revision') return true
      return item.targetId !== reference.targetId
    })
    onChange([...kept, reference])
  }

  const term = query.trim().toLowerCase()
  const matches = (...values: (string | null | undefined)[]) =>
    !term || values.some((value) => value?.toLowerCase().includes(term))

  function renderVersions(versions: string[]) {
    const items = versions.filter((version) => matches(version))
    if (!items.length)
      return (
        <Empty
          className="reference-picker-empty"
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={versions.length ? '没有匹配的项目版本' : '当前项目暂无版本'}
        />
      )
    return (
      <div className="reference-picker-list">
        {items.map((version) => (
          <OptionButton
            key={version}
            title={version}
            selected={isSelected('project_version', version)}
            onClick={() =>
              toggle({
                kind: 'project_version',
                targetId: version,
                label: version,
              })
            }
          />
        ))}
      </div>
    )
  }

  function renderSections() {
    const items = library.sections.filter((section) => matches(section.name, section.path))
    if (!items.length)
      return (
        <Empty
          className="reference-picker-empty"
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={library.sections.length ? '没有匹配的目录' : '当前项目暂无目录'}
        />
      )
    return (
      <div className="reference-picker-list">
        {items.map((section) => (
          <OptionButton
            key={section.id}
            title={section.name}
            detail={section.path}
            selected={isSelected('section', section.id)}
            onClick={() =>
              toggle({
                kind: 'section',
                targetId: section.id,
                label: section.name,
                detail: section.path,
              })
            }
          />
        ))}
      </div>
    )
  }

  function renderPoints() {
    const items = library.points.filter(({ node, path }) => matches(node.name, path))
    if (!items.length)
      return (
        <Empty
          className="reference-picker-empty"
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={library.points.length ? '没有匹配的用例' : '当前项目暂无用例'}
        />
      )
    return (
      <div className="reference-picker-list">
        {items.map(({ node, path }) => (
          <div className="reference-point" key={node.node_id}>
            <div className="reference-option-pair">
              <OptionButton
                title={node.name}
                detail={`${path} · 最新 r${node.latest_revision_ver}`}
                selected={isSelected('testpoint', node.node_id)}
                onClick={() =>
                  toggle({
                    kind: 'testpoint',
                    targetId: node.node_id,
                    label: node.name,
                    detail: path,
                  })
                }
              />
              <Button
                size="small"
                type="text"
                aria-label={`选择 ${node.name} 的修订`}
                loading={revisionTarget === node.node_id && revisions?.status === 'loading'}
                onClick={() => void toggleRevisions(node)}
              >
                修订
              </Button>
            </div>
            {revisionTarget === node.node_id && revisions && (
              <div className="reference-revisions">
                {revisions.status === 'loading' && (
                  <Spin size="small" aria-label="正在读取修订历史" />
                )}
                {revisions.status === 'error' && (
                  <Alert
                    type="error"
                    showIcon
                    title="读取修订失败"
                    description={revisions.message}
                  />
                )}
                {revisions.status === 'ready' &&
                  (revisions.value.length ? (
                    revisions.value.map((revision) => (
                      <OptionButton
                        key={revision.revision_ver}
                        title={`v${revision.revision_ver} · ${revision.name}`}
                        detail={revision.description || '无描述'}
                        side={
                          <Tag color={revision.status === 'frozen' ? 'success' : 'warning'}>
                            {revision.status === 'frozen' ? '冻结' : '草稿'}
                          </Tag>
                        }
                        selected={isSelected(
                          'testpoint_revision',
                          node.node_id,
                          revision.revision_ver,
                        )}
                        onClick={() =>
                          toggle({
                            kind: 'testpoint_revision',
                            targetId: node.node_id,
                            revisionVer: revision.revision_ver,
                            label: node.name,
                            detail: revision.name,
                          })
                        }
                      />
                    ))
                  ) : (
                    <p className="muted">该用例暂无修订。</p>
                  ))}
              </div>
            )}
          </div>
        ))}
      </div>
    )
  }

  function renderRuns(tasks: TaskSummary[]) {
    if (!tasks.length)
      return (
        <Empty
          className="reference-picker-empty"
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="当前项目暂无任务"
        />
      )
    if (runs.status === 'idle' || runs.status === 'loading')
      return (
        <div className="reference-picker-empty">
          <Spin aria-label="正在读取执行记录" />
        </div>
      )
    if (runs.status === 'error')
      return (
        <Alert
          type="error"
          showIcon
          title="读取执行记录失败"
          description={runs.message}
          action={
            <Button size="small" onClick={() => void loadRuns(tasks)}>
              重试
            </Button>
          }
        />
      )
    const items = runs.value.filter((run) => matches(run.task_name, run.run_id))
    if (!items.length)
      return (
        <Empty
          className="reference-picker-empty"
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={runs.value.length ? '没有匹配的执行记录' : '当前项目暂无执行记录'}
        />
      )
    return (
      <div className="reference-picker-list">
        {items.map((run) => (
          <OptionButton
            key={run.run_id}
            title={run.task_name || run.run_id}
            detail={`${run.run_id} · 通过 ${run.counts.passed}/${run.counts.total} · ${runTime(run.received_at)}`}
            selected={isSelected('task_run', run.run_id)}
            onClick={() =>
              toggle({
                kind: 'task_run',
                targetId: run.run_id,
                label: run.task_name || run.run_id,
                detail: run.run_id,
              })
            }
          />
        ))}
      </div>
    )
  }

  function renderBody() {
    if (base.status === 'idle' || base.status === 'loading')
      return (
        <div className="reference-picker-empty">
          <Spin aria-label="正在读取引用选项" />
        </div>
      )
    if (base.status === 'error')
      return (
        <Alert
          type="error"
          showIcon
          title="读取引用选项失败"
          description={base.message}
          action={
            <Button size="small" onClick={refresh}>
              重试
            </Button>
          }
        />
      )
    if (kind === 'project_version') return renderVersions(base.value.versions)
    if (kind === 'section') return renderSections()
    if (kind === 'testpoint') return renderPoints()
    return renderRuns(base.value.tasks)
  }

  const pointCount = value.filter(
    (reference) => reference.kind === 'testpoint' || reference.kind === 'testpoint_revision',
  ).length

  const content = (
    <div className={`reference-picker${compact ? ' compact' : ''}`}>
      <div className="reference-picker-head">
        <Segmented
          size="small"
          value={kind}
          onChange={(next) => {
            setKind(next as PickerKind)
            setQuery('')
            setRevisionTarget('')
            setRevisions(null)
          }}
          options={[
            { value: 'project_version', label: referenceKindNames.project_version },
            { value: 'section', label: referenceKindNames.section },
            { value: 'testpoint', label: referenceKindNames.testpoint },
            { value: 'task_run', label: referenceKindNames.task_run },
          ]}
        />
        <Button
          type="text"
          size="small"
          aria-label="刷新引用选项"
          icon={<ReloadOutlined aria-hidden="true" />}
          onClick={refresh}
        />
      </div>
      <Input
        size="small"
        allowClear
        prefix={<SearchOutlined aria-hidden="true" />}
        aria-label="搜索引用对象"
        placeholder="搜索名称或路径"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <div className="reference-picker-body">{renderBody()}</div>
      {value.length > 0 && (
        <p className="muted reference-picker-note">
          已选 {value.length} 条引用，发送时随问题一并提交。
        </p>
      )}
      {pointCount > 5 && (
        <p className="muted reference-picker-note">
          已选用例超过 5 个，后端会改为摘要，模型再按需读取细节。
        </p>
      )}
    </div>
  )

  return (
    <Popover
      arrow={false}
      trigger="click"
      placement="topLeft"
      open={open}
      onOpenChange={openChanged}
      content={content}
    >
      <span className="ai-reference-trigger">
        <Button
          type="text"
          size="small"
          icon={<LinkOutlined aria-hidden="true" />}
          disabled={disabled}
        >
          引用内容{value.length ? ` · ${value.length}` : ''}
        </Button>
      </span>
    </Popover>
  )
}
