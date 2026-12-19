import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { ApiError } from '../../api/http'
import {
  cancelSession,
  getSession,
  resolveOperations,
  sendMessage,
  type OperationDecisionItem,
} from './api'
import { publishAgentUpdate, useAgentUpdates } from './updates'
import { markAgentRead, noteAgentReply } from './unread'
import type { AgentEvent, AgentOperation, ContextReference, SessionView } from './types'

export type Load<T> =
  { status: 'loading' } | { status: 'ready'; value: T } | { status: 'error'; message: string }
export const errorText = (error: unknown) =>
  error instanceof ApiError
    ? `${error.message}（${error.code}）`
    : error instanceof Error
      ? error.message
      : '请求失败，请重试。'
export interface PendingTurn {
  prompt?: string
  references: ContextReference[]
  answer: string
  thinking: string
  tools: { tool_call_id: string; name: string; arguments: Record<string, unknown> }[]
  operations: AgentOperation[]
}
interface Outcome {
  accepted: boolean
  completed: boolean
  session?: SessionView
}
type Action =
  | { prompt: string; references: ContextReference[] }
  | { decisions: OperationDecisionItem[] }

/** 单次会话及审批。浮窗使用此 hook，不查询会话列表，也不恢复历史会话。 */
export function useAgentConversation(
  projectId: string,
  actorId: string,
  onComplete?: (session: SessionView) => void,
) {
  const [detail, setDetail] = useState<Load<SessionView> | null>(null)
  const [activeId, setActiveId] = useState('')
  const [pending, setPending] = useState<PendingTurn | null>(null)
  const [busy, setBusy] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [runningSessionId, setRunningSessionId] = useState('')
  const [error, setError] = useState('')
  const source = useId(),
    update = useAgentUpdates(projectId, actorId)
  const active = useRef(''),
    confirmed = useRef<SessionView | undefined>(undefined)
  const lock = useRef(false),
    mounted = useRef(true),
    readSequence = useRef(0),
    appliedRevision = useRef(0)
  const generation = useRef<AbortController | null>(null),
    reading = useRef<AbortController | null>(null)
  const streamQueue = useRef({ answer: '', thinking: '' })
  const streamTimer = useRef<number | null>(null)
  const streamWaiters = useRef<(() => void)[]>([])
  const completion = useRef(onComplete)
  useEffect(() => {
    completion.current = onComplete
  }, [onComplete])
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      generation.current?.abort()
      reading.current?.abort()
      clearStreamBuffer()
    }
  }, [])
  function settleStreamDrain() {
    if (streamQueue.current.answer || streamQueue.current.thinking) return
    streamWaiters.current.splice(0).forEach((resolve) => resolve())
  }
  function scheduleStreamFlush() {
    if (streamTimer.current !== null) return
    streamTimer.current = window.setTimeout(flushStreamBuffer, 40)
  }
  function flushStreamBuffer() {
    streamTimer.current = null
    if (!mounted.current) {
      streamQueue.current = { answer: '', thinking: '' }
      settleStreamDrain()
      return
    }
    const queue = streamQueue.current
    const next = { answer: '', thinking: '' }
    for (const field of ['answer', 'thinking'] as const) {
      if (!queue[field]) continue
      const take = Math.max(1, Math.ceil(queue[field].length / 30))
      next[field] = queue[field].slice(0, take)
      queue[field] = queue[field].slice(take)
    }
    if (next.answer || next.thinking)
      setPending((p) =>
        p ? { ...p, answer: p.answer + next.answer, thinking: p.thinking + next.thinking } : p,
      )
    if (queue.answer || queue.thinking) scheduleStreamFlush()
    else settleStreamDrain()
  }
  function queueStreamDelta(field: 'answer' | 'thinking', delta: string) {
    streamQueue.current[field] += delta
    scheduleStreamFlush()
  }
  function waitForStreamDrain() {
    if (!streamQueue.current.answer && !streamQueue.current.thinking) return Promise.resolve()
    return new Promise<void>((resolve) => {
      streamWaiters.current.push(resolve)
      scheduleStreamFlush()
    })
  }
  function clearStreamBuffer() {
    if (streamTimer.current !== null) {
      window.clearTimeout(streamTimer.current)
      streamTimer.current = null
    }
    streamQueue.current = { answer: '', thinking: '' }
    settleStreamDrain()
  }
  const refreshDetail = useCallback(
    (force = false) => {
      if (!active.current || (lock.current && !force)) return
      const id = active.current,
        sequence = ++readSequence.current
      reading.current?.abort()
      const controller = new AbortController()
      reading.current = controller
      confirmed.current = undefined
      setDetail({ status: 'loading' })
      void getSession(projectId, id, actorId, controller.signal)
        .then((session) => {
          if (!mounted.current || controller.signal.aborted || readSequence.current !== sequence)
            return
          confirmed.current = session
          setDetail({ status: 'ready', value: session })
          setPending(null)
        })
        .catch((error: unknown) => {
          if (mounted.current && !controller.signal.aborted && readSequence.current === sequence)
            setDetail({ status: 'error', message: errorText(error) })
        })
    },
    [projectId, actorId],
  )
  const select = useCallback(
    (id: string) => {
      // 运行中允许查看其它会话；重新点当前会话不打断当前流。
      if (lock.current && id === active.current) return
      readSequence.current++
      reading.current?.abort()
      clearStreamBuffer()
      active.current = id
      confirmed.current = undefined
      setActiveId(id)
      setDetail(null)
      setPending(null)
      setError('')
      if (id) refreshDetail(true)
    },
    [refreshDetail],
  )
  const remoteRunning = !busy && detail?.status === 'ready' && detail.value.status === 'running'
  useEffect(() => {
    if (!remoteRunning || !activeId || !projectId || !actorId) return
    const id = activeId
    const controller = new AbortController()
    const timer = window.setInterval(() => {
      if (lock.current || active.current !== id) return
      void getSession(projectId, id, actorId, controller.signal)
        .then((session) => {
          if (!mounted.current || controller.signal.aborted || active.current !== id) return
          confirmed.current = session
          setDetail({ status: 'ready', value: session })
          if (session.status !== 'running')
            publishAgentUpdate(projectId, actorId, session.session_id, source)
        })
        .catch(() => {})
    }, 3000)
    return () => {
      window.clearInterval(timer)
      controller.abort()
    }
  }, [remoteRunning, activeId, projectId, actorId, source])
  const cancel = useCallback(async () => {
    const targetId = runningSessionId || active.current
    generation.current?.abort()
    generation.current = null
    clearStreamBuffer()
    lock.current = false
    setBusy(false)
    setRunningSessionId('')
    setPending(null)
    if (!targetId || !projectId || !actorId) return
    setCancelling(true)
    try {
      const session = await cancelSession(projectId, targetId, actorId)
      if (!mounted.current) return
      if (active.current === targetId) {
        confirmed.current = session
        setDetail({ status: 'ready', value: session })
        setError('')
      }
      publishAgentUpdate(projectId, actorId, session.session_id, source)
    } catch (err: unknown) {
      if (mounted.current && active.current === targetId) setError(errorText(err))
    } finally {
      if (mounted.current) setCancelling(false)
    }
  }, [runningSessionId, projectId, actorId, source])
  useEffect(() => {
    if (busy || appliedRevision.current === update.revision) return
    appliedRevision.current = update.revision
    if (update.source !== source && update.sessionId === active.current) refreshDetail()
  }, [busy, update, source, refreshDetail])
  async function run(action: Action): Promise<Outcome> {
    const isMessage = 'prompt' in action
    const current = confirmed.current
    if (lock.current || !projectId || !actorId || (isMessage && !action.prompt.trim()))
      return { accepted: false, completed: false }
    if (
      active.current &&
      (!current || current.session_id !== active.current || current.status === 'running')
    )
      return { accepted: false, completed: false }
    if (
      !isMessage &&
      (action.decisions.length === 0 ||
        action.decisions.some(
          (decision) =>
            !current?.operations.some(
              (op) =>
                op.operation_id === decision.operation_id &&
                op.session_id === current.session_id &&
                op.status === 'pending',
            ),
        ))
    )
      return { accepted: false, completed: false }
    lock.current = true
    readSequence.current++
    reading.current?.abort()
    const controller = new AbortController()
    generation.current = controller
    const previousActive = active.current
    let sessionId = active.current,
      accepted = false,
      completed = false,
      session: SessionView | undefined
    const viewingTurn = () =>
      active.current === previousActive || (!!sessionId && active.current === sessionId)
    setBusy(true)
    setRunningSessionId(sessionId)
    setError('')
    clearStreamBuffer()
    setPending({
      prompt: isMessage ? action.prompt : undefined,
      references: isMessage ? action.references : [],
      answer: '',
      thinking: '',
      tools: [],
      operations: [],
    })
    function receive(event: AgentEvent) {
      if (!mounted.current || controller.signal.aborted) return
      if (event.event === 'session_started') {
        accepted = true
        sessionId = event.data.session_id
        setRunningSessionId(sessionId)
        markAgentRead(projectId, actorId, sessionId)
      } else if (event.event === 'message_delta' || event.event === 'thinking_delta') {
        const field = event.event === 'message_delta' ? 'answer' : 'thinking'
        queueStreamDelta(field, event.data.delta)
      } else if (event.event === 'tool_call')
        setPending((p) => p && { ...p, tools: [...p.tools, event.data] })
      else if (event.event === 'operation_created')
        setPending((p) => p && { ...p, operations: [...p.operations, event.data] })
    }
    try {
      const options = {
        projectId,
        sessionId: sessionId || undefined,
        actorId,
        signal: controller.signal,
        onEvent: receive,
      }
      if (isMessage)
        await sendMessage({
          ...options,
          prompt: action.prompt,
          references: action.references,
        })
      else
        await resolveOperations({
          ...options,
          sessionId,
          decisions: action.decisions,
        })
      completed = true
    } catch (error: unknown) {
      if (mounted.current && !controller.signal.aborted && viewingTurn()) setError(errorText(error))
    }
    // 审批可能已写库而后续模型失败；包括 HTTP 错误在内都回读原会话核对真实结果。
    // 用户已切到其它会话时只回读用于计算结果，不覆盖当前正在看的会话。
    if (sessionId && mounted.current && !controller.signal.aborted) {
      if (viewingTurn()) {
        active.current = sessionId
        setActiveId(sessionId)
      }
      try {
        session = await getSession(projectId, sessionId, actorId, controller.signal)
        // 等临时文本按节流速度显示完，再切换成后端保存的完整消息。
        await waitForStreamDrain()
        if (mounted.current && !controller.signal.aborted && viewingTurn()) {
          active.current = sessionId
          setActiveId(sessionId)
          confirmed.current = session
          setDetail({ status: 'ready', value: session })
          setPending(null)
        }
      } catch (error: unknown) {
        if (mounted.current && !controller.signal.aborted && viewingTurn()) {
          confirmed.current = undefined
          setDetail({ status: 'error', message: `结果尚未回读确认：${errorText(error)}` })
        }
      }
    } else if (mounted.current && !controller.signal.aborted) {
      clearStreamBuffer()
      setPending(null)
    }
    lock.current = false
    if (mounted.current && !controller.signal.aborted) {
      setBusy(false)
      setRunningSessionId('')
      if (sessionId) publishAgentUpdate(projectId, actorId, sessionId, source)
      if (session) {
        const previousMessages = new Set(current?.messages.map((m) => m.message_id))
        const previousOperations = new Set(current?.operations.map((op) => op.operation_id))
        const hasReply = session.messages.some(
          (m) => m.role === 'assistant' && m.content && !previousMessages.has(m.message_id),
        )
        const hasNewOperation = session.operations.some(
          (op) => op.status === 'pending' && !previousOperations.has(op.operation_id),
        )
        if (hasReply) noteAgentReply(projectId, actorId, session.session_id)
        if (completed && (hasReply || hasNewOperation)) completion.current?.(session)
      }
    }
    return { accepted, completed, session }
  }
  function canDecide(id: string) {
    return (
      !busy &&
      !!actorId &&
      !!projectId &&
      detail?.status === 'ready' &&
      detail.value.status !== 'running' &&
      detail.value.operations.some(
        (op) =>
          op.operation_id === id &&
          op.session_id === detail.value.session_id &&
          op.status === 'pending',
      )
    )
  }
  return {
    detail,
    activeId,
    pending,
    busy,
    cancelling,
    runningSessionId,
    error,
    select,
    refreshDetail,
    cancel,
    canDecide,
    send: (prompt: string, references: ContextReference[] = []) => run({ prompt, references }),
    resolve: (decisions: OperationDecisionItem[]) => run({ decisions }),
  }
}
