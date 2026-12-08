import { useCallback, useEffect, useSyncExternalStore, type SetStateAction } from 'react'
import {
  chatKey,
  initialConversations,
  isConversationStore,
} from '../features/platform/conversations'
import type { ConversationStore } from '../types/assistant'

function createStore(projectId: string) {
  const key = chatKey(projectId)
  const listeners = new Set<() => void>()
  function read(): ConversationStore | undefined {
    try {
      const parsed: unknown = JSON.parse(localStorage.getItem(key) ?? 'null')
      if (isConversationStore(parsed)) return parsed
    } catch {
      /* 无法读取时保留当前会话。 */
    }
  }
  let snapshot = { value: read() ?? initialConversations(projectId), storageError: false }
  function publish(value: ConversationStore) {
    let storageError = false
    try {
      localStorage.setItem(key, JSON.stringify(value))
    } catch {
      storageError = true
    }
    if (snapshot.value === value && snapshot.storageError === storageError) return
    snapshot = { value, storageError }
    listeners.forEach((listener) => listener())
  }
  return {
    getSnapshot: () => snapshot,
    subscribe: (listener: () => void) => {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
    update: (update: SetStateAction<ConversationStore>) => {
      publish(typeof update === 'function' ? update(snapshot.value) : update)
      return !snapshot.storageError
    },
    refresh: () => {
      const saved = read()
      publish(
        saved && JSON.stringify(saved) !== JSON.stringify(snapshot.value) ? saved : snapshot.value,
      )
    },
  }
}

const stores = new Map<string, ReturnType<typeof createStore>>()

function getStore(projectId: string) {
  let store = stores.get(projectId)
  if (!store) {
    store = createStore(projectId)
    stores.set(projectId, store)
  }
  return store
}

export function updateConversations(projectId: string, update: SetStateAction<ConversationStore>) {
  return getStore(projectId).update(update)
}

/** AI 页面订阅项目会话归档，统一更新和保存到浏览器。 */
export function useConversations(projectId: string) {
  const currentStore = getStore(projectId)
  const snapshot = useSyncExternalStore(currentStore.subscribe, currentStore.getSnapshot)
  useEffect(() => currentStore.refresh(), [currentStore])
  const update = useCallback(
    (next: SetStateAction<ConversationStore>) => {
      currentStore.update(next)
    },
    [currentStore],
  )
  return [snapshot.value, update, snapshot.storageError] as const
}
