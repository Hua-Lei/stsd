import { useEffect, useMemo, useState } from 'react'
import { copyText } from '../utils/browser'
import {
  Alert,
  App,
  Button,
  Checkbox,
  Descriptions,
  Divider,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Spin,
  Tag,
} from 'antd'
import {
  CloseOutlined,
  CopyOutlined,
  DownloadOutlined,
  ReloadOutlined,
  RobotOutlined,
  SaveOutlined,
} from '@ant-design/icons'
import type { DemoRun, RunItem } from '../types/platform'
import type { HttpTraceView } from '../features/task/types'
import { getRevisionTraces, listRuns } from '../features/task/api'
import { getTestPointRevision } from '../features/library/api'
import MarkdownText from './MarkdownText'
import {
  addAnalysisVerification,
  assistAnalysis,
  confirmAnalysis,
  createAnalysis,
  exportAnalysis,
  getAnalysis,
  getDefectReport,
  reopenAnalysis,
  updateAnalysis,
} from '../features/analysis/api'
import { CategoryTag } from '../features/analysis/presentation'
import { categoryLabels, statusLabel } from '../features/analysis/labels'
import type {
  AnalysisCategory,
  AnalysisContent,
  AnalysisSummary,
  AnalysisView,
  DefectReportView,
  EvidenceRefView,
  ExportResultView,
} from '../features/analysis/types'

interface Props {
  open: boolean
  projectId: string
  actorId: string
  run: DemoRun
  item: RunItem
  summary?: AnalysisSummary
  onClose: () => void
  onChanged: (view: AnalysisView) => void
}

interface FormValues {
  category?: AnalysisCategory
  basis: string
  expected: string
  actual: string
  repro_steps: string
  environment: string
}

interface TraceState {
  status: 'idle' | 'loading' | 'ready' | 'error'
  items: HttpTraceView[]
  message?: string
}

const categoryOptions = (Object.keys(categoryLabels) as AnalysisCategory[]).map((value) => ({
  value,
  label: categoryLabels[value],
}))

const errorText = (error: unknown) =>
  error instanceof Error ? error.message : '请求失败，请重试。'

function failedChecks(item: RunItem) {
  return (item.checks ?? []).filter(
    (check) => check.status === 'failed' || check.status === 'error',
  )
}

function actualText(item: RunItem) {
  const failed = failedChecks(item)[0]
  return failed?.message || item.output.slice(-1000)
}

function reproText(run: DemoRun, item: RunItem) {
  return [
    `1. 项目版本 ${run.projectVersion || '未标注'}`,
    `2. 执行任务 ${run.taskName}（${run.taskId}）`,
    `3. 运行 ${run.id}`,
    `4. 测试点 ${item.name}（${item.id} r${item.revision}）`,
  ].join('\n')
}

function defaultValues(
  run: DemoRun,
  item: RunItem,
): { values: Partial<FormValues>; evidenceChecks: string[] } {
  const failed = failedChecks(item)
  return {
    values: {
      category: undefined,
      basis: '',
      expected: '',
      actual: actualText(item),
      repro_steps: reproText(run, item),
      environment: run.targetBaseUrl || '',
    },
    evidenceChecks: failed.map((check) => check.name),
  }
}

