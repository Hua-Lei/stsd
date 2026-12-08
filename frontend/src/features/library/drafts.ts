import { useLocalStorage } from '../../hooks/useLocalStorage'

type Drafts = Record<string, string>
const DRAFTS_KEY = 'stsd.editor-drafts.v2'
const isDrafts = (value: unknown): value is Drafts =>
  !!value &&
  typeof value === 'object' &&
  !Array.isArray(value) &&
  Object.values(value).every((entry) => typeof entry === 'string')

/** JSON 编辑草稿沿用本机存储，刷新后可恢复。 */
export function readDraft(key: string): string | undefined {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(DRAFTS_KEY) ?? '{}')
    return isDrafts(saved) ? saved[key] : undefined
  } catch {
    return undefined
  }
}

export function useDrafts() {
  return useLocalStorage<Drafts>(DRAFTS_KEY, () => ({}), isDrafts)
}
