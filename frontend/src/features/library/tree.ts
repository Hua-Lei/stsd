import type { CaseNode, TestPointMap } from './types'

/** 用例树的纯数据操作集中在这里，页面和树组件共用这些函数。 */
export function pointIdsIn(nodes: CaseNode[]): string[] {
  return nodes.flatMap((node) =>
    node.children ? pointIdsIn(node.children) : [node.id],
  )
}

export function sectionIdsIn(nodes: CaseNode[]): string[] {
  return nodes.flatMap((node) =>
    node.children ? [node.id, ...sectionIdsIn(node.children)] : [],
  )
}

export function filterNodes(
  nodes: CaseNode[],
  query: string,
  testPoints: TestPointMap,
): CaseNode[] {
  const search = query.trim().toLowerCase()
  if (!search) return nodes
  return nodes.flatMap((node) => {
    if (node.name.toLowerCase().includes(search)) return [node]
    if (node.children) {
      const children = filterNodes(node.children, search, testPoints)
      return children.length ? [{ ...node, children }] : []
    }
    return testPoints[node.id]?.description.toLowerCase().includes(search)
      ? [node]
      : []
  })
}