export default function AnalysisPanel({
  open,
  projectId,
  actorId,
  run,
  item,
  summary,
  onClose,
  onChanged,
}: Props) {
  const [form] = Form.useForm<FormValues>()
  const { message } = App.useApp()
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [assisting, setAssisting] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [detail, setDetail] = useState<AnalysisView | null>(null)
  const [loadError, setLoadError] = useState('')
  const [checkNames, setCheckNames] = useState<string[]>([])
  const [traceIndexes, setTraceIndexes] = useState<number[]>([])
  const [includeOutput, setIncludeOutput] = useState(false)
  const [suggestedCategory, setSuggestedCategory] = useState<AnalysisCategory | null>(null)
  const [modelAnalysis, setModelAnalysis] = useState('')
  const [traces, setTraces] = useState<TraceState>({ status: 'idle', items: [] })
  const [report, setReport] = useState<DefectReportView | null>(null)
  const [reportOpen, setReportOpen] = useState(false)
  const [verRuns, setVerRuns] = useState<
    { run_id: string; task_id: string; task_name: string }[]
  >([])
  const [verRunId, setVerRunId] = useState('')
  const [verNote, setVerNote] = useState('')
  const [verSaving, setVerSaving] = useState(false)
  const category = Form.useWatch('category', form) as AnalysisCategory | undefined
  const confirmed = detail?.status === 'confirmed'

  useEffect(() => {
    if (!open || !detail || detail.category !== 'product_defect' || detail.status !== 'confirmed') {
      return
    }
    let cancelled = false
    void listRuns(undefined, 100)
      .then((items) => {
        if (!cancelled)
          setVerRuns(
            items.map((item) => ({
              run_id: item.run_id,
              task_id: item.task_id,
              task_name: item.task_name,
            })),
          )
      })
      .catch(() => {
        if (!cancelled) setVerRuns([])
      })
    return () => {
      cancelled = true
    }
  }, [open, detail])

  async function registerVerification() {
    if (!detail || !verRunId) return
    setVerSaving(true)
    try {
      const next = await addAnalysisVerification(
        projectId,
        detail.analysis_id,
        { run_id: verRunId, note: verNote },
        actorId,
      )
      setDetail(next)
      onChanged(next)
      setVerRunId('')
      setVerNote('')
      await message.success('已登记回归验证记录')
    } catch (error) {
      await message.error(errorText(error))
    } finally {
      setVerSaving(false)
    }
  }

  useEffect(() => {
    if (!open) {
      setReportOpen(false)
      return
    }
    setReportOpen(false)
    if (item.status === 'passed') {
      setLoading(false)
      setDetail(null)
      setLoadError('')
      setReport(null)
      setSuggestedCategory(null)
      setModelAnalysis('')
      return
    }
    let cancelled = false
    setLoading(true)
    setDetail(null)
    setLoadError('')
    setTraces({ status: 'idle', items: [] })
    setReport(null)
    const initial = defaultValues(run, item)
    form.resetFields()
    form.setFieldsValue(initial.values)
    setCheckNames(initial.evidenceChecks)
    setTraceIndexes([])
    setIncludeOutput(false)
    setSuggestedCategory(null)
    setModelAnalysis('')

    if (!summary) {
      setLoading(false)
      getTestPointRevision(item.id, item.revision)
        .then((revision) => {
          if (!cancelled && revision.description && !form.getFieldValue('expected')) {
            form.setFieldsValue({ expected: revision.description })
          }
        })
        .catch(() => undefined)
      return
    }
    getAnalysis(projectId, summary.analysis_id)
      .then((view) => {
        if (cancelled) return
        setDetail(view)
        setSuggestedCategory(view.suggested_category)
        setModelAnalysis(view.model_analysis)
        form.setFieldsValue({
          category: view.category ?? undefined,
          basis: view.basis,
          expected: view.defect?.expected ?? '',
          actual: view.defect?.actual ?? '',
          repro_steps: view.defect?.repro_steps ?? '',
          environment: view.defect?.environment ?? view.target_base_url,
        })
        applyEvidence(view.evidence)
      })
      .catch((error) => {
        if (!cancelled) setLoadError(errorText(error))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [open, summary, projectId, run, item, form])

  function applyEvidence(evidence: EvidenceRefView[]) {
    setCheckNames(
      evidence
        .filter((ref) => ref.kind === 'check')
        .map((ref) => ref.check_name || ref.label)
        .filter(Boolean),
    )
    setTraceIndexes(
      evidence
        .filter((ref) => ref.kind === 'http_trace' && ref.trace_index !== null)
        .map((ref) => ref.trace_index as number),
    )
    setIncludeOutput(evidence.some((ref) => ref.kind === 'output'))
  }

  function buildEvidence(): EvidenceRefView[] {
    const refs: EvidenceRefView[] = []
    for (const name of checkNames) {
      const check = (item.checks ?? []).find((candidate) => candidate.name === name)
      refs.push({
        kind: 'check',
        label: name,
        check_name: name,
        trace_index: null,
        excerpt: check?.message ?? '',
        note: '',
      })
    }
    for (const index of traceIndexes) {
      const trace = traces.items[index]
      refs.push({
        kind: 'http_trace',
        label: trace ? `${trace.method} ${trace.url}` : `HTTP #${index + 1}`,
        check_name: trace?.check_name ?? '',
        trace_index: index,
        excerpt: '',
        note: '',
      })
    }
    if (includeOutput && item.output) {
      refs.push({
        kind: 'output',
        label: '原始输出',
        check_name: '',
        trace_index: null,
        excerpt: item.output.slice(-1000),
        note: '',
      })
    }
    return refs
  }

  function contentFrom(values: FormValues): AnalysisContent {
    const defect = values.category === 'product_defect'
    return {
      category: values.category ?? null,
      basis: values.basis ?? '',
      suggested_category: suggestedCategory,
      model_analysis: modelAnalysis,
      evidence: buildEvidence(),
      expected: defect ? values.expected ?? '' : '',
      actual: defect ? values.actual ?? '' : '',
      repro_steps: defect ? values.repro_steps ?? '' : '',
      environment: defect ? values.environment ?? '' : '',
    }
  }

  async function persist(): Promise<AnalysisView> {
    const values = await form.validateFields()
    const content = contentFrom(values)
    if (detail) {
      return updateAnalysis(projectId, detail.analysis_id, content, actorId)
    }
    return createAnalysis(
      projectId,
      {
        ...content,
        run_id: run.id,
        testpoint_id: item.id,
        revision_ver: item.revision,
      },
      actorId,
    )
  }

  function waitingForDetail() {
    if (summary && !detail) {
      void message.warning('研判尚未读取完成，请关闭后重试')
      return true
    }
    return false
  }

  async function save() {
    if (waitingForDetail()) return
    setSaving(true)
    try {
      const view = await persist()
      setDetail(view)
      onChanged(view)
      await message.success('研判草稿已保存')
    } catch (error) {
      await message.error(errorText(error))
    } finally {
      setSaving(false)
    }
  }

  async function confirm() {
    if (waitingForDetail()) return
    setSaving(true)
    try {
      const view = await persist()
      const next = await confirmAnalysis(projectId, view.analysis_id, actorId)
      setDetail(next)
      onChanged(next)
      if (next.export) {
        await message.success(
          `研判已确认，已自动保存 Markdown：${next.export.file_name}`,
        )
      } else if (next.export_error) {
        await message.warning(
          `研判已确认，但 Markdown 自动保存失败：${next.export_error}`,
        )
      } else {
        await message.success('研判已确认')
      }
    } catch (error) {
      await message.error(errorText(error))
    } finally {
      setSaving(false)
    }
  }

  async function reopen() {
    if (!detail) return
    setSaving(true)
    try {
      const next = await reopenAnalysis(projectId, detail.analysis_id, actorId)
      setDetail(next)
      onChanged(next)
      await message.success('已撤回确认，可以继续修改')
    } catch (error) {
      await message.error(errorText(error))
    } finally {
      setSaving(false)
    }
  }

  function triggerDownload(exported: ExportResultView) {
    const blob = new Blob([exported.content], {
      type: 'text/markdown;charset=utf-8',
    })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = exported.file_name
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  }

  async function exportMarkdown() {
    if (item.status === 'passed' || exporting) return
    setExporting(true)
    try {
      let current = detail
      if (!confirmed) {
        current = await persist()
        setDetail(current)
        onChanged(current)
      }
      if (!current) return
      const exported = await exportAnalysis(
        projectId,
        current.analysis_id,
        actorId,
      )
      triggerDownload(exported)
      await message.success(`已导出：${exported.file_name}`)
    } catch (error) {
      await message.error(errorText(error))
    } finally {
      setExporting(false)
    }
  }

  async function openReport() {
    if (!detail) {
      await message.warning('请先保存研判')
      return
    }
    try {
      const next = await getDefectReport(projectId, detail.analysis_id)
      setReport(next)
      setReportOpen(true)
    } catch (error) {
      await message.error(errorText(error))
    }
  }

  async function loadTraces() {
    setTraces({ status: 'loading', items: [] })
    try {
      const items = await getRevisionTraces(run.id, item.id, item.revision)
      setTraces({ status: 'ready', items })
    } catch (error) {
      setTraces({ status: 'error', items: [], message: errorText(error) })
    }
  }

  async function runAssist() {
    if (item.status === 'passed' || assisting) return
    setAssisting(true)
    try {
      const suggestion = await assistAnalysis(
        projectId,
        { run_id: run.id, testpoint_id: item.id, revision_ver: item.revision },
        actorId,
      )
      setSuggestedCategory(suggestion.category)
      setModelAnalysis(suggestion.model_analysis)
      const current = form.getFieldsValue()
      form.setFieldsValue({
        category: suggestion.category ?? current.category,
        basis: suggestion.basis || current.basis || '',
        expected: suggestion.expected || current.expected || '',
        actual: suggestion.actual || current.actual || '',
        repro_steps: suggestion.repro_steps || current.repro_steps || '',
        environment: suggestion.environment || current.environment || '',
      })
      await message.success('模型分析完成，请核对后保存或确认')
    } catch (error) {
      await message.error(errorText(error))
    } finally {
      setAssisting(false)
    }
  }

  const checkOptions = useMemo(
    () =>
      (item.checks ?? []).map((check) => ({
        value: check.name,
        label: `${check.name} · ${check.status}`,
      })),
    [item.checks],
  )

  function copyReport() {
    if (!report) return
    const lines = [
      `# 缺陷报告：${report.testpoint_name || report.testpoint_id}`,
      '',
      `- 运行：${report.run_id}`,
      `- 测试点：${report.testpoint_id} r${report.revision_ver}`,
      `- 版本：${report.version}`,
      `- 环境：${report.environment}`,
      '',
      `## 预期\n${report.expected}`,
      '',
      `## 实际\n${report.actual}`,
      '',
      `## 重现步骤\n${report.repro_steps}`,
      '',
      `## 证据\n${report.evidence.map((item) => `- ${item.label || item.kind}${item.note ? `：${item.note}` : ''}`).join('\n') || '（无）'}`,
    ]
    void copyText(lines.join('\n')).then((ok) =>
      ok ? message.success('缺陷报告已复制') : message.error('复制失败，请手动选择内容'),
    )
  }

  return (
    <div className="analysis-panel-content">

      <header className="detail-panel-heading analysis-panel-heading">
        <div>
          <span className="eyebrow">TRIAGE</span>
          <h2>失败研判</h2>
          <span className="muted">
            {run.taskName} · {item.name} · r{item.revision}
          </span>
        </div>
        <Space>
          {item.status === 'passed' ? (
            <Tag>无需研判</Tag>
          ) : detail ? (
            <Tag>{statusLabel(detail.status)}</Tag>
          ) : (
            <Tag>未保存</Tag>
          )}
          {item.status !== 'passed' && detail ? (
            <CategoryTag category={detail.category} />
          ) : null}
          <Button
            aria-label="关闭研判"
            type="text"
            icon={<CloseOutlined aria-hidden="true" />}
            onClick={onClose}
          />
        </Space>
      </header>
      {item.status !== 'passed' ? (
        <div className="analysis-panel-actions">
          <Space wrap>
          {detail?.category === 'product_defect' ? (
            <Button size="small" onClick={() => void openReport()}>
              预览报告
            </Button>
          ) : null}
          {confirmed ? (
            <Button size="small" loading={saving} onClick={() => void reopen()}>
              撤回确认
            </Button>
          ) : (
            <>
              <Button
                size="small"
                icon={<SaveOutlined aria-hidden="true" />}
                loading={saving}
                onClick={() => void save()}
              >
                保存草稿
              </Button>
              <Button
                size="small"
                type="primary"
                loading={saving}
                onClick={() => void confirm()}
              >
                确认研判
              </Button>
            </>
          )}
          <Button
            size="small"
            icon={<DownloadOutlined aria-hidden="true" />}
            loading={exporting}
            disabled={saving || assisting}
            onClick={() => void exportMarkdown()}
          >
            导出 Markdown
          </Button>
          </Space>
        </div>
      ) : null}
      <div className="analysis-panel-scroll">
        {item.status === 'passed' ? (
          <div className="analysis-empty">
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="该用例已通过，无需研判"
            />
            <p className="muted">从执行记录中选择一条未通过的用例进行研判。</p>
          </div>
        ) : loading ? (
          <div className="analysis-loading">
            <Spin />
            <span className="muted">正在读取研判…</span>
          </div>
        ) : (
          <Form form={form} layout="vertical" disabled={confirmed}>
            {loadError ? <Alert type="error" showIcon title="读取研判失败" description={loadError} /> : null}
            <div className="analysis-run-summary">
              <Descriptions size="small" column={2}>
                <Descriptions.Item label="任务" span={2}>
                  <strong>{run.taskName || run.taskId}</strong>
                </Descriptions.Item>
                <Descriptions.Item label="测试点" span={2}>
                  <div className="analysis-testpoint-cell">
                    <span>{item.name}</span>
                    <code className="analysis-code-pill">
                      {item.id} · r{item.revision}
                    </code>
                  </div>
                </Descriptions.Item>
                <Descriptions.Item label="运行">
                  <code className="analysis-code-inline">{run.id}</code>
                </Descriptions.Item>
                <Descriptions.Item label="执行结果">
                  <Tag color={item.status === 'failed' || item.status === 'error' ? 'error' : 'default'}>
                    {item.status}
                  </Tag>
                </Descriptions.Item>
                <Descriptions.Item label="项目版本">{run.projectVersion || '—'}</Descriptions.Item>
                <Descriptions.Item label="执行目标">
                  <span className="analysis-code-inline">{run.targetBaseUrl || '—'}</span>
                </Descriptions.Item>
              </Descriptions>
            </div>

            <div className="analysis-assist">
              <Button
                type="dashed"
                icon={<RobotOutlined aria-hidden="true" />}
                loading={assisting}
                disabled={confirmed || saving}
                onClick={() => void runAssist()}
              >
                开始模型辅助研判
              </Button>
              <span className="muted">
                点击后才会调用模型，分析结果会填入下方表单。
              </span>
            </div>
            {modelAnalysis ? (
              <div className="analysis-model">
                <div className="section-title">
                  <h3>模型分析</h3>
                  {suggestedCategory ? (
                    <Tag color="processing">
                      建议：{categoryLabels[suggestedCategory]}
                    </Tag>
                  ) : null}
                </div>
                <MarkdownText text={modelAnalysis} className="analysis-markdown" />
              </div>
            ) : null}

            <Divider titlePlacement="start">判定</Divider>
            <Form.Item name="category" label="分类">
              <Select
                allowClear
                placeholder="选择失败原因分类"
                options={categoryOptions}
                onChange={(value) => {
                  if (value !== 'product_defect') {
                    form.setFieldsValue({
                      expected: '',
                      actual: actualText(item),
                      repro_steps: '',
                      environment: '',
                    })
                  }
                }}
              />
            </Form.Item>
            <Form.Item name="basis" label="判定依据">
              <Input.TextArea rows={3} placeholder="说明为什么归到这一类" />
            </Form.Item>

            {category === 'product_defect' ? (
              <>
                <Divider titlePlacement="start">缺陷报告</Divider>
                <Form.Item name="expected" label="预期结果">
                  <Input.TextArea rows={2} placeholder="被测系统本应返回什么" />
                </Form.Item>
                <Form.Item name="actual" label="实际结果">
                  <Input.TextArea rows={2} placeholder="实际观察到了什么" />
                </Form.Item>
                <Form.Item name="repro_steps" label="重现步骤">
                  <Input.TextArea rows={4} />
                </Form.Item>
                <Form.Item name="environment" label="环境">
                  <Input.TextArea rows={2} placeholder="目标地址、运行时、依赖等" />
                </Form.Item>
              </>
            ) : null}

            <Divider titlePlacement="start">执行证据</Divider>
            <div className="analysis-evidence">
              {checkOptions.length ? (
                <>
                  <strong>子检查项</strong>
                  <Checkbox.Group
                    value={checkNames}
                    options={checkOptions}
                    disabled={confirmed}
                    onChange={(values) => setCheckNames(values as string[])}
                  />
                </>
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本次执行没有子检查项" />
              )}
              <Checkbox
                checked={includeOutput}
                disabled={confirmed}
                onChange={(event) => setIncludeOutput(event.target.checked)}
              >
                将原始输出尾部作为证据
              </Checkbox>
              <Space>
                <Button
                  size="small"
                  icon={<ReloadOutlined aria-hidden="true" />}
                  loading={traces.status === 'loading'}
                  onClick={() => void loadTraces()}
                >
                  读取 HTTP 流量
                </Button>
                {traces.status === 'error' ? <span className="muted">{traces.message}</span> : null}
                {traces.status === 'ready' && !traces.items.length ? (
                  <span className="muted">没有 HTTP 流量</span>
                ) : null}
              </Space>
              {traces.items.length ? (
                <Checkbox.Group
                  value={traceIndexes}
                  disabled={confirmed}
                  onChange={(values) => setTraceIndexes(values as number[])}
                  options={traces.items.map((trace, index) => ({
                    value: index,
                    label: `#${index + 1} ${trace.method} ${trace.url}${trace.status_code ? ` · ${trace.status_code}` : ''}`,
                  }))}
                />
              ) : null}
            </div>
          </Form>
        )}
        {detail?.category === 'product_defect' && detail.status === 'confirmed' && (
          <section className="analysis-verifications">
            <Divider titlePlacement="start">回归验证记录</Divider>
            <p className="muted">复测结果与结论由服务端根据真实执行结果生成，不可手动填写。</p>
            {(detail.verifications ?? []).length ? (
              <ul className="analysis-evidence-list">
                {(detail.verifications ?? []).map((item) => (
                  <li key={item.verification_id}>
                    <Space wrap>
                      <strong>{item.verify_run_id}</strong>
                      <Tag
                        color={
                          item.conclusion === 'fixed'
                            ? 'success'
                            : item.conclusion === 'still_failing'
                              ? 'error'
                              : 'default'
                        }
                      >
                        {item.conclusion === 'fixed'
                          ? '已修复'
                          : item.conclusion === 'still_failing'
                            ? '仍失败'
                            : '无法判定'}
                      </Tag>
                      <Tag>{item.verify_result_status || '—'}</Tag>
                      <Tag>r{item.verify_revision_ver}</Tag>
                      {item.verify_revision_ver !== detail.revision_ver ? (
                        <Tag color="blue">
                          用例已重审 r{detail.revision_ver} → r{item.verify_revision_ver}
                        </Tag>
                      ) : null}
                    </Space>
                    <div className="muted">
                      {item.verify_env_name || '—'} · {item.verify_target_version || '—'} ·{' '}
                      {item.verify_target_base_url || '—'} · {item.verified_by || '—'} ·{' '}
                      {item.verified_at || '—'}
                      {item.note ? ` · 备注：${item.note}` : ''}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <span className="muted">尚无回归验证记录</span>
            )}
            <Space wrap style={{ marginTop: 8 }}>
              <Select
                aria-label="选择回归验证 Run"
                style={{ minWidth: 260 }}
                value={verRunId || undefined}
                placeholder="选择回归验证 Run"
                options={verRuns.map((item) => ({
                  value: item.run_id,
                  label: `${item.task_name || item.task_id} · ${item.run_id.slice(-8)}`,
                }))}
                onChange={(value) => setVerRunId(value ?? '')}
              />
              <Input
                aria-label="回归验证备注"
                style={{ width: 180 }}
                value={verNote}
                placeholder="备注（可选）"
                onChange={(event) => setVerNote(event.target.value)}
              />
              <Button
                size="small"
                type="primary"
                loading={verSaving}
                disabled={!verRunId}
                onClick={() => void registerVerification()}
              >
                登记回归验证
              </Button>
            </Space>
          </section>
        )}
      </div>

      <Modal
        open={reportOpen}
        onCancel={() => setReportOpen(false)}
        title="缺陷报告"
        width={680}
        footer={[
          <Button key="copy" icon={<CopyOutlined aria-hidden="true" />} onClick={copyReport}>
            复制为 Markdown
          </Button>,
          <Button key="close" type="primary" onClick={() => setReportOpen(false)}>
            关闭
          </Button>,
        ]}
      >
        {report ? (
          <Descriptions column={1} size="small" bordered>
            <Descriptions.Item label="测试点">
              {report.testpoint_name || report.testpoint_id} · r{report.revision_ver}
            </Descriptions.Item>
            <Descriptions.Item label="预期">{report.expected || '—'}</Descriptions.Item>
            <Descriptions.Item label="实际">{report.actual || '—'}</Descriptions.Item>
            <Descriptions.Item label="重现步骤">
              <pre className="analysis-pre">{report.repro_steps || '—'}</pre>
            </Descriptions.Item>
            <Descriptions.Item label="版本">{report.version || '—'}</Descriptions.Item>
            <Descriptions.Item label="环境">{report.environment || '—'}</Descriptions.Item>
            <Descriptions.Item label="证据">
              {report.evidence.length ? (
                <ul className="analysis-evidence-list">
                  {report.evidence.map((ref, index) => (
                    <li key={`${ref.kind}:${index}`}>
                      {ref.label || ref.check_name || ref.kind}
                      {ref.note ? `：${ref.note}` : ''}
                      {ref.excerpt ? <pre className="analysis-pre">{ref.excerpt}</pre> : null}
                    </li>
                  ))}
                </ul>
              ) : (
                '—'
              )}
            </Descriptions.Item>
          </Descriptions>
        ) : null}
      </Modal>
    </div>
  )
}
