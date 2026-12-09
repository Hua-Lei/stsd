import { useEffect, useState, useSyncExternalStore } from 'react'

interface UnreadStore {
  unread: ReadonlySet<string>
  listeners: Set<() => void>
  subscribe: (listener: () => void) => () => void
}

const stores = new Map<string, UnreadStore>()
const focus = new Map<string, Map<string, number>>()

function channelKey(projectId: string, actorId: string) {
  return JSON.stringify([projectId, actorId])
}

function storageKey(projectId: string, actorId: string) {
  return `stsd.agent.unread:${channelKey(projectId, actorId)}`
}

function loadUnread(projectId: string, actorId: string) {
  try {
    const parsed: unknown = JSON.parse(
      sessionStorage.getItem(storageKey(projectId, actorId)) ?? '[]',
    )
    return new Set(
      Array.isArray(parsed)
        ? parsed.filter((item): item is string => typeof item === 'string')
        : [],
    )
  } catch {
    return new Set<string>()
  }
}

function saveUnread(projectId: string, actorId: string, unread: ReadonlySet<string>) {
  try {
    sessionStorage.setItem(storageKey(projectId, actorId), JSON.stringify([...unread]))
  } catch {
    // 浏览器禁用存储时只在内存里保留未读状态。
  }
}

function storeFor(projectId: string, actorId: string) {
  const key = channelKey(projectId, actorId)
  let store = stores.get(key)
  if (!store) {
    const listeners = new Set<() => void>()
    store = {
      unread: loadUnread(projectId, actorId),
      listeners,
      subscribe(listener) {
        listeners.add(listener)
        return () => {
          listeners.delete(listener)
        }
      },
    }
    stores.set(key, store)
  }
  return store
}

function emit(projectId: string, actorId: string, store: UnreadStore) {
  saveUnread(projectId, actorId, store.unread)
  store.listeners.forEach((listener) => listener())
}

export function markAgentRead(projectId: string, actorId: string, sessionId: string) {
  if (!projectId || !actorId || !sessionId) return
  const store = storeFor(projectId, actorId)
  if (!store.unread.has(sessionId)) return
  const next = new Set(store.unread)
  next.delete(sessionId)
  store.unread = next
  emit(projectId, actorId, store)
}

export function markAgentUnread(projectId: string, actorId: string, sessionId: string) {
  if (!projectId || !actorId || !sessionId) return
  const store = storeFor(projectId, actorId)
  if (store.unread.has(sessionId)) return
  store.unread = new Set(store.unread).add(sessionId)
  emit(projectId, actorId, store)
}

function adjustFocus(projectId: string, actorId: string, sessionId: string, delta: number) {
  const key = channelKey(projectId, actorId)
  let sessions = focus.get(key)
  if (!sessions) {
    sessions = new Map()
    focus.set(key, sessions)
  }
  const count = (sessions.get(sessionId) ?? 0) + delta
  if (count > 0) sessions.set(sessionId, count)
  else sessions.delete(sessionId)
  if (!sessions.size) focus.delete(key)
}

function isFocused(projectId: string, actorId: string, sessionId: string) {
  return (focus.get(channelKey(projectId, actorId))?.get(sessionId) ?? 0) > 0
}

/** 回复完成时：正在看的会话标为已读，其余标为未读。 */
export function noteAgentReply(projectId: string, actorId: string, sessionId: string) {
  if (!sessionId) return
  if (isFocused(projectId, actorId, sessionId)) markAgentRead(projectId, actorId, sessionId)
  else markAgentUnread(projectId, actorId, sessionId)
}

export function useAgentUnread(projectId: string, actorId: string) {
  const store = storeFor(projectId, actorId)
  return useSyncExternalStore(store.subscribe, () => store.unread)
}

export function useDocumentVisible() {
  const [visible, setVisible] = useState(() => document.visibilityState === 'visible')
  useEffect(() => {
    const update = () => setVisible(document.visibilityState === 'visible')
    document.addEventListener('visibilitychange', update)
    return () => document.removeEventListener('visibilitychange', update)
  }, [])
  return visible
}

/** 组件把“用户正在看哪个会话”登记到共享状态，供未读判断使用。 */
export function useAgentFocus(
  projectId: string,
  actorId: string,
  sessionId: string,
  focused: boolean,
) {
  useEffect(() => {
    if (!projectId || !actorId || !sessionId || !focused) return
    adjustFocus(projectId, actorId, sessionId, 1)
    return () => adjustFocus(projectId, actorId, sessionId, -1)
  }, [projectId, actorId, sessionId, focused])
}
