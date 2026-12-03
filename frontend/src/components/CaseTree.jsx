import { Chevron } from './Icons.jsx'
import StatusMark from './StatusMark.jsx'
import { pointIdsIn, filterNodes } from '../features/library/tree.js'

function TreeNode({ node, testPoints, expandedIds, selectedIds, activeId, onToggleExpand, onToggleSelected, onActivate }) {
  const isSection = Boolean(node.children)
  const isExpanded = expandedIds.includes(node.id)
  const descendantIds = pointIdsIn([node])
  const checkedCount = descendantIds.filter((id) => selectedIds.includes(id)).length
  const isChecked = checkedCount === descendantIds.length && descendantIds.length > 0
  const isMixed = checkedCount > 0 && !isChecked

  return (
    <li className={`tree-node ${isSection ? 'tree-node--section' : ''}`}>
      <div className={`tree-row ${activeId === node.id ? 'tree-row--active' : ''}`}>
        <input className="tree-checkbox" type="checkbox" checked={isChecked} aria-label={`选择 ${node.name}`}
          ref={(element) => { if (element) element.indeterminate = isMixed }}
          onChange={(event) => onToggleSelected(descendantIds, event.target.checked)} />
        <button className="tree-label" title={node.name} aria-pressed={isSection ? undefined : activeId === node.id}
          onClick={() => isSection ? onToggleExpand(node.id) : onActivate(node.id)}>{node.name}</button>
        {isSection ? (
          <button className="tree-toggle" aria-label={`${isExpanded ? '折叠' : '展开'} ${node.name}`} aria-expanded={isExpanded}
            onClick={() => onToggleExpand(node.id)}><Chevron open={isExpanded} /></button>
        ) : <StatusMark status={testPoints[node.id]?.status} />}
      </div>
      {isSection && isExpanded && (
        <ul className="tree-children">
          {node.children.map((child) => <TreeNode key={child.id} node={child} testPoints={testPoints} expandedIds={expandedIds}
            selectedIds={selectedIds} activeId={activeId} onToggleExpand={onToggleExpand}
            onToggleSelected={onToggleSelected} onActivate={onActivate} />)}
        </ul>
      )}
    </li>
  )
}

export default function CaseTree({ tree, testPoints, query, expandedIds, selectedIds, activeId, onToggleExpand, onToggleSelected, onActivate, onSelectMode, onFoldAll }) {
  const visibleTree = filterNodes(tree, query, testPoints)

  return (
    <section className="tree-panel" aria-label="用例库目录">
      <div className="tree-toolbar">
        <select className="outline-button selection-menu" aria-label="批量选择用例" value=""
          onChange={(event) => onSelectMode(event.target.value, pointIdsIn(visibleTree))}>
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
            {visibleTree.map((node) => <TreeNode key={node.id} node={node} testPoints={testPoints} expandedIds={expandedIds}
              selectedIds={selectedIds} activeId={activeId} onToggleExpand={onToggleExpand}
              onToggleSelected={onToggleSelected} onActivate={onActivate} />)}
          </ul>
        ) : <p className="tree-empty">没有找到匹配的测试点。</p>}
      </div>
    </section>
  )
}
