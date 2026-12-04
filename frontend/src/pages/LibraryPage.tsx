import { useEffect, useState } from 'react'
import CaseTree from '../components/CaseTree'
import CaseDetails from '../components/CaseDetails'
import { sectionIdsIn } from '../features/library/tree'
import type {
  CaseAction,
  LibraryPreview,
  SelectionMode,
} from '../features/library/types'

interface LibraryPageProps {
  library: LibraryPreview
  query: string
  onNotice: (message: string) => void
}

/** 用例库页面保存展开、勾选和当前详情状态，并组合用例树与详情区。 */
export default function LibraryPage({ library, query, onNotice }: LibraryPageProps) {
  const [expandedIds, setExpandedIds] = useState<string[]>(library.initialExpandedIds)
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)

  useEffect(() => {
    if (query.trim()) setExpandedIds(sectionIdsIn(library.tree))
  }, [query, library.tree])

  function toggleExpand(id: string) {
    setExpandedIds((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id])
  }

  function toggleSelected(ids: string[], checked: boolean) {
    setSelectedIds((current) => checked ? [...new Set([...current, ...ids])] : current.filter((id) => !ids.includes(id)))
  }

  function changeSelection(mode: SelectionMode, visibleIds: string[]) {
    if (mode === 'clear') {
      setSelectedIds([])
      return
    }
    const ids = mode === 'all' ? visibleIds : visibleIds.filter((id) => library.testPoints[id].status === mode)
    setSelectedIds(ids)
  }

  function handleAction(action: CaseAction) {
    if (action === 'Add to Task') {
      const count = selectedIds.length || (activeId ? 1 : 0)
      onNotice(count ? `Add to Task：已选择 ${count} 个测试点。当前仅演示反馈，尚未创建任务。` : '请先勾选测试点，或点击一个测试点的名称。')
      return
    }
    if (!activeId) return onNotice('请先点击一个测试点的名称，查看它的详情。')
    onNotice(`${action}：当前为本地界面演示，尚未连接执行或修订接口。`)
  }

  return (
    <main className="repository-workspace" aria-label="UseCase Repository">
      <CaseTree
        tree={library.tree}
        testPoints={library.testPoints}
        query={query}
        expandedIds={expandedIds}
        selectedIds={selectedIds}
        activeId={activeId}
        onToggleExpand={toggleExpand}
        onToggleSelected={toggleSelected}
        onActivate={setActiveId}
        onSelectMode={changeSelection}
        onFoldAll={() => setExpandedIds(expandedIds.length ? [] : sectionIdsIn(library.tree))}
      />
      <CaseDetails point={activeId ? library.testPoints[activeId] : null} onAction={handleAction} />
    </main>
  )
}
