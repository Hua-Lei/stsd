import { useCallback, useEffect, useState } from 'react'
import type { PageId } from '../types/platform'
const pages: PageId[] = [
  'welcome',
  'start',
  'auth',
  'help',
  'project',
  'library',
  'tasks',
  'ai',
  'settings',
]
function readPage(): PageId {
  const value = location.hash.slice(1).split('?')[0]
  return pages.includes(value as PageId) ? (value as PageId) : 'welcome'
}
export function useNavigation() {
  const [page, setPage] = useState<PageId>(readPage)
  useEffect(() => {
    const read = () => setPage(readPage())
    window.addEventListener('hashchange', read)
    return () => window.removeEventListener('hashchange', read)
  }, [])
  const navigate = useCallback((next: PageId) => {
    if (readPage() === next) setPage(next)
    else location.hash = next
  }, [])
  return [page, navigate] as const
}
