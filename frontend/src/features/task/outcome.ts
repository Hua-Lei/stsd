import type { HttpOutcome, HttpPhase, HttpTraceView, OutcomeKind } from './types'

export interface OutcomeMeta {
  label: string
  color: string
  description: string
}

export const outcomeKindMeta: Record<OutcomeKind, OutcomeMeta> = {
  business_success: {
    label: '业务成功',
    color: 'green',
    description: '目标接口返回 2xx/3xx 正常业务响应并通过断言',
  },
  business_rejected: {
    label: '业务拒绝',
    color: 'orange',
    description: '目标接口返回 4xx/5xx（或业务错误码）业务或权限拒绝响应',
  },
  timeout: {
    label: '请求超时',
    color: 'red',
    description: '请求或测试执行超出等待上限未返回（含 HTTP 504）',
  },
  connection_error: {
    label: '连接失败',
    color: 'magenta',
    description: '目标不可达、连接被拒、DNS/TLS 建连失败或网关 502/503',
  },
  assertion_failed: {
    label: '断言不符',
    color: 'gold',
    description: '收到响应但断言校验未通过（如字段或状态码与预期不一致）',
  },
  execution_error: {
    label: '执行出错',
    color: 'error',
    description: '用例脚本或运行环境自身异常，未正常完成请求判定',
  },
  not_run: {
    label: '未运行',
    color: 'default',
    description: '前置配置或沙箱未就绪，用例未实际启动',
  },
}

export const httpOutcomeMeta: Record<HttpOutcome, { label: string; color: string }> = {
  business_success: { label: '业务成功', color: 'green' },
  business_rejected: { label: '业务拒绝', color: 'orange' },
  timeout: { label: '请求超时', color: 'red' },
  connection_error: { label: '连接失败', color: 'magenta' },
  unknown: { label: '未知', color: 'default' },
}

export const httpPhaseLabels: Record<
  Exclude<HttpPhase, ''>,
  { label: string; color: string }
> = {
  setup: { label: '前置', color: 'default' },
  call: { label: '主调用', color: 'blue' },
  teardown: { label: '清理', color: 'default' },
}

const TIMEOUT_PATTERN =
  /\b(readtimeout|connecttimeout|writetimeout|pooltimeout|timeoutexception|timeouterror|timeoutexpired|timed\s+out|pytest\s+timed\s+out|request\s+timeout|gateway\s+timeout)\b/i

const CONNECTION_PATTERN =
  /\b(connecterror|connectionerror|connectionrefusederror|connectionreseterror|connectionabortederror|brokenpipeerror|newconnectionerror|nameresolutionerror|remoteprotocolerror|proxyerror|sslerror|networkerror|maxretryerror|gaierror|connection\s+refused|connection\s+reset|failed\s+to\s+establish|unreachable)\b/i

const SUCCESS_CODES = new Set(['0', '200', '201', '204', 'ok', 'success'])
const ERROR_KEYS = ['error_message', 'errmsg', 'err_msg', 'error', 'error_code', 'err_code']

function isJsonBusinessRejection(body: string): boolean {
  const trimmed = (body || '').trimStart()
  if (!trimmed.startsWith('{')) return false
  try {
    const parsed: unknown = JSON.parse(trimmed)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return false
    const record = parsed as Record<string, unknown>
    if (record.ok === false || record.success === false) return true
    const code = record.code
    if (
      code !== undefined &&
      code !== null &&
      typeof code !== 'boolean' &&
      !SUCCESS_CODES.has(String(code).trim().toLowerCase()) &&
      String(code).trim() !== ''
    ) {
      return ERROR_KEYS.some((key) => {
        const val = record[key]
        if (typeof val === 'string') return val.trim().length > 0
        return val !== undefined && val !== null && typeof val !== 'boolean'
      })
    }
    return false
  } catch {
    return false
  }
}

export function resolveHttpOutcome(trace: HttpTraceView): HttpOutcome {
  if (trace.outcome && trace.outcome in httpOutcomeMeta) {
    return trace.outcome
  }
  const err = (trace.error || '').trim()
  if (err) {
    if (TIMEOUT_PATTERN.test(err) || err.toLowerCase().includes('timeout')) return 'timeout'
    if (CONNECTION_PATTERN.test(err) || trace.status_code == null) return 'connection_error'
  }
  if (trace.status_code != null) {
    if (trace.status_code === 504) return 'timeout'
    if (trace.status_code === 502 || trace.status_code === 503) return 'connection_error'
    if (trace.status_code >= 400) return 'business_rejected'
    if (trace.status_code >= 200 && trace.status_code < 300) {
      return isJsonBusinessRejection(trace.response_body)
        ? 'business_rejected'
        : 'business_success'
    }
    if (trace.status_code >= 300 && trace.status_code < 400) return 'business_success'
  }
  return 'unknown'
}

export function resolveOutcomeKind(item: {
  status: string
  outcomeKind?: OutcomeKind
  output?: string
}): OutcomeKind {
  if (item.outcomeKind && item.outcomeKind in outcomeKindMeta) {
    return item.outcomeKind
  }
  if (item.status === 'not_run') return 'not_run'
  const output = item.output ?? ''
  if (item.status === 'failed' || item.status === 'error') {
    if (TIMEOUT_PATTERN.test(output)) return 'timeout'
    if (CONNECTION_PATTERN.test(output)) return 'connection_error'
    return item.status === 'failed' ? 'assertion_failed' : 'execution_error'
  }
  return 'business_success'
}
