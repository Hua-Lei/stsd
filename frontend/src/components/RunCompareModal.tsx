import { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  App,
  Button,
  Modal,
  Select,
  Space,
  Spin,
  Table,
  Tag,
} from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import type { DemoRun } from '../types/platform'
import type {
  HttpTraceView,
  RunChangeKind,
  RunComparisonItemView,
  RunComparisonView,
  RunSummary,
} from '../features/task/types'
import { compareRuns, getRevisionTraces } from '../features/task/api'
import { addAnalysisVerification, listAnalyses } from '../features/analysis/api'
import { PerfDiffPanel } from './PerfMetricsPanel'

const changeLabels: Record<RunChangeKind, string> = {
  fixed: '已修复',
  regressed: '新增回归',
  still_failing: '仍失败',
  still_passing: '稳定通过',
  only_in_base: '仅基准有',
  only_in_target: '仅回归有',
  other: '其他',
}

const changeColors: Record<RunChangeKind, string> = {
  fixed: 'success',
  regressed: 'error',
  still_failing: 'orange',
  still_passing: 'default',
  only_in_base: 'purple',
  only_in_target: 'cyan',
  other: 'default',
}

const resultColors: Record<string, string> = {
  passed: 'success',
  failed: 'error',
  error: 'orange',
  not_run: 'default',
}

const resultLabels: Record<string, string> = {
  passed: '通过',
  failed: '失败',
  error: '错误',
  not_run: '未运行',
}

type FilterKey = 'all' | RunChangeKind | 'revision_changed'

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

function RunHead({ title, run }: { title: string; run: RunSummary }) {
  return (
    <div className="run-compare-head">
      <div className="muted">{title}</div>
      <strong>{run.task_name || run.task_id}</strong>
      <div className="muted">Run：{run.run_id}</div>
      <div className="muted">
        版本：{run.project_version || '—'} · 环境：{run.env_name || '—'}
        {run.target_version ? ` · 目标版本：${run.target_version}` : ''}
      </div>
      <div className="muted">地址：{run.target_base_url || '—'}</div>
      <div className="muted">时间：{formatDateTime(run.received_at)}</div>
    </div>
  )
}

interface TraceState {
  status: 'loading' | 'ready' | 'error'
  base?: HttpTraceView[]
  target?: HttpTraceView[]
  message?: string
}

function TraceColumn({ traces }: { traces?: HttpTraceView[] }) {
  if (!traces) return <span className="muted">—</span>
  if (!traces.length) return <span className="muted">没有 HTTP 现场</span>
  return (
    <div className="run-compare-traces">
      {traces.map((trace, index) => (
        <div key={index} className="run-compare-trace">
          <div>
            <Tag color={trace.status_code && trace.status_code < 400 ? 'success' : 'warning'}>
              {trace.status_code ?? 'ERR'}
            </Tag>
            <code>{trace.method}</code> <span>{trace.url}</span>
          </div>
          {trace.request_body ? <pre>{trace.request_body}</pre> : null}
          {trace.response_body ? <pre>{trace.response_body}</pre> : null}
          {trace.error ? <pre>{trace.error}</pre> : null}
        </div>
      ))}
    </div>
  )
}

