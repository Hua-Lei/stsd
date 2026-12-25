import { Button, Form, Input, InputNumber, Select } from 'antd'
import type { FormInstance } from 'antd'
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import type {
  AuthExtractMode,
  AuthProfileKind,
  AuthProfileMethod,
  AuthRegisterMode,
} from '../features/access/api'
import {
  AUTH_EXTRACT_MODES,
  AUTH_PROFILE_METHODS,
  MAX_AUTH_TIMEOUT,
  authDefaultHeader,
  authLoginUrlError,
  authOptionalUrlError,
  authRoleError,
  emptyAuthProfileFormItem,
} from '../features/access/authProfiles'

const KIND_OPTIONS: { value: AuthProfileKind; label: string }[] = [
  { value: 'bearer', label: 'Bearer Token' },
  { value: 'api_key', label: 'API Key' },
  { value: 'http_login', label: 'HTTP 登录换取' },
]

const METHOD_OPTIONS: { value: AuthProfileMethod; label: string }[] = AUTH_PROFILE_METHODS.map(
  (method) => ({ value: method, label: method }),
)

const EXTRACT_OPTIONS: { value: AuthExtractMode; label: string }[] = AUTH_EXTRACT_MODES.map(
  (mode) => ({ value: mode, label: mode === 'json' ? 'JSON 字段' : 'Cookie' }),
)

const REGISTER_MODE_OPTIONS: { value: AuthRegisterMode; label: string }[] = [
  { value: 'on_missing', label: '登录失败时自动注册并重试' },
  { value: 'always', label: '登录前先尝试注册（容忍 409）' },
]

function fieldValidator(validate: (value: unknown) => string | null) {
  return {
    validator: (_rule: unknown, value: unknown) => {
      const error = validate(value)
      return error ? Promise.reject(new Error(error)) : Promise.resolve()
    },
  }
}

type AuthKeyValueField = 'headers' | 'body' | 'register_headers' | 'register_body'

function KeyValueRow({
  form,
  rootName,
  field,
  index,
  keyPlaceholder,
  valuePlaceholder,
  onRemove,
}: {
  form: FormInstance
  rootName: number
  field: AuthKeyValueField
  index: number
  keyPlaceholder: string
  valuePlaceholder: string
  onRemove: () => void
}) {
  const masked = Form.useWatch(['auth_profiles', rootName, field, index, 'masked'], form) === true
  const hintValue = Form.useWatch(['auth_profiles', rootName, field, index, 'hint'], form)
  const hint = typeof hintValue === 'string' ? hintValue : ''
  const placeholder = masked ? `已设置${hint ? `（${hint}）` : ''}，留空保留原值` : valuePlaceholder
  return (
    <div className="auth-kv-row">
      <Form.Item
        name={[index, 'key']}
        rules={[
          {
            validator: (_rule: unknown, value: unknown) => {
              if (form.getFieldValue(['auth_profiles', rootName, field, index, 'value'])) {
                if (typeof value !== 'string' || !value.trim()) {
                  return Promise.reject(new Error('请输入字段名'))
                }
              }
              return Promise.resolve()
            },
          },
        ]}
      >
        <Input placeholder={keyPlaceholder} />
      </Form.Item>
      <Form.Item name={[index, 'value']}>
        <Input placeholder={placeholder} autoComplete="off" />
      </Form.Item>
      <Form.Item name={[index, 'masked']} hidden>
        <Input />
      </Form.Item>
      <Form.Item name={[index, 'hint']} hidden>
        <Input />
      </Form.Item>
      <Form.Item name={[index, 'format']} hidden>
        <Input />
      </Form.Item>
      <Button
        aria-label="删除该字段"
        icon={<DeleteOutlined aria-hidden="true" />}
        onClick={onRemove}
      />
    </div>
  )
}

function KeyValueRowsEditor({
  form,
  rootName,
  field,
  keyPlaceholder,
  valuePlaceholder,
  addLabel,
}: {
  form: FormInstance
  rootName: number
  field: AuthKeyValueField
  keyPlaceholder: string
  valuePlaceholder: string
  addLabel: string
}) {
  return (
    <Form.List name={[rootName, field]}>
      {(fields, { add, remove }) => (
        <>
          {fields.map((fieldItem) => (
            <KeyValueRow
              key={fieldItem.key}
              form={form}
              rootName={rootName}
              field={field}
              index={fieldItem.name}
              keyPlaceholder={keyPlaceholder}
              valuePlaceholder={valuePlaceholder}
              onRemove={() => remove(fieldItem.name)}
            />
          ))}
          <Button
            type="dashed"
            block
            icon={<PlusOutlined aria-hidden="true" />}
            onClick={() => add({ key: '', value: '', masked: false, hint: '', format: 'string' })}
          >
            {addLabel}
          </Button>
        </>
      )}
    </Form.List>
  )
}

