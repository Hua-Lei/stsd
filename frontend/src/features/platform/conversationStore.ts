import { useCallback, useSyncExternalStore } from 'react'
import type { ConversationStore } from '../../types/assistant'
import { initialConversations, newConversation } from './conversations'

type Update =
  | ConversationStore
  | ((current: ConversationStore) => ConversationStore)

const stores = new Map<string, ConversationStore>()
const listeners = new Map<string, Set<() => void>>()

export function readConversations(projectId: string): ConversationStore {
  let store = stores.get(projectId)
  if (!store) {
    store = initialConversations(projectId)
    stores.set(projectId, store)
  }
  return store
}

function emit(projectId: string) {
  listeners.get(projectId)?.forEach((listener) => listener())
}

export function updateConversations(projectId: string, update: Update) {
  const current = readConversations(projectId)
  const next = typeof update === 'function' ? update(current) : update
  if (next === current) return
  stores.set(projectId, next)
  emit(projectId)
}

/** 从执行记录进入 AI 页面时，在内存中新建一条分析会话。 */
export function prepareAnalysisConversation(
  projectId: string,
  title: string,
): string {
  const next = { ...newConversation(), title }
  updateConversations(projectId, (store) => ({
    ...store,
    activeId: next.id,
    conversations: [next, ...store.conversations],
  }))
  return next.id
}

/** 会话只保存在内存中，刷新页面后清空。 */
export function useConversations(projectId: string) {
  const subscribe = useCallback(
    (listener: () => void) => {
      const set = listeners.get(projectId) ?? new Set<() => void>()
      set.add(listener)
      listeners.set(projectId, set)
      return () => {
        set.delete(listener)
        if (!set.size) listeners.delete(projectId)
      }
    },
    [projectId],
  )
  const snapshot = useCallback(
    () => readConversations(projectId),
    [projectId],
  )
  const update = useCallback(
    (value: Update) => updateConversations(projectId, value),
    [projectId],
  )
  const store = useSyncExternalStore(subscribe, snapshot)
  return [store, update] as const
}
