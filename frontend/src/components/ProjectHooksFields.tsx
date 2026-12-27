import { Checkbox, Form, Input, InputNumber, Select } from 'antd'
import type { FormInstance } from 'antd'
import {
  HOOK_METHODS,
  MAX_HOOK_TIMEOUT,
  enabledHookValidator,
  hookHeadersError,
  hookUrlError,
} from '../features/access/hooks'

type HookName = 'before' | 'after'

const HOOK_BLOCKS: {
  name: HookName
  title: string
  placeholder: string
}[] = [
  {
    name: 'before',
    title: 'before_run（执行前复位）',
    placeholder: 'http://sut:8080/_test/reset',
  },
  {
    name: 'after',
    title: 'after_run（执行后清理）',
    placeholder: 'http://sut:8080/_test/cleanup',
  },
]

const METHOD_OPTIONS = HOOK_METHODS.map((method) => ({
  value: method,
  label: method,
}))

function timeoutError(value: unknown): string | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return '请填写超时秒数'
  }
  if (value <= 0 || value > MAX_HOOK_TIMEOUT) {
    return `超时需在 1 到 ${MAX_HOOK_TIMEOUT} 秒之间`
  }
  return null
}

function HookBlock({
  form,
  name,
  title,
  placeholder,
}: {
  form: FormInstance
  name: HookName
  title: string
  placeholder: string
}) {
  const enabled = Form.useWatch(['hooks', name, 'enabled'], form) === true
  const rawProfiles = Form.useWatch('auth_profiles', form)
  const roles = Array.isArray(rawProfiles)
    ? Array.from(
        new Set(
          rawProfiles
            .map((entry) =>
              entry && typeof entry === 'object' && typeof entry.role === 'string'
                ? entry.role.trim()
                : '',
            )
            .filter(Boolean),
        ),
      )
    : []
  const roleOptions = [
    { value: '', label: '不附加角色鉴权（仅静态请求头）' },
    { value: '*', label: '全部已配置角色（逐角色调用清理）' },
    ...roles.map((role) => ({ value: role, label: `使用角色 ${role} 鉴权` })),
  ]
  const dependency = [['hooks', name, 'enabled']]
  return (
    <div className={`hook-block ${enabled ? 'is-enabled' : 'is-disabled'}`}>
      <div className="hook-block-head">
        <Form.Item name={['hooks', name, 'enabled']} valuePropName="checked" noStyle>
          <Checkbox>{title}</Checkbox>
        </Form.Item>
        {!enabled && <span className="muted hook-disabled-hint">未启用</span>}
      </div>
      <div className="hook-fields" hidden={!enabled}>
        <Form.Item
          name={['hooks', name, 'url']}
          label="地址"
          dependencies={dependency}
          rules={[enabledHookValidator(form, name, hookUrlError)]}
        >
          <Input placeholder={placeholder} allowClear disabled={!enabled} />
        </Form.Item>
        <div className="hook-inline">
          <Form.Item name={['hooks', name, 'method']} label="方法">
            <Select options={METHOD_OPTIONS} disabled={!enabled} />
          </Form.Item>
          <Form.Item
            name={['hooks', name, 'timeout']}
            label="超时（秒）"
            dependencies={dependency}
            rules={[enabledHookValidator(form, name, timeoutError)]}
          >
            <InputNumber
              min={1}
              max={MAX_HOOK_TIMEOUT}
              step={1}
              disabled={!enabled}
              style={{ width: '100%' }}
            />
          </Form.Item>
        </div>
        {name === 'after' && (
          <Form.Item
            name={['hooks', name, 'auth_role']}
            label="鉴权角色（可选）"
            extra="多账号场景下可指定用某个角色调用清理接口，或选择逐角色分别清理。"
          >
            <Select options={roleOptions} disabled={!enabled} />
          </Form.Item>
        )}
        <Form.Item
          name={['hooks', name, 'headers']}
          label="请求头（JSON 对象，可选）"
          dependencies={dependency}
          rules={[enabledHookValidator(form, name, hookHeadersError)]}
        >
          <Input.TextArea rows={2} placeholder='{"X-Test-Secret": "..."}' disabled={!enabled} />
        </Form.Item>
      </div>
    </div>
  )
}

export default function ProjectHooksFields({ form }: { form: FormInstance }) {
  return (
    <section className="project-hooks">
      <h4>执行钩子（可选）</h4>
      <p className="muted">
        任务执行前后调用测试环境的复位/清理接口；单条试跑不会触发。平台会自动附加 X-STSD-*
        请求头并发送运行上下文 JSON，未启用的钩子会在保存时移除。
      </p>
      {HOOK_BLOCKS.map((block) => (
        <HookBlock key={block.name} form={form} {...block} />
      ))}
    </section>
  )
}
