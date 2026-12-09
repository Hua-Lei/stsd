import { useEffect, useRef, useState } from 'react'
import { listSessions } from './api'
import { errorText, useAgentConversation, type Load } from './useAgentConversation'
import { markAgentRead } from './unread'
import { useAgentUpdates } from './updates'
import type { ContextReference, SessionSummary, SessionView } from './types'

/** 仅 AI 会话页加载历史；即时浮窗直接使用单会话 hook。 */
export function useAgentSessions(
  projectId: string,
  actorId: string,
  initialId = '',
  onComplete?: (session: SessionView) => void,
) {
  const conversation = useAgentConversation(projectId, actorId, onComplete)
  const update = useAgentUpdates(projectId, actorId)
  const [history, setHistory] = useState<Load<SessionSummary[]>>({ status: 'loading' })
  const [reload, setReload] = useState(0)
  const selected = useRef(!!initialId)
  const selectConversation = conversation.select
  useEffect(() => {
    if (initialId) {
      selected.current = true
      markAgentRead(projectId, actorId, initialId)
      selectConversation(initialId)
    }
  }, [initialId, projectId, actorId, selectConversation])
  useEffect(() => {
    const controller = new AbortController()
    // oxlint-disable-next-line react/set-state-in-effect
    setHistory({ status: 'loading' })
    Promise.resolve()
      .then(() => listSessions(projectId, actorId, controller.signal))
      .then((sessions) => {
        if (controller.signal.aborted) return
        if (!Array.isArray(sessions) || sessions.some((s) => s.project_id !== projectId))
          throw new Error('返回的会话列表与当前项目不一致。')
        setHistory({ status: 'ready', value: sessions })
        if (!selected.current) {
          selected.current = true
          selectConversation(sessions[0]?.session_id ?? '')
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setHistory({ status: 'error', message: errorText(error) })
      })
    return () => controller.abort()
  }, [projectId, actorId, reload, update.revision, selectConversation])
  return {
    ...conversation,
    history,
    select(id: string) {
      selected.current = true
      markAgentRead(projectId, actorId, id)
      conversation.select(id)
    },
    send(prompt: string, references: ContextReference[] = []) {
      selected.current = true
      return conversation.send(prompt, references)
    },
    refreshHistory() {
      setReload((n) => n + 1)
      conversation.refreshDetail()
    },
  }
}
