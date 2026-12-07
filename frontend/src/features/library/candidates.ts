import type { LibraryData } from '../../types/library'
import { getSectionTree } from './api'

/** 可加入任务的用例候选；只有已冻结修订的测试点会出现在树中。 */
export interface FrozenCandidate {
  id: string
  name: string
  frozenRevision?: number
  children?: FrozenCandidate[]
}

/** 从后端用例库递归读取当前项目下已有冻结修订的测试点。 */
export async function loadFrozenCandidates(
  projectId: string,
): Promise<FrozenCandidate[] | null> {
  try {
    return await readSection(projectId, null)
  } catch {
    return null
  }
}

async function readSection(
  projectId: string,
  sectionId: string | null,
): Promise<FrozenCandidate[]> {
  const nodes = await getSectionTree(projectId, sectionId)
  const result = await Promise.all(
    nodes.map(async (node): Promise<FrozenCandidate | null> => {
      if (node.node_type === 'testpoint') {
        return node.latest_frozen_revision_ver === null
          ? null
          : {
              id: node.node_id,
              name: node.name,
              frozenRevision: node.latest_frozen_revision_ver,
            }
      }
      const children = await readSection(projectId, node.node_id)
      return children.length
        ? { id: node.node_id, name: node.name, children }
        : null
    }),
  )
  return result.filter((node): node is FrozenCandidate => node !== null)
}

/** 本地演示项目的候选，保留没有后端时的用例选择能力。 */
export function localFrozenCandidates(library: LibraryData): FrozenCandidate[] {
  const walk = (nodes: LibraryData['tree']): FrozenCandidate[] =>
    nodes.flatMap((node): FrozenCandidate[] => {
      if (node.children) {
        const children = walk(node.children)
        return children.length
          ? [{ id: node.id, name: node.name, children }]
          : []
      }
      const point = library.testPoints[node.id]
      const frozen = point?.revisions.find((revision) => revision.status === 'frozen')
      return point && frozen
        ? [{ id: node.id, name: point.name, frozenRevision: frozen.version }]
        : []
    })
  return walk(library.tree)
}
