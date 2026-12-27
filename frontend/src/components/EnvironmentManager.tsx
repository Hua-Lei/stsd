import { Fragment, useEffect, useState } from 'react'
import {
  Alert,
  App,
  Button,
  Checkbox,
  Form,
  Input,
  Modal,
  Popconfirm,
  Space,
  Spin,
  Tabs,
  Tag,
} from 'antd'
import {
  ArrowLeftOutlined,
  DeleteOutlined,
  EditOutlined,
  PlusOutlined,
  SaveOutlined,
  StarOutlined,
} from '@ant-design/icons'
import ProjectHooksFields from './ProjectHooksFields'
import AuthProfilesFields from './AuthProfilesFields'
import {
  authProfilesFormValues,
  buildAuthProfiles,
  type AuthProfileFormItem,
} from '../features/access/authProfiles'
import {
  addProjectEnvironment,
  listProjectEnvironments,
  removeProjectEnvironment,
  updateProjectEnvironment,
  type EnvironmentInput,
  type MaskedValue,
  type ProjectEnvironmentView,
  type ProjectEnvironmentsView,
} from '../features/access/api'
import {
  buildProjectHooks,
  projectHooksFormValues,
  type HookFormValues,
} from '../features/access/hooks'

function isMaskedValue(value: unknown): value is MaskedValue {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const record = value as Record<string, unknown>
  return record.value === null && ('is_set' in record || 'hint' in record)
}

function urlRule(value: unknown): Promise<void> {
  const text = typeof value === 'string' ? value.trim() : ''
  if (!text) return Promise.resolve()
  try {
    const url = new URL(text)
    if (url.protocol === 'http:' || url.protocol === 'https:')
      return Promise.resolve()
  } catch {
    // fallthrough
  }
  return Promise.reject(new Error('请输入完整的 http 或 https 地址'))
}

function configuredHooks(
  hooks: Record<string, unknown>,
): { label: string; method: string; url: string }[] {
  const entries: { label: string; method: string; url: string }[] = []
  for (const [name, label] of [
    ['before_run', 'before_run（执行前复位）'],
    ['after_run', 'after_run（执行后清理）'],
  ] as const) {
    const spec = hooks[name]
    if (!spec || typeof spec !== 'object' || Array.isArray(spec)) continue
    const record = spec as Record<string, unknown>
    entries.push({
      label,
      method:
        typeof record.method === 'string' && record.method.trim()
          ? record.method.trim().toUpperCase()
          : 'POST',
      url: typeof record.url === 'string' ? record.url : '',
    })
  }
  return entries
}

interface VariableRowValues {
  key?: string
  value?: string
  masked?: boolean
  hint?: string
}

interface EnvironmentFormValues {
  id?: string
  name: string
  target_version?: string
  base_url?: string
  allow_trial?: boolean
  is_default?: boolean
  variables?: VariableRowValues[]
  hooks?: { before?: HookFormValues; after?: HookFormValues }
  auth_profiles?: AuthProfileFormItem[]
}

/** 项目环境配置管理：增删改、设为默认；敏感值由后端脱敏返回。 */
type EnvEditorTab = 'basic' | 'variables' | 'hooks' | 'auth'

