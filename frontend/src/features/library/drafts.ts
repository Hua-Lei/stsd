import { useSyncExternalStore } from 'react'

type Drafts = Record<string, string>
type Update = Drafts | ((current: Drafts) => Drafts)

let drafts: Drafts = {}
const listeners = new Set<() => void>()

function emit() {
  listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** 编辑器草稿只保存在内存中，刷新页面后清空。 */
export function readDraft(key: string): string | undefined {
  return drafts[key]
}

export function useDrafts() {
  const current = useSyncExternalStore(subscribe, () => drafts)
  const update = (value: Update) => {
    const next = typeof value === 'function' ? value(drafts) : value
    drafts = next
    emit()
  }
  return [current, update] as const
}
