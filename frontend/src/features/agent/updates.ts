import { useSyncExternalStore } from 'react'

interface Update {
  revision: number
  sessionId: string
  source: string
}
const channels = new Map<string, ReturnType<typeof createChannel>>()
function createChannel() {
  let snapshot: Update = { revision: 0, sessionId: '', source: '' }
  const listeners = new Set<() => void>()
  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
    publish(sessionId: string, source: string) {
      snapshot = { revision: snapshot.revision + 1, sessionId, source }
      listeners.forEach((listener) => listener())
    },
  }
}
function channel(projectId: string, actorId: string) {
  const key = JSON.stringify([projectId, actorId])
  let value = channels.get(key)
  if (!value) {
    value = createChannel()
    channels.set(key, value)
  }
  return value
}
/** 仅广播数据变化；会话和操作结果始终重新读取后端。 */
export function publishAgentUpdate(
  projectId: string,
  actorId: string,
  sessionId: string,
  source: string,
) {
  channel(projectId, actorId).publish(sessionId, source)
}
export function useAgentUpdates(projectId: string, actorId: string) {
  const store = channel(projectId, actorId)
  return useSyncExternalStore(store.subscribe, store.getSnapshot)
}
