import type { FormInstance } from 'antd'

export const HOOK_METHODS = ['POST', 'DELETE', 'PUT', 'GET'] as const
export type HookMethod = (typeof HOOK_METHODS)[number]

export const DEFAULT_HOOK_TIMEOUT = 15
export const MAX_HOOK_TIMEOUT = 120

export interface HookFormValues {
  enabled: boolean
  url: string
  method: HookMethod
  timeout: number
  headers: string
  auth_role: string
}

export interface HookConfig {
  url: string
  method: HookMethod
  headers?: Record<string, string>
  timeout: number
  auth_role?: string
}

export interface ProjectHooks {
  before_run?: HookConfig
  after_run?: HookConfig
}

export interface ProjectHooksFormValues {
  before: HookFormValues
  after: HookFormValues
}

function emptyHookForm(): HookFormValues {
  return {
    enabled: false,
    url: '',
    method: 'POST',
    timeout: DEFAULT_HOOK_TIMEOUT,
    headers: '',
    auth_role: '',
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function timeoutValue(value: unknown): number {
  const parsed = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(parsed) || parsed <= 0) return DEFAULT_HOOK_TIMEOUT
  return Math.min(parsed, MAX_HOOK_TIMEOUT)
}

function hookFormValues(raw: unknown): HookFormValues {
  if (!isRecord(raw)) return emptyHookForm()
  const method =
    typeof raw.method === 'string' && HOOK_METHODS.includes(raw.method.toUpperCase() as HookMethod)
      ? (raw.method.toUpperCase() as HookMethod)
      : 'POST'
  return {
    enabled: true,
    url: typeof raw.url === 'string' ? raw.url : '',
    method,
    timeout: timeoutValue(raw.timeout),
    headers: isRecord(raw.headers) ? JSON.stringify(raw.headers, null, 2) : '',
    auth_role: typeof raw.auth_role === 'string' ? raw.auth_role : '',
  }
}

function defaultEnvironmentHooks(
  webConfig: Record<string, unknown> | undefined,
): Record<string, unknown> {
  const environments = Array.isArray(webConfig?.environments)
    ? webConfig.environments.filter(isRecord)
    : []
  if (environments.length) {
    const defaultId = webConfig?.default_env_id
    const env =
      (typeof defaultId === 'string'
        ? environments.find((entry) => entry.id === defaultId)
        : undefined) ?? environments[0]
    return isRecord(env.hooks) ? env.hooks : {}
  }
  return {}
}

export function projectHooksFormValues(
  webConfig: Record<string, unknown> | undefined,
): ProjectHooksFormValues {
  const hooks = defaultEnvironmentHooks(webConfig)
  return {
    before: hookFormValues(hooks.before_run),
    after: hookFormValues(hooks.after_run),
  }
}

export function hookUrlError(value: unknown): string | null {
  const text = typeof value === 'string' ? value.trim() : ''
  if (!text) return '请填写钩子地址'
  if (/\s/.test(text)) return '钩子地址不能包含空白字符'
  if (text.startsWith('/')) return null
  try {
    const url = new URL(text)
    if (url.protocol !== 'http:' && url.protocol !== 'https:') {
      return '钩子地址必须以 http:// 或 https:// 开头'
    }
    return null
  } catch {
    return '请输入以 / 开头的相对路径或完整的 http(s) 地址'
  }
}

export function hookHeadersError(value: unknown): string | null {
  const text = typeof value === 'string' ? value.trim() : ''
  if (!text) return null
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    return '请求头必须是合法 JSON 对象'
  }
  if (!isRecord(parsed)) return '请求头必须是 JSON 对象'
  for (const [name, headerValue] of Object.entries(parsed)) {
    if (typeof headerValue === 'string') continue
    // 服务端对敏感请求头返回脱敏占位符；原样回传时服务端会保留旧明文。
    if (
      isRecord(headerValue) &&
      headerValue.value === null &&
      ('is_set' in headerValue || 'hint' in headerValue)
    ) {
      continue
    }
    return `请求头 ${name} 的值必须是字符串`
  }
  return null
}

function hookHeaders(value: string): Record<string, string> | undefined {
  const error = hookHeadersError(value)
  if (error) throw new Error(error)
  const text = value.trim()
  if (!text) return undefined
  return JSON.parse(text) as Record<string, string>
}

function buildHookConfig(values: HookFormValues | undefined): HookConfig | null {
  if (!values?.enabled) return null
  const url = values.url.trim()
  const urlError = hookUrlError(url)
  if (urlError) throw new Error(urlError)
  const config: HookConfig = {
    url,
    method: values.method,
    timeout: timeoutValue(values.timeout),
  }
  const headers = hookHeaders(values.headers)
  if (headers && Object.keys(headers).length) config.headers = headers
  const authRole = typeof values.auth_role === 'string' ? values.auth_role.trim() : ''
  if (authRole) config.auth_role = authRole
  return config
}

export function buildProjectHooks(
  before: HookFormValues | undefined,
  after: HookFormValues | undefined,
): ProjectHooks | null {
  const hooks: ProjectHooks = {}
  const beforeConfig = buildHookConfig(before)
  if (beforeConfig) hooks.before_run = beforeConfig
  const afterConfig = buildHookConfig(after)
  if (afterConfig) hooks.after_run = afterConfig
  return Object.keys(hooks).length ? hooks : null
}

export function enabledHookValidator(
  form: FormInstance,
  name: 'before' | 'after',
  validate: (value: unknown) => string | null,
) {
  return {
    validator: (_rule: unknown, value: unknown) => {
      if (!form.getFieldValue(['hooks', name, 'enabled'])) return Promise.resolve()
      const error = validate(value)
      return error ? Promise.reject(new Error(error)) : Promise.resolve()
    },
  }
}
