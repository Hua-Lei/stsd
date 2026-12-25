import type {
  AuthExtractMode,
  AuthProfileInput,
  AuthProfileKind,
  AuthProfileMethod,
  AuthProfileView,
  AuthRegisterMode,
  MaskedValue,
} from './api'

export const AUTH_PROFILE_KINDS: readonly AuthProfileKind[] = ['bearer', 'api_key', 'http_login']
export const AUTH_PROFILE_METHODS: readonly AuthProfileMethod[] = ['POST', 'PUT', 'GET']
export const AUTH_EXTRACT_MODES: readonly AuthExtractMode[] = ['json', 'cookie']
export const AUTH_REGISTER_MODES: readonly AuthRegisterMode[] = ['on_missing', 'always']
export const AUTH_ROLE_PATTERN = /^[a-z][a-z0-9_]{0,31}$/
export const DEFAULT_AUTH_TIMEOUT = 15
export const MAX_AUTH_TIMEOUT = 60

export type AuthValueFormat = 'string' | 'json'

/** Key-Value 行；masked 行留空表示保留旧密文。 */
export interface AuthKeyValueRow {
  key: string
  value: string
  masked?: boolean
  hint?: string
  format?: AuthValueFormat
}

export interface AuthProfileFormItem {
  role: string
  kind: AuthProfileKind
  header_name: string
  header_prefix: string
  token: string
  token_masked: boolean
  token_hint: string
  login_url: string
  method: AuthProfileMethod
  headers: AuthKeyValueRow[]
  body: AuthKeyValueRow[]
  extract_mode: AuthExtractMode
  token_path: string
  cookie_name: string
  timeout_seconds: number
  register_url: string
  register_method: AuthProfileMethod
  register_headers: AuthKeyValueRow[]
  register_body: AuthKeyValueRow[]
  register_mode: AuthRegisterMode
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function isMaskedValue(value: unknown): value is MaskedValue {
  if (!isRecord(value)) return false
  return value.value === null && ('is_set' in value || 'hint' in value)
}

export function authTimeoutValue(value: unknown): number {
  const parsed = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(parsed) || parsed <= 0) return DEFAULT_AUTH_TIMEOUT
  return Math.min(parsed, MAX_AUTH_TIMEOUT)
}

export function authRoleError(value: unknown): string | null {
  const role = typeof value === 'string' ? value.trim() : ''
  if (!role) return '请输入角色名'
  if (!AUTH_ROLE_PATTERN.test(role)) {
    return '角色名需以小写字母开头，仅含小写字母、数字、下划线，最长 32 位'
  }
  return null
}

export function authLoginUrlError(value: unknown): string | null {
  const text = typeof value === 'string' ? value.trim() : ''
  if (!text) return '请输入登录地址'
  return authOptionalUrlError(text)
}

export function authOptionalUrlError(value: unknown): string | null {
  const text = typeof value === 'string' ? value.trim() : ''
  if (!text) return null
  if (/\s/.test(text)) return '地址不能包含空白字符'
  if (text.startsWith('/')) return null
  try {
    const url = new URL(text)
    if (url.protocol === 'http:' || url.protocol === 'https:') return null
  } catch {
    // fallthrough
  }
  return '请输入以 / 开头的相对路径或完整 http(s) 地址'
}

function normalizeKind(value: unknown): AuthProfileKind {
  return typeof value === 'string' && (AUTH_PROFILE_KINDS as readonly string[]).includes(value)
    ? (value as AuthProfileKind)
    : 'bearer'
}

function normalizeMethod(value: unknown): AuthProfileMethod {
  const text = typeof value === 'string' ? value.trim().toUpperCase() : ''
  return (AUTH_PROFILE_METHODS as readonly string[]).includes(text)
    ? (text as AuthProfileMethod)
    : 'POST'
}

function normalizeExtractMode(value: unknown): AuthExtractMode {
  return value === 'cookie' ? 'cookie' : 'json'
}

function normalizeRegisterMode(value: unknown): AuthRegisterMode {
  return value === 'always' ? 'always' : 'on_missing'
}

export function authDefaultHeader(
  kind: AuthProfileKind,
  extractMode: AuthExtractMode = 'json',
): { header_name: string; header_prefix: string } {
  if (kind === 'api_key') return { header_name: 'X-API-Key', header_prefix: '' }
  if (kind === 'http_login' && extractMode === 'cookie') {
    return { header_name: 'Cookie', header_prefix: '' }
  }
  return { header_name: 'Authorization', header_prefix: 'Bearer ' }
}

function keyValueRow(key: string, value: unknown): AuthKeyValueRow {
  if (isMaskedValue(value)) {
    return { key, value: '', masked: true, hint: value.hint }
  }
  if (typeof value === 'string') {
    return { key, value, masked: false, format: 'string' }
  }
  if (value === undefined) {
    return { key, value: '', masked: false, format: 'string' }
  }
  return { key, value: JSON.stringify(value), masked: false, format: 'json' }
}

function keyValueRows(raw: unknown): AuthKeyValueRow[] {
  if (!isRecord(raw)) return []
  return Object.entries(raw).map(([key, value]) => keyValueRow(key, value))
}

