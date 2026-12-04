import type { ChangeEvent } from 'react'
import { Chevron } from './Icons'
import StatusMark from './StatusMark'
import { filterNodes, pointIdsIn } from '../features/library/tree'
import type { CaseNode, SelectionMode, TestPointMap } from '../features/library/types'

interface TreeNodeProps {
  node: CaseNode
  testPoints: TestPointMap
  expandedIds: string[]
  selectedIds: string[]
  activeId: string | null
  onToggleExpand: (id: string) => void
  onToggleSelected: (ids: string[], checked: boolean) => void
  onActivate: (id: string) => void
}

function TreeNode({
  node,
  testPoints,
  expandedIds,
  selectedIds,
  activeId,
  onToggleExpand,
  onToggleSelected,
  onActivate,
}: TreeNodeProps) {
  const children = node.children
  const isSection = children !== undefined
  const isExpanded = expandedIds.includes(node.id)
  const descendantIds = pointIdsIn([node])
  const checkedCount = descendantIds.filter((id) => selectedIds.includes(id)).length
  const isChecked = checkedCount === descendantIds.length && descendantIds.length > 0
  const isMixed = checkedCount > 0 && !isChecked

  return (
    <li className={`tree-node ${isSection ? 'tree-node--section' : ''}`}>
      <div className={`tree-row ${activeId === node.id ? 'tree-row--active' : ''}`}>
        <input
          className="tree-checkbox"
          type="checkbox"
          checked={isChecked}
          aria-label={`选择 ${node.name}`}
          ref={(element: HTMLInputElement | null) => {
            if (element) element.indeterminate = isMixed
          }}
          onChange={(event: ChangeEvent<HTMLInputElement>) => onToggleSelected(descendantIds, event.target.checked)}
        />
        <button className="tree-label" title={node.name} aria-pressed={isSection ? undefined : activeId === node.id}
          onClick={() => isSection ? onToggleExpand(node.id) : onActivate(node.id)}>{node.name}</button>
        {isSection ? (
          <button className="tree-toggle" aria-label={`${isExpanded ? '折叠' : '展开'} ${node.name}`} aria-expanded={isExpanded}
            onClick={() => onToggleExpand(node.id)}><Chevron open={isExpanded} /></button>
        ) : <StatusMark status={testPoints[node.id]?.status ?? null} />}
      </div>
      {isSection && isExpanded && children && (
        <ul className="tree-children">
          {children.map((child) => (
            <TreeNode
              key={child.id}
              node={child}
              testPoints={testPoints}
              expandedIds={expandedIds}
              selectedIds={selectedIds}
              activeId={activeId}
              onToggleExpand={onToggleExpand}
              onToggleSelected={onToggleSelected}
              onActivate={onActivate}
            />
          ))}
        </ul>
      )}
    </li>
  )
}

interface CaseTreeProps {
  tree: CaseNode[]
  testPoints: TestPointMap
  query: string
  expandedIds: string[]
  selectedIds: string[]
  activeId: string | null
  onToggleExpand: (id: string) => void
  onToggleSelected: (ids: string[], checked: boolean) => void
  onActivate: (id: string) => void
  onSelectMode: (mode: SelectionMode, visibleIds: string[]) => void
  onFoldAll: () => void
}

const selectionModes: SelectionMode[] = ['all', 'frozen', 'draft', 'clear']

function isSelectionMode(value: string): value is SelectionMode {
  return (selectionModes as string[]).includes(value)
}

export default function CaseTree({
  tree,
  testPoints,
  query,
  expandedIds,
  selectedIds,
  activeId,
  onToggleExpand,
  onToggleSelected,
  onActivate,
  onSelectMode,
  onFoldAll,
}: CaseTreeProps) {
  const visibleTree = filterNodes(tree, query, testPoints)

  return (
    <section className="tree-panel" aria-label="用例库目录">
      <div className="tree-toolbar">
        <select
          className="outline-button selection-menu"
          aria-label="批量选择用例"
          value=""
          onChange={(event: ChangeEvent<HTMLSelectElement>) => {
            const mode = event.target.value
            if (isSelectionMode(mode)) onSelectMode(mode, pointIdsIn(visibleTree))
          }}
        >
          <option value="" disabled>Select...</option>
          <option value="all">Select all</option>
          <option value="frozen">Frozen only</option>
          <option value="draft">In revision</option>
          <option value="clear">Clear selection</option>
        </select>
        <button className="outline-button" onClick={onFoldAll}>{expandedIds.length ? 'Fold All' : 'Expand All'}</button>
      </div>
      <div className="tree-scroll">
        {visibleTree.length ? (
          <ul className="tree-root" aria-label="测试点列表">
            {visibleTree.map((node) => (
              <TreeNode
                key={node.id}
                node={node}
                testPoints={testPoints}
                expandedIds={expandedIds}
                selectedIds={selectedIds}
                activeId={activeId}
                onToggleExpand={onToggleExpand}
                onToggleSelected={onToggleSelected}
                onActivate={onActivate}
              />
            ))}
          </ul>
        ) : <p className="tree-empty">没有找到匹配的测试点。</p>}
      </div>
    </section>
  )
}
