import { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  App,
  AutoComplete,
  Button,
  Form,
  Input,
  Modal,
  Select,
  Spin,
  Tag,
  Tooltip,
} from 'antd'
import {
  AimOutlined,
  CheckCircleOutlined,
  DeleteOutlined,
  DownOutlined,
  EditOutlined,
  PlusOutlined,
  ReloadOutlined,
  SettingOutlined,
  StopOutlined,
  UpOutlined,
} from '@ant-design/icons'
import {
  getProjectVersionCoverage,
  type RequirementCoverageItem,
  type VersionCoverageView,
} from '../features/access/api'
import { updateBackendVersionScope } from '../features/access/projects'
import type {
  ExclusionItem,
  ProjectVersion,
  ProjectWorkspace,
  ScopeItem,
  ScopeItemKind,
  VersionScope,
} from '../types/platform'

interface EndpointOption {
  value: string
  label: string
}

interface ScopeFormValues {
  summary: string
  in_scope: ScopeItem[]
  exclusions: ExclusionItem[]
}

interface CoverageFetchState {
  key: string
  status: 'ready' | 'error'
  data?: VersionCoverageView
  message?: string
}

interface EnvironmentSummary {
  id: string
  name: string
  targetVersion: string
  isDefault: boolean
}

const KIND_LABELS: Record<ScopeItemKind, string> = {
  requirement: '需求',
  endpoint: '接口',
  other: '其他',
}

const KIND_COLORS: Record<ScopeItemKind, string> = {
  requirement: 'blue',
  endpoint: 'cyan',
  other: 'default',
}

function emptyScope(): VersionScope {
  return { summary: '', in_scope: [], exclusions: [] }
}

function readEnvironments(project: ProjectWorkspace): EnvironmentSummary[] {
  const rawConfig = project.webConfig
  if (!rawConfig || typeof rawConfig !== 'object') return []
  const rawEnvs = rawConfig.environments
  if (!Array.isArray(rawEnvs)) return []
  const defaultId =
    typeof rawConfig.default_env_id === 'string' ? rawConfig.default_env_id : ''
  return rawEnvs
    .filter(
      (item): item is Record<string, unknown> =>
        typeof item === 'object' && item !== null && !Array.isArray(item),
    )
    .map((item) => ({
      id: typeof item.id === 'string' ? item.id : '',
      name: typeof item.name === 'string' && item.name.trim() ? item.name.trim() : '未命名环境',
      targetVersion:
        typeof item.target_version === 'string' ? item.target_version.trim() : '',
      isDefault: typeof item.id === 'string' && item.id === defaultId,
    }))
}

function openapiVersionLabel(openapi: Record<string, unknown>): string {
  const info = openapi.info
  if (!info || typeof info !== 'object' || Array.isArray(info)) return '—'
  const version = (info as Record<string, unknown>).version
  return typeof version === 'string' && version.trim() ? version.trim() : '—'
}

function openapiEndpointCount(openapi: Record<string, unknown>): number {
  const paths = openapi.paths
  if (!paths || typeof paths !== 'object' || Array.isArray(paths)) return 0
  let count = 0
  for (const methods of Object.values(paths)) {
    if (!methods || typeof methods !== 'object' || Array.isArray(methods)) continue
    for (const method of Object.keys(methods)) {
      if (['get', 'post', 'put', 'patch', 'delete', 'head', 'options'].includes(method)) {
        count += 1
      }
    }
  }
  return count
}

function computeLocalCoverage(
  project: ProjectWorkspace,
  version: ProjectVersion,
): VersionCoverageView {
  const scope = version.scope ?? emptyScope()
  const frozenPoints = Object.values(project.library.testPoints).filter((tp) =>
    tp.revisions.some((rev) => rev.status === 'frozen'),
  )
  const items: RequirementCoverageItem[] = scope.in_scope
    .filter((item) => item.kind === 'requirement')
    .map((item) => ({
      req_id: item.ref,
      title: item.title,
      note: item.note,
      covered: false,
      frozen_cases: [],
    }))
  return {
    project_id: project.id,
    proj_ver: version.id,
    covered_count: 0,
    total_count: items.length,
    coverage_rate: items.length > 0 ? 0 : null,
    items,
    uncovered_req_ids: items.map((item) => item.req_id),
    frozen_testpoint_count: frozenPoints.length,
    exclusion_count: scope.exclusions.length,
  }
}