function AuthProfileCard({
  form,
  name,
  onRemove,
}: {
  form: FormInstance
  name: number
  onRemove: () => void
}) {
  const kindValue = Form.useWatch(['auth_profiles', name, 'kind'], form)
  const kind: AuthProfileKind =
    kindValue === 'api_key' || kindValue === 'http_login' ? kindValue : 'bearer'
  const extractValue = Form.useWatch(['auth_profiles', name, 'extract_mode'], form)
  const extractMode: AuthExtractMode = extractValue === 'cookie' ? 'cookie' : 'json'
  const tokenMasked = Form.useWatch(['auth_profiles', name, 'token_masked'], form) === true
  const tokenHintValue = Form.useWatch(['auth_profiles', name, 'token_hint'], form)
  const tokenHint = typeof tokenHintValue === 'string' ? tokenHintValue : ''
  const staticKind = kind === 'bearer' || kind === 'api_key'
  const headerPlaceholder = kind === 'api_key' ? 'X-API-Key' : 'Authorization'
  const prefixPlaceholder = kind === 'api_key' ? '默认留空' : 'Bearer '

  return (
    <div className="hook-block auth-profile-card">
      <div className="auth-profile-head">
        <strong>角色鉴权</strong>
        <Button
          danger
          type="text"
          size="small"
          icon={<DeleteOutlined aria-hidden="true" />}
          onClick={onRemove}
        >
          移除角色
        </Button>
      </div>
      <div className="hook-inline">
        <Form.Item
          name={[name, 'role']}
          label="角色名"
          extra="将注入 STSD_AUTH_<ROLE>_HEADERS / STSD_AUTH_<ROLE>_TOKEN"
          rules={[
            { required: true, whitespace: true, message: '请输入角色名' },
            fieldValidator(authRoleError),
          ]}
        >
          <Input placeholder="例如 admin / readonly" />
        </Form.Item>
        <Form.Item name={[name, 'kind']} label="鉴权类型">
          <Select
            options={KIND_OPTIONS}
            onChange={(value: AuthProfileKind) => {
              const currentExtract =
                form.getFieldValue(['auth_profiles', name, 'extract_mode']) === 'cookie'
                  ? 'cookie'
                  : 'json'
              const header = authDefaultHeader(value, currentExtract)
              form.setFieldValue(['auth_profiles', name, 'header_name'], header.header_name)
              form.setFieldValue(['auth_profiles', name, 'header_prefix'], header.header_prefix)
            }}
          />
        </Form.Item>
      </div>

      {staticKind && (
        <>
          <div className="hook-inline">
            <Form.Item name={[name, 'header_name']} label="请求头名称">
              <Input placeholder={headerPlaceholder} />
            </Form.Item>
            <Form.Item name={[name, 'header_prefix']} label="请求头前缀">
              <Input placeholder={prefixPlaceholder} />
            </Form.Item>
          </div>
          <Form.Item
            name={[name, 'token']}
            label="Token"
            rules={[
              {
                validator: (_rule: unknown, value: unknown) => {
                  if (tokenMasked) return Promise.resolve()
                  if (typeof value === 'string' && value.trim()) return Promise.resolve()
                  return Promise.reject(new Error('请输入 Token'))
                },
              },
            ]}
          >
            <Input.Password
              autoComplete="off"
              placeholder={
                tokenMasked
                  ? `已设置${tokenHint ? `（${tokenHint}）` : ''}，留空保留原值`
                  : '请输入 Token'
              }
            />
          </Form.Item>
        </>
      )}

      {!staticKind && (
        <>
          <div className="hook-inline hook-inline-three">
            <Form.Item name={[name, 'method']} label="登录方法">
              <Select options={METHOD_OPTIONS} />
            </Form.Item>
            <Form.Item name={[name, 'extract_mode']} label="凭据提取方式">
              <Select
                options={EXTRACT_OPTIONS}
                onChange={(value: AuthExtractMode) => {
                  const header = authDefaultHeader('http_login', value)
                  form.setFieldValue(['auth_profiles', name, 'header_name'], header.header_name)
                  form.setFieldValue(['auth_profiles', name, 'header_prefix'], header.header_prefix)
                }}
              />
            </Form.Item>
            <Form.Item
              name={[name, 'timeout_seconds']}
              label="超时（秒）"
              rules={[
                { required: true, message: '请输入超时时间' },
                {
                  type: 'number',
                  min: 1,
                  max: MAX_AUTH_TIMEOUT,
                  message: `超时时间需在 1 到 ${MAX_AUTH_TIMEOUT} 秒之间`,
                },
              ]}
            >
              <InputNumber min={1} max={MAX_AUTH_TIMEOUT} step={1} style={{ width: '100%' }} />
            </Form.Item>
          </div>
          <Form.Item
            name={[name, 'login_url']}
            label="登录地址"
            extra="支持以 / 开头的相对路径（基于环境 base_url）或完整 http(s) 地址。"
            rules={[fieldValidator(authLoginUrlError)]}
          >
            <Input placeholder="/api/auth/login 或 https://example.com/api/auth/login" />
          </Form.Item>
          {extractMode === 'json' ? (
            <>
              <Form.Item
                name={[name, 'token_path']}
                label="Token 提取路径"
                extra="JSON 响应中的点分路径，例如 data.access_token。"
                rules={[{ required: true, whitespace: true, message: '请输入 Token 提取路径' }]}
              >
                <Input placeholder="data.access_token" />
              </Form.Item>
              <div className="hook-inline">
                <Form.Item name={[name, 'header_name']} label="注入请求头名称">
                  <Input placeholder={headerPlaceholder} />
                </Form.Item>
                <Form.Item name={[name, 'header_prefix']} label="注入请求头前缀">
                  <Input placeholder={prefixPlaceholder} />
                </Form.Item>
              </div>
            </>
          ) : (
            <Form.Item
              name={[name, 'cookie_name']}
              label="Cookie 名称"
              extra="填写目标 Cookie 名称；填 * 时合并登录响应设置的全部 Cookie。"
              rules={[{ required: true, whitespace: true, message: '请输入 Cookie 名称或 *' }]}
            >
              <Input placeholder="session 或 *" />
            </Form.Item>
          )}

          <h5 className="auth-section-title">登录请求体</h5>
          <p className="muted">
            按 Key-Value 编辑请求体；password、token 等敏感字段已保存时留空即保留原值，嵌套对象以
            JSON 文本展示。
          </p>
          <KeyValueRowsEditor
            form={form}
            rootName={name}
            field="body"
            keyPlaceholder="字段名，例如 username / password"
            valuePlaceholder="字段值"
            addLabel="添加请求体字段"
          />

          <details className="auth-profile-extra">
            <summary>登录请求头（可选）</summary>
            <KeyValueRowsEditor
              form={form}
              rootName={name}
              field="headers"
              keyPlaceholder="请求头名，例如 X-Tenant"
              valuePlaceholder="请求头值"
              addLabel="添加登录请求头"
            />
          </details>

          <details className="auth-profile-extra">
            <summary>预置账号自动注册（可选）</summary>
            <div className="hook-inline">
              <Form.Item name={[name, 'register_method']} label="注册方法">
                <Select options={METHOD_OPTIONS} />
              </Form.Item>
              <Form.Item name={[name, 'register_mode']} label="触发策略">
                <Select options={REGISTER_MODE_OPTIONS} />
              </Form.Item>
            </div>
            <Form.Item
              name={[name, 'register_url']}
              label="注册地址"
              extra="留空时不自动注册；支持以 / 开头的相对路径或完整 http(s) 地址。"
              rules={[fieldValidator(authOptionalUrlError)]}
            >
              <Input placeholder="/api/auth/register" />
            </Form.Item>
            <h5 className="auth-section-title">注册请求体（留空时复用登录请求体）</h5>
            <KeyValueRowsEditor
              form={form}
              rootName={name}
              field="register_body"
              keyPlaceholder="字段名，例如 username / email / password"
              valuePlaceholder="字段值"
              addLabel="添加注册请求体字段"
            />
            <h5 className="auth-section-title">注册请求头（可选）</h5>
            <KeyValueRowsEditor
              form={form}
              rootName={name}
              field="register_headers"
              keyPlaceholder="请求头名，例如 X-Tenant"
              valuePlaceholder="请求头值"
              addLabel="添加注册请求头"
            />
          </details>
        </>
      )}

      <Form.Item name={[name, 'token_masked']} hidden>
        <Input />
      </Form.Item>
      <Form.Item name={[name, 'token_hint']} hidden>
        <Input />
      </Form.Item>
    </div>
  )
}

/** 环境多角色鉴权配置：按 kind 动态切换字段，脱敏值留空即保留旧密文。 */
export default function AuthProfilesFields({ form }: { form: FormInstance }) {
  return (
    <section className="project-hooks auth-profiles">
      <h4>多角色鉴权（可选）</h4>
      <p className="muted">
        为不同角色配置鉴权方式；执行前平台会按角色解析并注入 STSD_AUTH_&lt;ROLE&gt;_HEADERS 与
        STSD_AUTH_&lt;ROLE&gt;_TOKEN。已保存的
        Token、密码和敏感请求头留空即保留原值，删除角色或字段即删除配置。
      </p>
      <Form.List name="auth_profiles">
        {(fields, { add, remove }) => (
          <>
            {fields.map((field) => (
              <AuthProfileCard
                key={field.key}
                form={form}
                name={field.name}
                onRemove={() => remove(field.name)}
              />
            ))}
            <Button
              type="dashed"
              block
              icon={<PlusOutlined aria-hidden="true" />}
              onClick={() => add(emptyAuthProfileFormItem())}
            >
              添加鉴权角色
            </Button>
          </>
        )}
      </Form.List>
    </section>
  )
}
