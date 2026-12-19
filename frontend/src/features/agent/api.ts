import { ApiError, request } from '../../api/http'
import { getAccessToken, handleUnauthorized } from '../access/session'
import type { AgentEvent, ContextReference, SessionSummary, SessionView } from './types'

function requireActor(actorId: string) {
  if (!actorId.trim()) throw new ApiError('请先登录后使用 AI 会话。', { code: 'ACTOR_REQUIRED' })
  return actorId
}
function requireToken(actorId: string) {
  requireActor(actorId)
  const token = getAccessToken()
  if (!token) throw new ApiError('请先登录后使用 AI 会话。', { code: 'UNAUTHORIZED' })
  return token
}
export function listSessions(projectId: string, actorId: string, signal?: AbortSignal) {
  return request<SessionSummary[]>(`/projects/${encodeURIComponent(projectId)}/agent/sessions`, {
    actorId: requireActor(actorId),
    signal,
  })
}
export async function getSession(
  projectId: string,
  sessionId: string,
  actorId: string,
  signal?: AbortSignal,
) {
  const session = await request<SessionView>(`/agent/sessions/${encodeURIComponent(sessionId)}`, {
    actorId: requireActor(actorId),
    signal,
  })
  if (
    session.project_id !== projectId ||
    session.actor_id !== actorId ||
    session.session_id !== sessionId
  )
    throw new ApiError('返回的会话不属于当前项目或操作者。', { code: 'SESSION_MISMATCH' })
  return session
}

export async function cancelSession(
  projectId: string,
  sessionId: string,
  actorId: string,
) {
  const session = await request<SessionView>(
    `/agent/sessions/${encodeURIComponent(sessionId)}/cancel`,
    {
      method: 'POST',
      actorId: requireActor(actorId),
    },
  )
  if (
    session.project_id !== projectId ||
    session.actor_id !== actorId ||
    session.session_id !== sessionId
  )
    throw new ApiError('返回的会话不属于当前项目或操作者。', { code: 'SESSION_MISMATCH' })
  return session
}

const eventNames = new Set([
  'session_started',
  'thinking_delta',
  'message_delta',
  'tool_call',
  'operation_created',
  'done',
  'error',
])

interface StreamRequest {
  projectId: string
  sessionId?: string
  actorId: string
  signal: AbortSignal
  onEvent: (event: AgentEvent) => void
}
export function sendMessage(
  args: StreamRequest & { prompt: string; references?: ContextReference[] },
) {
  const path = args.sessionId
    ? `/agent/sessions/${encodeURIComponent(args.sessionId)}/chat`
    : `/projects/${encodeURIComponent(args.projectId)}/agent/sessions`
  return streamTurn(path, args, {
    prompt: args.prompt,
    references: args.references ?? [],
  })
}
export type OperationDecisionAction = 'approve' | 'discard'
export interface OperationDecisionItem {
  operation_id: string
  action: OperationDecisionAction
}
export function resolveOperations(
  args: StreamRequest & { sessionId: string; decisions: OperationDecisionItem[] },
) {
  return streamTurn(`/agent/sessions/${encodeURIComponent(args.sessionId)}/decisions`, args, {
    decisions: args.decisions,
  })
}

/** 对话及审批共用 SSE 协议；只有 done 才代表本轮流完整结束。 */
async function streamTurn(
  path: string,
  { projectId, sessionId, actorId, signal, onEvent }: StreamRequest,
  body?: unknown,
) {
  const token = requireToken(actorId)
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method: 'POST',
      signal,
      headers: {
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
        Accept: 'text/event-stream',
        Authorization: `Bearer ${token}`,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    if (signal.aborted) throw error
    throw new ApiError('无法连接后端服务，请检查服务是否启动。', {
      code: 'NETWORK_ERROR',
      cause: error,
    })
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    if (response.status === 401) handleUnauthorized()
    throw new ApiError(data?.error?.message || `请求失败（HTTP ${response.status}）`, {
      status: response.status,
      code: data?.error?.code || `HTTP_${response.status}`,
    })
  }
  if (!response.body || !response.headers.get('content-type')?.includes('text/event-stream'))
    throw new ApiError('生成接口未返回有效的事件流。', { code: 'INVALID_STREAM' })
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = '',
    terminal = false,
    startedId = ''
  function dispatch(frame: string) {
    let name = 'message'
    const data: string[] = []
    for (const raw of frame.split('\n')) {
      const line = raw.replace(/\r$/, '')
      if (line.startsWith('event:')) name = line.slice(6).trim()
      else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
    }
    if (!data.length || !eventNames.has(name)) return
    let event: AgentEvent
    try {
      event = { event: name, data: JSON.parse(data.join('\n')) } as AgentEvent
    } catch {
      throw new ApiError('事件流数据格式不正确。', { code: 'INVALID_STREAM' })
    }
    if (event.event === 'session_started') {
      if (
        event.data.project_id !== projectId ||
        !event.data.session_id ||
        (sessionId && event.data.session_id !== sessionId)
      )
        throw new ApiError('事件流关联的会话与当前请求不一致。', { code: 'SESSION_MISMATCH' })
      startedId = event.data.session_id
    }
    if (event.event === 'error') {
      terminal = true
      throw new ApiError(event.data.error.message, { code: event.data.error.code })
    }
    if (event.event === 'done') {
      if (!startedId || event.data.session_id !== startedId)
        throw new ApiError('事件流缺少有效的会话确认。', { code: 'INVALID_STREAM' })
      terminal = true
    }
    onEvent(event)
  }
  function drain() {
    let match: RegExpExecArray | null
    while (!terminal && (match = /\r?\n\r?\n/.exec(buffer))) {
      const frame = buffer.slice(0, match.index)
      buffer = buffer.slice(match.index + match[0].length)
      dispatch(frame)
    }
  }
  try {
    while (!terminal) {
      const { done, value } = await reader.read()
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })
      drain()
      if (done) {
        if (!terminal && buffer.trim()) dispatch(buffer)
        break
      }
    }
    if (!terminal)
      throw new ApiError('回复连接已中断，未收到完成确认，请刷新会话核对。', {
        code: 'STREAM_INTERRUPTED',
      })
  } catch (error) {
    if (signal.aborted || error instanceof ApiError) throw error
    throw new ApiError('读取回复失败，请刷新会话核对。', { code: 'NETWORK_ERROR', cause: error })
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}