export default function VersionScopePanel({
  project,
  version,
  endpointOptions,
  backend,
  actorId,
  onChange,
  onOpenEnvironments,
}: {
  project: ProjectWorkspace
  version: ProjectVersion
  endpointOptions: EndpointOption[]
  backend: boolean
  actorId: string
  onChange: (project: ProjectWorkspace) => void
  onOpenEnvironments?: () => void
}) {
  const { message } = App.useApp()
  const [form] = Form.useForm<ScopeFormValues>()
  const [editOpen, setEditOpen] = useState(false)
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [coverageReload, setCoverageReload] = useState(0)
  const [coverageState, setCoverageState] = useState<CoverageFetchState | null>(null)

  const scope = version.scope ?? emptyScope()
  const fetchKey = backend ? `${project.id}:${version.id}:${coverageReload}` : ''

  useEffect(() => {
    if (!fetchKey) return
    const controller = new AbortController()
    getProjectVersionCoverage(project.id, version.id, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) {
          setCoverageState({ key: fetchKey, status: 'ready', data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setCoverageState({
            key: fetchKey,
            status: 'error',
            message: error instanceof Error ? error.message : '覆盖率统计读取失败',
          })
        }
      })
    return () => controller.abort()
  }, [fetchKey, project.id, version.id])

  const localCoverage = useMemo(
    () => (backend ? undefined : computeLocalCoverage(project, version)),
    [backend, project, version],
  )
  const coverageLoading = backend && coverageState?.key !== fetchKey
  const coverage = backend
    ? coverageState?.key === fetchKey && coverageState.status === 'ready'
      ? coverageState.data
      : undefined
    : localCoverage
  const coverageError =
    backend && coverageState?.key === fetchKey && coverageState.status === 'error'
      ? (coverageState.message ?? '覆盖率统计读取失败')
      : ''

  const coverageByReq = useMemo(() => {
    const map = new Map<string, RequirementCoverageItem>()
    for (const item of coverage?.items ?? []) {
      map.set(item.req_id.trim().toUpperCase(), item)
    }
    return map
  }, [coverage])

  const environments = useMemo(() => readEnvironments(project), [project])
  const apiVerLabel = openapiVersionLabel(version.openapi)
  const apiCount = openapiEndpointCount(version.openapi)

  function openEditModal() {
    setSaveError('')
    form.setFieldsValue({
      summary: scope.summary,
      in_scope: scope.in_scope.map((item) => ({ ...item })),
      exclusions: scope.exclusions.map((item) => ({ ...item })),
    })
    setEditOpen(true)
  }

  async function handleSave(values: ScopeFormValues) {
    if (saving) return
    const nextScope: VersionScope = {
      summary: values.summary?.trim() ?? '',
      in_scope: (values.in_scope ?? []).map((item) => ({
        kind: item.kind ?? 'requirement',
        ref: item.ref.trim(),
        title: item.title?.trim() ?? '',
        note: item.note?.trim() ?? '',
      })),
      exclusions: (values.exclusions ?? []).map((item) => ({
        target: item.target.trim(),
        reason: item.reason?.trim() ?? '',
      })),
    }
    setSaving(true)
    setSaveError('')
    try {
      if (backend) {
        const updated = await updateBackendVersionScope(project, version.id, nextScope, actorId)
        onChange(updated)
        setCoverageReload((v) => v + 1)
      } else {
        onChange({
          ...project,
          versions: project.versions.map((entry) =>
            entry.id === version.id ? { ...entry, scope: nextScope } : entry,
          ),
        })
      }
      setEditOpen(false)
      void message.success('本轮范围与排除项已保存')
    } catch (error: unknown) {
      setSaveError(error instanceof Error ? error.message : '保存范围失败，请重试。')
    } finally {
      setSaving(false)
    }
  }

  const ratioText =
    coverage && coverage.total_count > 0
      ? `${coverage.covered_count} / ${coverage.total_count} (${((coverage.covered_count / coverage.total_count) * 100).toFixed(1)}%)`
      : coverage
        ? '0 / 0 (N/A)'
        : '—'

  return (
    <section className="glass-card version-scope-panel" aria-label="本轮范围、版本与覆盖率">
      <header className="version-scope-head">
        <div>
          <span className="eyebrow">SCOPE & VERSION BASELINE</span>
          <h2>
            <AimOutlined aria-hidden="true" />
            版本基线与本轮测试范围（{version.id}）
          </h2>
        </div>
        <div className="version-scope-head-actions">
          {(scope.in_scope.length > 0 || scope.exclusions.length > 0) && (
            <Button
              size="small"
              icon={
                detailsOpen ? <UpOutlined aria-hidden="true" /> : <DownOutlined aria-hidden="true" />
              }
              onClick={() => setDetailsOpen((open) => !open)}
            >
              {detailsOpen
                ? '收起范围明细'
                : `展开范围明细（${scope.in_scope.length} 纳入 · ${scope.exclusions.length} 排除）`}
            </Button>
          )}
          {backend && (
            <Button
              size="small"
              icon={<ReloadOutlined aria-hidden="true" />}
              loading={coverageLoading}
              onClick={() => setCoverageReload((v) => v + 1)}
            >
              刷新覆盖率
            </Button>
          )}
          <Button
            type="primary"
            size="small"
            icon={<EditOutlined aria-hidden="true" />}
            onClick={openEditModal}
          >
            编辑范围与排除项
          </Button>
        </div>
      </header>

      <div className="version-baseline-strip">
        <div className="version-baseline-cell">
          <span className="version-baseline-label">需求文档版本</span>
          <div className="version-baseline-value">
            <Tag color="geekblue">{version.id}</Tag>
            <span>{version.requirements.length} 份需求文档</span>
          </div>
        </div>
        <div className="version-baseline-cell">
          <span className="version-baseline-label">接口说明版本</span>
          <div className="version-baseline-value">
            <Tag color="cyan">{version.id}</Tag>
            <span>
              OpenAPI {apiVerLabel} · {apiCount} 个接口
            </span>
          </div>
        </div>
        <div className="version-baseline-cell">
          <span className="version-baseline-label">
            被测目标版本
            {backend && onOpenEnvironments && (
              <Button
                type="link"
                size="small"
                icon={<SettingOutlined aria-hidden="true" />}
                onClick={onOpenEnvironments}
                style={{ paddingInline: 4, height: 'auto', fontSize: 12 }}
              >
                管理环境
              </Button>
            )}
          </span>
          <div className="version-baseline-value">
            {backend ? (
              environments.length ? (
                environments.map((env) => (
                  <Tag key={env.id || env.name} color={env.isDefault ? 'green' : 'default'}>
                    {env.name}：{env.targetVersion || '未标注版本'}
                    {env.isDefault ? '（默认）' : ''}
                  </Tag>
                ))
              ) : (
                <span className="muted">暂无环境配置</span>
              )
            ) : (
              <Tag color="green">演示目标：{project.baseUrl || '未配置'}</Tag>
            )}
          </div>
        </div>
      </div>

      <div className="version-coverage-bar">
        {coverageLoading ? (
          <Spin size="small" aria-label="正在计算需求覆盖率" />
        ) : coverageError ? (
          <Alert
            type="warning"
            showIcon
            title="需求覆盖统计读取失败"
            description={coverageError}
            style={{ width: '100%' }}
          />
        ) : (
          <>
            <div className="version-coverage-metrics">
              <span>
                需求覆盖（已冻结用例 / 本轮需求）：<strong>{ratioText}</strong>
              </span>
              <span>
                已冻结有效用例：<strong>{coverage?.frozen_testpoint_count ?? 0}</strong> 个
              </span>
              <span>
                排除项：<strong>{scope.exclusions.length}</strong> 项
              </span>
            </div>
            {coverage && coverage.uncovered_req_ids.length > 0 && (
              <div className="version-uncovered-row">
                <span className="muted">待覆盖需求：</span>
                {coverage.uncovered_req_ids.map((reqId) => (
                  <Tag key={reqId} color="orange">
                    {reqId}
                  </Tag>
                ))}
              </div>
            )}
          </>
        )}
      </div>

      {scope.summary && <p className="version-scope-summary">{scope.summary}</p>}

      {detailsOpen && (scope.in_scope.length > 0 || scope.exclusions.length > 0) && (
        <div className="version-scope-grid">
          <div className="version-scope-box">
            <h3>
              纳入本轮范围
              <Tag variant="filled">{scope.in_scope.length} 项</Tag>
            </h3>
            {scope.in_scope.length ? (
              <ul className="version-scope-list">
                {scope.in_scope.map((item) => {
                  const cov =
                    item.kind === 'requirement'
                      ? coverageByReq.get(item.ref.trim().toUpperCase())
                      : undefined
                  return (
                    <li key={`${item.kind}:${item.ref}`} className="version-scope-item">
                      <div className="version-scope-item-main">
                        <Tag color={KIND_COLORS[item.kind]}>{KIND_LABELS[item.kind]}</Tag>
                        <code>{item.ref}</code>
                        {item.title && <span className="version-scope-item-title">{item.title}</span>}
                        {cov &&
                          (cov.covered ? (
                            <Tooltip
                              title={`已由 ${cov.frozen_cases
                                .map((c) => `${c.name}(r${c.revision_ver})`)
                                .join('、')} 覆盖`}
                            >
                              <Tag color="success" icon={<CheckCircleOutlined aria-hidden="true" />}>
                                已覆盖（{cov.frozen_cases.length}）
                              </Tag>
                            </Tooltip>
                          ) : (
                            <Tag color="warning">未覆盖</Tag>
                          ))}
                      </div>
                      {item.note && <p className="version-scope-item-note">{item.note}</p>}
                    </li>
                  )
                })}
              </ul>
            ) : (
              <p className="muted">尚未登记纳入范围条目。</p>
            )}
          </div>

          <div className="version-scope-box">
            <h3>
              <StopOutlined aria-hidden="true" />
              排除项与原因
              <Tag variant="filled">{scope.exclusions.length} 项</Tag>
            </h3>
            {scope.exclusions.length ? (
              <ul className="version-scope-list">
                {scope.exclusions.map((excl) => (
                  <li key={excl.target} className="version-scope-item">
                    <div className="version-scope-item-main">
                      <Tag color="red">排除</Tag>
                      <code>{excl.target}</code>
                    </div>
                    <p className="version-scope-item-note">{excl.reason || '未填写排除原因'}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">暂无排除项。</p>
            )}
          </div>
        </div>
      )}

      <Modal
        title={`编辑本轮测试范围与排除项（${version.id}）`}
        open={editOpen}
        width={760}
        forceRender
        okText="保存"
        cancelText="取消"
        confirmLoading={saving}
        closable={!saving}
        maskClosable={!saving}
        keyboard={!saving}
        cancelButtonProps={{ disabled: saving }}
        onCancel={() => {
          if (!saving) setEditOpen(false)
        }}
        onOk={() => form.submit()}
      >
        {saveError && (
          <Alert
            type="error"
            showIcon
            title="保存失败"
            description={saveError}
            style={{ marginBottom: 12 }}
          />
        )}
        <Form
          name="version-scope-form"
          form={form}
          layout="vertical"
          disabled={saving}
          onFinish={(values) => void handleSave(values)}
        >
          <Form.Item name="summary" label="本轮范围概述（可选）">
            <Input.TextArea
              rows={2}
              maxLength={4000}
              placeholder="简述本轮测试重点、业务主链路及验收目标"
            />
          </Form.Item>

          <Form.Item label="纳入本轮范围（需求 / 接口 / 场景）">
            <Form.List name="in_scope">
              {(fields, { add, remove }) => (
                <div className="version-scope-form-list">
                  {fields.map(({ key, name, ...restField }) => (
                    <ScopeFormRow
                      key={key}
                      name={name}
                      restField={restField}
                      form={form}
                      endpointOptions={endpointOptions}
                      disabled={saving}
                      onRemove={() => remove(name)}
                    />
                  ))}
                  <Button
                    type="dashed"
                    size="small"
                    icon={<PlusOutlined aria-hidden="true" />}
                    onClick={() => add({ kind: 'requirement', ref: '', title: '', note: '' })}
                  >
                    添加范围条目
                  </Button>
                </div>
              )}
            </Form.List>
          </Form.Item>

          <Form.Item label="排除项与排除原因">
            <Form.List name="exclusions">
              {(fields, { add, remove }) => (
                <div className="version-scope-form-list">
                  {fields.map(({ key, name, ...restField }) => (
                    <div key={key} className="version-scope-form-row version-exclusion-row">
                      <Form.Item
                        {...restField}
                        name={[name, 'target']}
                        rules={[{ required: true, whitespace: true, message: '请填写排除对象' }]}
                        style={{ marginBottom: 0 }}
                      >
                        <Input maxLength={200} placeholder="排除对象（如 REQ-09 或 DELETE /api/admin）" />
                      </Form.Item>
                      <Form.Item
                        {...restField}
                        name={[name, 'reason']}
                        style={{ marginBottom: 0 }}
                      >
                        <Input maxLength={1000} placeholder="排除原因（如 第三方未授权 / 下个迭代交付）" />
                      </Form.Item>
                      <Button
                        type="text"
                        danger
                        aria-label="删除排除项"
                        icon={<DeleteOutlined aria-hidden="true" />}
                        onClick={() => remove(name)}
                      />
                    </div>
                  ))}
                  <Button
                    type="dashed"
                    size="small"
                    icon={<PlusOutlined aria-hidden="true" />}
                    onClick={() => add({ target: '', reason: '' })}
                  >
                    添加排除项
                  </Button>
                </div>
              )}
            </Form.List>
          </Form.Item>
        </Form>
      </Modal>
    </section>
  )
}

function ScopeFormRow({
  name,
  restField,
  form,
  endpointOptions,
  disabled,
  onRemove,
}: {
  name: number
  restField: Record<string, unknown>
  form: ReturnType<typeof Form.useForm<ScopeFormValues>>[0]
  endpointOptions: EndpointOption[]
  disabled: boolean
  onRemove: () => void
}) {
  const kind = (Form.useWatch(['in_scope', name, 'kind'], form) ?? 'requirement') as ScopeItemKind
  return (
    <div className="version-scope-form-row">
      <Form.Item
        {...restField}
        name={[name, 'kind']}
        style={{ marginBottom: 0 }}
      >
        <Select
          disabled={disabled}
          options={[
            { value: 'requirement', label: '需求' },
            { value: 'endpoint', label: '接口' },
            { value: 'other', label: '其他' },
          ]}
        />
      </Form.Item>
      <Form.Item
        {...restField}
        name={[name, 'ref']}
        rules={[{ required: true, whitespace: true, message: '请填写编号或标识' }]}
        style={{ marginBottom: 0 }}
      >
        {kind === 'endpoint' && endpointOptions.length > 0 ? (
          <AutoComplete
            disabled={disabled}
            options={endpointOptions}
            placeholder="如 POST /api/orders"
            filterOption={(inputValue, option) =>
              (option?.value ?? '').toLowerCase().includes(inputValue.toLowerCase())
            }
          />
        ) : (
          <Input
            maxLength={200}
            placeholder={
              kind === 'requirement'
                ? '需求编号（如 REQ-01）'
                : kind === 'endpoint'
                  ? '接口（如 POST /api/orders）'
                  : '范围标识'
            }
          />
        )}
      </Form.Item>
      <Form.Item
        {...restField}
        name={[name, 'title']}
        style={{ marginBottom: 0 }}
      >
        <Input maxLength={200} placeholder="名称/标题（可选）" />
      </Form.Item>
      <Form.Item
        {...restField}
        name={[name, 'note']}
        style={{ marginBottom: 0 }}
      >
        <Input maxLength={1000} placeholder="范围说明（可选）" />
      </Form.Item>
      <Button
        type="text"
        danger
        aria-label="删除范围条目"
        icon={<DeleteOutlined aria-hidden="true" />}
        onClick={onRemove}
      />
    </div>
  )
}