export default function RunCompareModal({
  open,
  projectId,
  actorId,
  runs,
  initialBaseId,
  initialTargetId,
  onClose,
}: {
  open: boolean
  projectId: string
  actorId: string
  runs: DemoRun[]
  initialBaseId?: string
  initialTargetId?: string
  onClose: () => void
}) {
  const { message } = App.useApp()
  const [baseId, setBaseId] = useState('')
  const [targetId, setTargetId] = useState('')
  const [load, setLoad] = useState<
    | { status: 'idle' }
    | { status: 'loading' }
    | { status: 'error'; message: string }
    | { status: 'ready'; data: RunComparisonView }
  >({ status: 'idle' })
  const [filter, setFilter] = useState<FilterKey>('all')
  const [traces, setTraces] = useState<Record<string, TraceState>>({})
  const [defects, setDefects] = useState<Record<string, string>>({})
  const [registered, setRegistered] = useState<Set<string>>(new Set())

  useEffect(() => {
    if (!open) return
    setBaseId(initialBaseId ?? '')
    setTargetId(initialTargetId ?? '')
    setFilter('all')
    setTraces({})
    setRegistered(new Set())
    setLoad({ status: 'idle' })
  }, [open, initialBaseId, initialTargetId])

  useEffect(() => {
    if (!open || !baseId || !targetId) return
    if (baseId === targetId) {
      setLoad({ status: 'error', message: '请选择两条不同的执行记录' })
      return
    }
    let cancelled = false
    setLoad({ status: 'loading' })
    setTraces({})
    setRegistered(new Set())
    void compareRuns(baseId, targetId)
      .then((data) => {
        if (!cancelled) setLoad({ status: 'ready', data })
      })
      .catch((error: unknown) => {
        if (!cancelled)
          setLoad({
            status: 'error',
            message: error instanceof Error ? error.message : '执行对比失败',
          })
      })
    void listAnalyses(projectId, {
      run_id: baseId,
      category: 'product_defect',
      status: 'confirmed',
      limit: 200,
    })
      .then((items) => {
        if (cancelled) return
        const map: Record<string, string> = {}
        for (const item of items) {
          map[`${item.testpoint_id}:${item.revision_ver}`] = item.analysis_id
        }
        setDefects(map)
      })
      .catch(() => {
        if (!cancelled) setDefects({})
      })
    return () => {
      cancelled = true
    }
  }, [open, projectId, baseId, targetId])

  const options = useMemo(
    () =>
      [...runs]
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
        .map((run) => ({
          value: run.id,
          label: `${run.taskName || run.taskId} · ${formatDateTime(run.createdAt)} · ${run.id.slice(-8)}`,
        })),
    [runs],
  )

  const data = load.status === 'ready' ? load.data : null
  const items = useMemo(() => {
    if (!data) return []
    if (filter === 'all') return data.items
    if (filter === 'revision_changed') return data.items.filter((item) => item.revision_changed)
    return data.items.filter((item) => item.change === filter)
  }, [data, filter])

  async function loadItemTraces(item: RunComparisonItemView) {
    if (!data) return
    setTraces((current) => ({
      ...current,
      [item.testpoint_id]: { status: 'loading' },
    }))
    try {
      const [base, target] = await Promise.all([
        item.base
          ? getRevisionTraces(data.base.run_id, item.testpoint_id, item.base.revision_ver)
          : Promise.resolve(undefined),
        item.target
          ? getRevisionTraces(data.target.run_id, item.testpoint_id, item.target.revision_ver)
          : Promise.resolve(undefined),
      ])
      setTraces((current) => ({
        ...current,
        [item.testpoint_id]: { status: 'ready', base, target },
      }))
    } catch (error) {
      setTraces((current) => ({
        ...current,
        [item.testpoint_id]: {
          status: 'error',
          message: error instanceof Error ? error.message : '读取 HTTP 现场失败',
        },
      }))
    }
  }

  async function registerVerification(item: RunComparisonItemView, analysisId: string) {
    if (!data) return
    try {
      await addAnalysisVerification(
        projectId,
        analysisId,
        { run_id: data.target.run_id },
        actorId,
      )
      setRegistered((current) => new Set(current).add(item.testpoint_id))
      void message.success('已登记为该缺陷的回归验证')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '登记回归验证失败')
    }
  }

  function summaryFilters(view: RunComparisonView): { key: FilterKey; label: string; count: number; color: string }[] {
    const s = view.summary
    return [
      { key: 'all', label: '全部', count: s.total, color: 'default' },
      { key: 'fixed', label: changeLabels.fixed, count: s.fixed, color: changeColors.fixed },
      { key: 'regressed', label: changeLabels.regressed, count: s.regressed, color: changeColors.regressed },
      { key: 'still_failing', label: changeLabels.still_failing, count: s.still_failing, color: changeColors.still_failing },
      { key: 'still_passing', label: changeLabels.still_passing, count: s.still_passing, color: changeColors.still_passing },
      { key: 'revision_changed', label: '修订变更', count: s.revision_changed, color: 'blue' },
      { key: 'only_in_base', label: changeLabels.only_in_base, count: s.only_in_base, color: changeColors.only_in_base },
      { key: 'only_in_target', label: changeLabels.only_in_target, count: s.only_in_target, color: changeColors.only_in_target },
    ]
  }

  return (
    <Modal
      title="两次执行差异对比"
      open={open}
      width={1180}
      footer={
        <Button onClick={onClose}>
          关闭
        </Button>
      }
      onCancel={onClose}
      destroyOnHidden
    >
      <div className="run-compare">
        <div className="run-compare-controls">
          <Space wrap>
            <span>基准（缺陷版）</span>
            <Select
              aria-label="基准执行"
              style={{ minWidth: 280 }}
              value={baseId || undefined}
              options={options}
              onChange={setBaseId}
              placeholder="选择基准 Run"
            />
            <span>回归（修复版/基线）</span>
            <Select
              aria-label="回归执行"
              style={{ minWidth: 280 }}
              value={targetId || undefined}
              options={options}
              onChange={setTargetId}
              placeholder="选择回归 Run"
            />
          </Space>
        </div>
        {load.status === 'loading' && (
          <div className="analysis-loading">
            <Spin />
            <span className="muted">正在对比两次执行…</span>
          </div>
        )}
        {load.status === 'error' && (
          <Alert type="error" showIcon title="执行对比失败" description={load.message} />
        )}
        {data && (
          <>
            <div className="run-compare-heads">
              <RunHead title="基准（缺陷版）" run={data.base} />
              <RunHead title="回归（修复版/基线）" run={data.target} />
            </div>
            <div className="run-compare-filters">
              {summaryFilters(data).map((entry) => (
                <Tag
                  key={entry.key}
                  color={entry.color}
                  className={`run-compare-filter-pill ${filter === entry.key ? 'is-active' : ''}`}
                  onClick={() => setFilter(entry.key)}
                >
                  {entry.label} {entry.count}
                </Tag>
              ))}
            </div>
            <Table<RunComparisonItemView>
              rowKey="testpoint_id"
              size="small"
              pagination={false}
              scroll={{ x: 'max-content' }}
              dataSource={items}
              expandable={{
                expandedRowRender: (item) => {
                  const trace = traces[item.testpoint_id]
                  const analysisId = item.base
                    ? defects[`${item.base.testpoint_id}:${item.base.revision_ver}`]
                    : undefined
                  return (
                    <div className="run-compare-evidence">
                      {item.perf_diff && <PerfDiffPanel diff={item.perf_diff} />}
                      <div className="section-title">
                        <h4>Checks 断言对照</h4>
                      </div>
                      {item.check_diffs.length ? (
                        <Table
                          rowKey="name"
                          size="small"
                          pagination={false}
                          scroll={{ x: 'max-content' }}
                          dataSource={item.check_diffs}
                          rowClassName={(diff) => (diff.changed ? 'run-compare-changed-row' : '')}
                          columns={[
                            { title: '检查项', dataIndex: 'name' },
                            {
                              title: '基准',
                              render: (_: unknown, diff) => (
                                <Tag color={resultColors[diff.base_status ?? ''] ?? 'default'}>
                                  {resultLabels[diff.base_status ?? ''] ?? (diff.base_status ?? '—')}
                                </Tag>
                              ),
                            },
                            {
                              title: '回归',
                              render: (_: unknown, diff) => (
                                <Tag color={resultColors[diff.target_status ?? ''] ?? 'default'}>
                                  {resultLabels[diff.target_status ?? ''] ?? (diff.target_status ?? '—')}
                                </Tag>
                              ),
                            },
                            { title: '基准说明', dataIndex: 'base_message', render: (v: string) => v || '—' },
                            { title: '回归说明', dataIndex: 'target_message', render: (v: string) => v || '—' },
                          ]}
                        />
                      ) : (
                        <span className="muted">没有子检查项</span>
                      )}
                      <div className="section-title">
                        <h4>HTTP 现场对照</h4>
                        <Space>
                          {!(item.perf_diff && !item.base?.trace_count && !item.target?.trace_count) && (
                            <Button
                              size="small"
                              icon={<ReloadOutlined aria-hidden="true" />}
                              loading={trace?.status === 'loading'}
                              disabled={!item.base && !item.target}
                              onClick={() => void loadItemTraces(item)}
                            >
                              加载 HTTP 现场
                            </Button>
                          )}
                          {item.base && item.target && analysisId && (
                            <Button
                              size="small"
                              type="primary"
                              disabled={registered.has(item.testpoint_id)}
                              onClick={() => void registerVerification(item, analysisId)}
                            >
                              {registered.has(item.testpoint_id)
                                ? '已登记回归验证'
                                : '登记为该缺陷的回归验证'}
                            </Button>
                          )}
                        </Space>
                      </div>
                      {item.perf_diff && !item.base?.trace_count && !item.target?.trace_count ? (
                        <span className="muted">性能压测用例仅汇总聚合指标，不记录逐条 HTTP 现场</span>
                      ) : trace?.status === 'error' ? (
                        <Alert type="error" showIcon title="读取 HTTP 现场失败" description={trace.message} />
                      ) : trace?.status === 'ready' ? (
                        <div className="run-compare-traces-grid">
                          <div>
                            <div className="muted">基准（缺陷版）</div>
                            <TraceColumn traces={trace.base} />
                          </div>
                          <div>
                            <div className="muted">回归（修复版/基线）</div>
                            <TraceColumn traces={trace.target} />
                          </div>
                        </div>
                      ) : (
                        <span className="muted">点击“加载 HTTP 现场”后左右并排展示请求与响应</span>
                      )}
                    </div>
                  )
                },
              }}
              columns={[
                {
                  title: '测试点',
                  dataIndex: 'testpoint_name',
                  render: (name: string, item) => (
                    <div>
                      <div>{name || item.testpoint_id}</div>
                      <code className="muted">{item.testpoint_id}</code>
                    </div>
                  ),
                },
                {
                  title: '修订号',
                  width: 150,
                  render: (_: unknown, item) => {
                    if (!item.base && item.target) return `r${item.target.revision_ver}`
                    if (!item.target && item.base) return `r${item.base.revision_ver}`
                    if (!item.base || !item.target) return '—'
                    if (item.revision_changed)
                      return (
                        <span>
                          r{item.base.revision_ver} → r{item.target.revision_ver}{' '}
                          <Tag color="blue">已重审</Tag>
                        </span>
                      )
                    return `r${item.base.revision_ver}`
                  },
                },
                {
                  title: '基准结果',
                  width: 100,
                  render: (_: unknown, item) =>
                    item.base ? (
                      <Tag color={resultColors[item.base.status] ?? 'default'}>
                        {resultLabels[item.base.status] ?? item.base.status}
                      </Tag>
                    ) : (
                      <span className="muted">—</span>
                    ),
                },
                {
                  title: '回归结果',
                  width: 100,
                  render: (_: unknown, item) =>
                    item.target ? (
                      <Tag color={resultColors[item.target.status] ?? 'default'}>
                        {resultLabels[item.target.status] ?? item.target.status}
                      </Tag>
                    ) : (
                      <span className="muted">—</span>
                    ),
                },
                {
                  title: '变化结论',
                  width: 110,
                  render: (_: unknown, item) => (
                    <Tag color={changeColors[item.change]}>{changeLabels[item.change] ?? item.change}</Tag>
                  ),
                },
                {
                  title: '耗时变化',
                  width: 150,
                  render: (_: unknown, item) => {
                    if (!item.base || !item.target) return '—'
                    const delta = item.target.duration_ms - item.base.duration_ms
                    return `${item.base.duration_ms.toFixed(1)} → ${item.target.duration_ms.toFixed(1)} ms (${
                      delta >= 0 ? '+' : ''
                    }${delta.toFixed(1)})`
                  },
                },
              ]}
            />
          </>
        )}
      </div>
    </Modal>
  )
}