export default function EnvironmentManager({
  open,
  projectId,
  projectName,
  actorId,
  onClose,
  onChanged,
  embedded = false,
}: {
  open: boolean
  projectId: string
  projectName: string
  actorId: string
  onClose?: () => void
  onChanged: (view: ProjectEnvironmentsView) => void
  embedded?: boolean
}) {
  const { message } = App.useApp()
  const [form] = Form.useForm<EnvironmentFormValues>()
  const [load, setLoad] = useState<
    { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; data: ProjectEnvironmentsView }
  >({ status: 'loading' })
  const [reload, setReload] = useState(0)
  const [editing, setEditing] = useState<
    { mode: 'create' } | { mode: 'edit'; env: ProjectEnvironmentView } | null
  >(null)
  const [editorTab, setEditorTab] = useState<EnvEditorTab>('basic')
  const [saving, setSaving] = useState(false)
  const [deletingId, setDeletingId] = useState('')

  const watchedVariables = Form.useWatch('variables', form)
  const watchedHooks = Form.useWatch('hooks', form)
  const watchedAuth = Form.useWatch('auth_profiles', form)
  const variableCount = Array.isArray(watchedVariables) ? watchedVariables.length : 0
  const enabledHookCount =
    (watchedHooks?.before?.enabled ? 1 : 0) + (watchedHooks?.after?.enabled ? 1 : 0)
  const authRoleCount = Array.isArray(watchedAuth) ? watchedAuth.length : 0

  useEffect(() => {
    if (!open) return
    let cancelled = false
    // oxlint-disable-next-line react/set-state-in-effect
    setLoad({ status: 'loading' })
    void listProjectEnvironments(projectId)
      .then((data) => {
        if (!cancelled) setLoad({ status: 'ready', data })
      })
      .catch((error: unknown) => {
        if (!cancelled)
          setLoad({
            status: 'error',
            message: error instanceof Error ? error.message : '环境配置读取失败',
          })
      })
    return () => {
      cancelled = true
    }
  }, [open, projectId, reload])

  async function refresh(after?: ProjectEnvironmentsView) {
    const data = after ?? (await listProjectEnvironments(projectId))
    setLoad({ status: 'ready', data })
    onChanged(data)
  }

  function openCreate() {
    const current = load.status === 'ready' ? load.data : undefined
    form.resetFields()
    form.setFieldsValue({
      id: '',
      name: '',
      target_version: '',
      base_url: '',
      allow_trial: true,
      is_default: !current?.environments.length,
      variables: [],
      hooks: projectHooksFormValues(undefined),
      auth_profiles: [],
    })
    setEditorTab('basic')
    setEditing({ mode: 'create' })
  }

  function openEdit(env: ProjectEnvironmentView) {
    form.resetFields()
    form.setFieldsValue({
      id: env.id,
      name: env.name,
      target_version: env.target_version,
      base_url: env.base_url,
      allow_trial: env.allow_trial,
      is_default: false,
      variables: Object.entries(env.variables).map(([key, value]) =>
        isMaskedValue(value)
          ? { key, value: '', masked: true, hint: value.hint }
          : { key, value: typeof value === 'string' ? value : '', masked: false },
      ),
      hooks: projectHooksFormValues({ hooks: env.hooks }),
      auth_profiles: authProfilesFormValues(env.auth_profiles),
    })
    setEditorTab('basic')
    setEditing({ mode: 'edit', env })
  }

  function handleFinishFailed(errorInfo: { errorFields: { name: (string | number)[] }[] }) {
    const firstRoot = errorInfo.errorFields[0]?.name?.[0]
    if (firstRoot === 'variables') setEditorTab('variables')
    else if (firstRoot === 'hooks') setEditorTab('hooks')
    else if (firstRoot === 'auth_profiles') setEditorTab('auth')
    else setEditorTab('basic')
  }

  async function submit(values: EnvironmentFormValues) {
    setSaving(true)
    try {
      const variables: Record<string, string | null> = {}
      for (const row of values.variables ?? []) {
        const key = row.key?.trim()
        if (!key) continue
        const text = row.value ?? ''
        // 敏感值留空回传 null：服务端保留旧明文；删除该行即删除变量。
        variables[key] = row.masked && !text ? null : text
      }
      const hooks = (buildProjectHooks(values.hooks?.before, values.hooks?.after) ?? {}) as Record<
        string,
        unknown
      >
      const authProfiles = buildAuthProfiles(values.auth_profiles)
      const payload: EnvironmentInput = {
        name: values.name?.trim() ?? '',
        target_version: values.target_version?.trim() ?? '',
        base_url: values.base_url?.trim() ?? '',
        allow_trial: values.allow_trial !== false,
        variables,
        hooks,
        // 显式提交（含空对象），确保清空全部角色时后端也能删除原有鉴权配置。
        auth_profiles: authProfiles,
      }
      if (editing?.mode === 'edit') {
        await updateProjectEnvironment(
          projectId,
          editing.env.id,
          { ...payload, id: editing.env.id },
          actorId,
        )
      } else {
        const id = values.id?.trim()
        await addProjectEnvironment(
          projectId,
          {
            ...payload,
            ...(id ? { id } : {}),
            ...(values.is_default ? { is_default: true } : {}),
          },
          actorId,
        )
      }
      await refresh()
      setEditing(null)
      void message.success(editing?.mode === 'edit' ? '环境已更新' : '环境已新增')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '环境保存失败')
    } finally {
      setSaving(false)
    }
  }

  async function makeDefault(env: ProjectEnvironmentView) {
    try {
      await updateProjectEnvironment(projectId, env.id, { is_default: true }, actorId)
      await refresh()
      void message.success('已设为默认环境')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '设置默认环境失败')
    }
  }

  async function remove(envId: string) {
    setDeletingId(envId)
    try {
      const next = await removeProjectEnvironment(projectId, envId, actorId)
      await refresh(next)
      void message.success('环境已删除')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '环境删除失败')
    } finally {
      setDeletingId('')
    }
  }

  const content = editing ? (
    <div className="env-editor">
      <div className="env-editor-header">
        <Button
          size="small"
          icon={<ArrowLeftOutlined aria-hidden="true" />}
          disabled={saving}
          onClick={() => setEditing(null)}
        >
          返回列表
        </Button>
        <strong>
          {editing.mode === 'edit'
            ? `编辑环境 · ${editing.env.name || editing.env.id}`
            : '新增环境'}
        </strong>
      </div>
      <Form
        name="environment-form"
        form={form}
        layout="vertical"
        onFinish={(values) => void submit(values)}
        onFinishFailed={handleFinishFailed}
      >
        <Tabs
          className="env-editor-tabs"
          activeKey={editorTab}
          onChange={(key) => setEditorTab(key as EnvEditorTab)}
          items={[
            {
              key: 'basic',
              label: '基础信息',
              forceRender: true,
              children: (
                <div className="env-editor-pane">
                  <div className="env-editor-grid">
                    <Form.Item
                      name="name"
                      label="环境名称"
                      rules={[{ required: true, whitespace: true, message: '请输入环境名称' }]}
                    >
                      <Input maxLength={60} placeholder="例如 正确基线 / 变体1 / 本地调试" />
                    </Form.Item>
                    <Form.Item
                      name="target_version"
                      label="被测目标版本标签"
                      rules={[
                        { required: true, whitespace: true, message: '请输入被测目标版本标签' },
                      ]}
                    >
                      <Input maxLength={60} placeholder="例如 baseline-v1.0 / variant-1" />
                    </Form.Item>
                  </div>
                  <Form.Item
                    name="base_url"
                    label="环境地址 base_url"
                    rules={[{ validator: urlRule }]}
                  >
                    <Input placeholder="https://example.com" />
                  </Form.Item>
                  {editing.mode !== 'edit' && (
                    <Form.Item
                      name="id"
                      label="环境 ID（可选）"
                      extra="留空自动生成；只能包含字母、数字、下划线、点和连字符。"
                      rules={[
                        {
                          pattern: /^[A-Za-z0-9_.-]{1,64}$/,
                          message: '格式：字母、数字、下划线、点或连字符，1-64 位',
                        },
                      ]}
                    >
                      <Input placeholder="例如 baseline / variant-1" />
                    </Form.Item>
                  )}
                  <Space size="large" className="env-editor-checks">
                    <Form.Item name="allow_trial" valuePropName="checked" noStyle>
                      <Checkbox>允许草稿试跑</Checkbox>
                    </Form.Item>
                    {editing.mode !== 'edit' && (
                      <Form.Item name="is_default" valuePropName="checked" noStyle>
                        <Checkbox>设为默认环境</Checkbox>
                      </Form.Item>
                    )}
                  </Space>
                </div>
              ),
            },
            {
              key: 'variables',
              label: variableCount > 0 ? `身份变量 (${variableCount})` : '身份变量',
              forceRender: true,
              children: (
                <div className="env-editor-pane">
                  <p className="muted env-pane-hint">
                    变量会作为 STSD_* 环境变量注入执行；名称含 token、secret、password、key
                    等敏感词的变量，读出时只返回脱敏提示。留空保持原值，删除该行即删除变量。
                  </p>
                  <Form.List name="variables">
                    {(fields, { add, remove: removeField }) => (
                      <>
                        {fields.map((field) => (
                          <div key={field.key} className="env-var-row">
                            <Form.Item
                              name={[field.name, 'key']}
                              rules={[
                                { required: true, whitespace: true, message: '请输入变量名' },
                              ]}
                            >
                              <Input placeholder="变量名，例如 token / account" />
                            </Form.Item>
                            <Form.Item name={[field.name, 'value']}>
                              <Input placeholder="变量值（已保存的敏感值留空保持不变）" />
                            </Form.Item>
                            <Form.Item name={[field.name, 'masked']} hidden>
                              <Input />
                            </Form.Item>
                            <Button
                              aria-label="删除变量"
                              icon={<DeleteOutlined aria-hidden="true" />}
                              onClick={() => removeField(field.name)}
                            />
                          </div>
                        ))}
                        <Button
                          type="dashed"
                          block
                          icon={<PlusOutlined aria-hidden="true" />}
                          onClick={() => add({ key: '', value: '', masked: false })}
                        >
                          添加变量
                        </Button>
                      </>
                    )}
                  </Form.List>
                </div>
              ),
            },
            {
              key: 'hooks',
              label: enabledHookCount > 0 ? `执行钩子 (${enabledHookCount})` : '执行钩子',
              forceRender: true,
              children: (
                <div className="env-editor-pane">
                  <ProjectHooksFields form={form} />
                </div>
              ),
            },
            {
              key: 'auth',
              label: authRoleCount > 0 ? `多角色鉴权 (${authRoleCount})` : '多角色鉴权',
              forceRender: true,
              children: (
                <div className="env-editor-pane">
                  <AuthProfilesFields form={form} />
                </div>
              ),
            },
          ]}
        />
        <div className="env-editor-footer">
          <Button disabled={saving} onClick={() => setEditing(null)}>
            取消
          </Button>
          <Button
            type="primary"
            icon={<SaveOutlined aria-hidden="true" />}
            loading={saving}
            onClick={() => form.submit()}
          >
            保存环境
          </Button>
        </div>
      </Form>
    </div>
  ) : (
    <div className="env-manager">
      <div className="env-manager-toolbar">
        <p className="muted">
          每个环境独立保存地址、目标版本、身份变量、执行钩子与多角色鉴权；任务锁定时会固化所用环境的完整快照。
        </p>
        <Button
          type="primary"
          icon={<PlusOutlined aria-hidden="true" />}
          onClick={openCreate}
        >
          新增环境
        </Button>
      </div>
      {load.status === 'loading' && <Spin aria-label="正在读取环境配置" />}
      {load.status === 'error' && (
        <Alert
          type="error"
          showIcon
          title="环境配置读取失败"
          description={load.message}
          action={
            <Button size="small" onClick={() => setReload((value) => value + 1)}>
              重试
            </Button>
          }
        />
      )}
      {load.status === 'ready' && (
        <div className="env-manager-list">
          {load.data.environments.length === 0 && (
            <Alert type="info" showIcon title="当前项目还没有环境配置" />
          )}
          {load.data.environments.map((env) => {
            const isDefault = env.id === load.data.default_env_id
            const hooks = configuredHooks(env.hooks)
            const authRoles = Object.entries(env.auth_profiles ?? {})
            return (
              <Fragment key={env.id}>
                <div className={`env-manager-item ${isDefault ? 'is-default' : ''}`}>
                  <div className="env-manager-main">
                    <div className="env-manager-title-row">
                      <strong>{env.name || env.id}</strong>
                      <code className="env-manager-id">{env.id}</code>
                      {isDefault && <Tag color="blue">默认</Tag>}
                      {env.target_version && <Tag>{env.target_version}</Tag>}
                      {!env.allow_trial && <Tag color="orange">禁止试跑</Tag>}
                    </div>
                    <div className="env-manager-meta">
                      <span>地址：{env.base_url || '—'}</span>
                      <span className="env-manager-dot">·</span>
                      <span>变量 {Object.keys(env.variables).length} 个</span>
                    </div>
                    {hooks.length > 0 && (
                      <div className="env-manager-hooks">
                        <span className="env-manager-sub-label">钩子</span>
                        <div className="env-manager-hook-list">
                          {hooks.map((hook) => (
                            <div key={hook.label}>
                              <code>{hook.method}</code> {hook.label} · {hook.url || '—'}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                    {authRoles.length > 0 && (
                      <div className="env-manager-auth">
                        <span className="env-manager-sub-label">鉴权角色</span>
                        {authRoles.map(([role, profile]) => (
                          <Tag key={role} color="purple">
                            {role} ({profile.kind})
                          </Tag>
                        ))}
                      </div>
                    )}
                  </div>
                  <Space className="env-manager-actions" size={6} wrap>
                    <Button
                      size="small"
                      icon={<EditOutlined aria-hidden="true" />}
                      onClick={() => openEdit(env)}
                    >
                      编辑
                    </Button>
                    {!isDefault && (
                      <Button
                        size="small"
                        icon={<StarOutlined aria-hidden="true" />}
                        onClick={() => void makeDefault(env)}
                      >
                        设为默认
                      </Button>
                    )}
                    <Popconfirm
                      title={`删除环境「${env.name || env.id}」？`}
                      description="已锁定任务上的快照不受影响。"
                      okText="删除"
                      okButtonProps={{ danger: true }}
                      onConfirm={() => remove(env.id)}
                    >
                      <Button
                        size="small"
                        danger
                        loading={deletingId === env.id}
                        icon={<DeleteOutlined aria-hidden="true" />}
                      >
                        删除
                      </Button>
                    </Popconfirm>
                  </Space>
                </div>
              </Fragment>
            )
          })}
        </div>
      )}
    </div>
  )

  if (embedded) return content

  return (
    <Modal
      title={`环境配置 · ${projectName}`}
      open={open}
      width={820}
      footer={null}
      onCancel={onClose}
      destroyOnHidden
    >
      {content}
    </Modal>
  )
}
