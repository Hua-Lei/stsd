import type { TreeNode } from '../../types/library'

export function pointIdsIn(nodes: TreeNode[]): string[] {
  return nodes.flatMap((node) => (node.children ? pointIdsIn(node.children) : [node.id]))
}
export function sectionIdsIn(nodes: TreeNode[]): string[] {
  return nodes.flatMap((node) => (node.children ? [node.id, ...sectionIdsIn(node.children)] : []))
}
export function sectionsIn(nodes: TreeNode[], prefix = ''): { value: string; label: string }[] {
  return nodes.flatMap((node) =>
    node.children
      ? [
          { value: node.id, label: `${prefix}${node.name}` },
          ...sectionsIn(node.children, `${prefix}${node.name} / `),
        ]
      : [],
  )
}
export function removeNode(nodes: TreeNode[], id: string): TreeNode[] {
  return nodes
    .filter((node) => node.id !== id)
    .map((node) => (node.children ? { ...node, children: removeNode(node.children, id) } : node))
}
export function insertNode(nodes: TreeNode[], parentId: string, item: TreeNode): TreeNode[] {
  if (!parentId) return [...nodes, item]
  return nodes.map((node) =>
    node.id === parentId && node.children
      ? { ...node, children: [...node.children, item] }
      : node.children
        ? { ...node, children: insertNode(node.children, parentId, item) }
        : node,
  )
}
export function renameNode(nodes: TreeNode[], id: string, name: string): TreeNode[] {
  return nodes.map((node) => ({
    ...node,
    name: node.id === id ? name : node.name,
    ...(node.children ? { children: renameNode(node.children, id, name) } : {}),
  }))
}
