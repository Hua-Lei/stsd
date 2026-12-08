import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { ApiError } from '../../api/http'
import { decideOperation, getSession, sendMessage, type OperationDecision } from './api'
import { publishAgentUpdate, useAgentUpdates } from './updates'
import type { AgentEvent, AgentOperation, SessionView } from './types'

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
type Action = { prompt: string } | { operationId: string; decision: OperationDecision }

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
  const [decisionId, setDecisionId] = useState('')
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
    }
  }, [])
  const refreshDetail = useCallback(() => {
    if (!active.current || lock.current) return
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
  }, [projectId, actorId])
  const select = useCallback(
    (id: string) => {
      if (lock.current) return
      readSequence.current++
      reading.current?.abort()
      active.current = id
      confirmed.current = undefined
      setActiveId(id)
      setDetail(null)
      setPending(null)
      setError('')
      if (id) refreshDetail()
    },
    [refreshDetail],
  )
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
      !current?.operations.some(
        (op) =>
          op.operation_id === action.operationId &&
          op.session_id === current.session_id &&
          op.status === 'pending',
      )
    )
      return { accepted: false, completed: false }
    lock.current = true
    readSequence.current++
    reading.current?.abort()
    const controller = new AbortController()
    generation.current = controller
    let sessionId = active.current,
      accepted = false,
      completed = false,
      session: SessionView | undefined
    setBusy(true)
    setDecisionId(isMessage ? '' : action.operationId)
    setError('')
    setPending({
      prompt: isMessage ? action.prompt : undefined,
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
      } else if (event.event === 'message_delta' || event.event === 'thinking_delta') {
        const field = event.event === 'message_delta' ? 'answer' : 'thinking'
        setPending((p) => p && { ...p, [field]: p[field] + event.data.delta })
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
      if (isMessage) await sendMessage({ ...options, prompt: action.prompt })
      else
        await decideOperation({
          ...options,
          sessionId,
          operationId: action.operationId,
          decision: action.decision,
        })
      completed = true
    } catch (error: unknown) {
      if (mounted.current && !controller.signal.aborted) setError(errorText(error))
    }
    // 审批可能已写库而后续模型失败；包括 HTTP 错误在内都回读原会话核对真实结果。
    if (sessionId && mounted.current && !controller.signal.aborted) {
      active.current = sessionId
      setActiveId(sessionId)
      try {
        session = await getSession(projectId, sessionId, actorId, controller.signal)
        if (mounted.current && !controller.signal.aborted) {
          confirmed.current = session
          setDetail({ status: 'ready', value: session })
          setPending(null)
        }
      } catch (error: unknown) {
        if (mounted.current && !controller.signal.aborted) {
          confirmed.current = undefined
          setDetail({ status: 'error', message: `结果尚未回读确认：${errorText(error)}` })
        }
      }
    } else if (mounted.current && !controller.signal.aborted) setPending(null)
    lock.current = false
    if (mounted.current && !controller.signal.aborted) {
      setBusy(false)
      setDecisionId('')
      if (sessionId) publishAgentUpdate(projectId, actorId, sessionId, source)
      if (completed && session) {
        const previousMessages = new Set(current?.messages.map((m) => m.message_id))
        const previousOperations = new Set(current?.operations.map((op) => op.operation_id))
        const hasReply = session.messages.some(
          (m) => m.role === 'assistant' && m.content && !previousMessages.has(m.message_id),
        )
        const hasNewOperation = session.operations.some(
          (op) => op.status === 'pending' && !previousOperations.has(op.operation_id),
        )
        if (hasReply || hasNewOperation) completion.current?.(session)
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
    decisionId,
    error,
    select,
    refreshDetail,
    canDecide,
    send: (prompt: string) => run({ prompt }),
    decide: (operationId: string, decision: OperationDecision) => run({ operationId, decision }),
  }
}