function profileFormItem(role: string, raw: Record<string, unknown>): AuthProfileFormItem {
  const kind = normalizeKind(raw.kind)
  const extractMode = normalizeExtractMode(raw.extract_mode)
  const header = authDefaultHeader(kind, extractMode)
  const rawToken = isMaskedValue(raw.token) ? raw.token : null
  const tokenMasked = rawToken !== null && rawToken.is_set !== false
  const token =
    tokenMasked && rawToken
      ? { value: '', masked: true, hint: rawToken.hint }
      : {
          value: typeof raw.token === 'string' ? raw.token : '',
          masked: false,
          hint: '',
        }
  return {
    role,
    kind,
    header_name: typeof raw.header_name === 'string' ? raw.header_name : header.header_name,
    header_prefix: typeof raw.header_prefix === 'string' ? raw.header_prefix : header.header_prefix,
    token: token.value,
    token_masked: token.masked,
    token_hint: token.hint,
    login_url: typeof raw.login_url === 'string' ? raw.login_url : '',
    method: normalizeMethod(raw.method),
    headers: keyValueRows(raw.headers),
    body: keyValueRows(raw.body),
    extract_mode: extractMode,
    token_path: typeof raw.token_path === 'string' ? raw.token_path : '',
    cookie_name: typeof raw.cookie_name === 'string' ? raw.cookie_name : '',
    timeout_seconds: authTimeoutValue(raw.timeout_seconds),
    register_url: typeof raw.register_url === 'string' ? raw.register_url : '',
    register_method: normalizeMethod(raw.register_method),
    register_headers: keyValueRows(raw.register_headers),
    register_body: keyValueRows(raw.register_body),
    register_mode: normalizeRegisterMode(raw.register_mode),
  }
}

export function authProfilesFormValues(
  raw?: Record<string, AuthProfileView>,
): AuthProfileFormItem[] {
  if (!isRecord(raw)) return []
  return Object.entries(raw).flatMap(([role, profile]) =>
    isRecord(profile) ? [profileFormItem(role, profile)] : [],
  )
}

export function emptyAuthProfileFormItem(): AuthProfileFormItem {
  const header = authDefaultHeader('bearer')
  return {
    role: '',
    kind: 'bearer',
    header_name: header.header_name,
    header_prefix: header.header_prefix,
    token: '',
    token_masked: false,
    token_hint: '',
    login_url: '',
    method: 'POST',
    headers: [],
    body: [],
    extract_mode: 'json',
    token_path: '',
    cookie_name: '',
    timeout_seconds: DEFAULT_AUTH_TIMEOUT,
    register_url: '',
    register_method: 'POST',
    register_headers: [],
    register_body: [],
    register_mode: 'on_missing',
  }
}

function tokenInput(item: AuthProfileFormItem): string | null {
  const token = item.token ?? ''
  if (item.token_masked && !token) return null
  return token
}

function headerInputs(rows?: AuthKeyValueRow[]): Record<string, string | null> {
  const headers: Record<string, string | null> = {}
  for (const row of rows ?? []) {
    const key = row.key?.trim()
    if (!key) continue
    const value = row.value ?? ''
    headers[key] = row.masked && !value ? null : value
  }
  return headers
}

function bodyInputs(rows?: AuthKeyValueRow[]): Record<string, unknown> {
  const body: Record<string, unknown> = {}
  for (const row of rows ?? []) {
    const key = row.key?.trim()
    if (!key) continue
    const value = row.value ?? ''
    if (row.masked && !value) {
      body[key] = null
      continue
    }
    if (row.format === 'json') {
      try {
        body[key] = JSON.parse(value) as unknown
      } catch {
        throw new Error(`请求体字段 ${key} 不是合法 JSON`)
      }
      continue
    }
    body[key] = value
  }
  return body
}

function buildStaticProfile(
  kind: 'bearer' | 'api_key',
  item: AuthProfileFormItem,
): AuthProfileInput {
  const header = authDefaultHeader(kind)
  return {
    kind,
    header_name: item.header_name?.trim() || header.header_name,
    header_prefix:
      typeof item.header_prefix === 'string' ? item.header_prefix : header.header_prefix,
    token: tokenInput(item),
  }
}

function buildLoginProfile(
  item: AuthProfileFormItem,
  extractMode: AuthExtractMode,
): AuthProfileInput {
  const header = authDefaultHeader('http_login', extractMode)
  const profile: AuthProfileInput = {
    kind: 'http_login',
    login_url: item.login_url?.trim() ?? '',
    method: normalizeMethod(item.method),
    extract_mode: extractMode,
    timeout_seconds: authTimeoutValue(item.timeout_seconds),
    headers: headerInputs(item.headers),
    body: bodyInputs(item.body),
  }
  const registerUrl = item.register_url?.trim() ?? ''
  const registerHeaders = headerInputs(item.register_headers)
  const registerBody = bodyInputs(item.register_body)
  if (
    registerUrl ||
    Object.keys(registerHeaders).length > 0 ||
    Object.keys(registerBody).length > 0
  ) {
    profile.register_url = registerUrl
    profile.register_method = normalizeMethod(item.register_method)
    profile.register_mode = normalizeRegisterMode(item.register_mode)
    profile.register_headers = registerHeaders
    profile.register_body = registerBody
  }
  if (extractMode === 'cookie') {
    profile.cookie_name = item.cookie_name?.trim() ?? ''
  } else {
    profile.token_path = item.token_path?.trim() ?? ''
    profile.header_name = item.header_name?.trim() || header.header_name
    profile.header_prefix =
      typeof item.header_prefix === 'string' ? item.header_prefix : header.header_prefix
  }
  return profile
}

export function buildAuthProfiles(items?: AuthProfileFormItem[]): Record<string, AuthProfileInput> {
  const profiles: Record<string, AuthProfileInput> = {}
  for (const item of items ?? []) {
    const role = item.role?.trim() ?? ''
    const roleError = authRoleError(role)
    if (roleError) throw new Error(roleError)
    if (role in profiles) throw new Error(`角色名 ${role} 重复`)
    const kind = normalizeKind(item.kind)
    profiles[role] =
      kind === 'http_login'
        ? buildLoginProfile(item, normalizeExtractMode(item.extract_mode))
        : buildStaticProfile(kind, item)
  }
  return profiles
}
