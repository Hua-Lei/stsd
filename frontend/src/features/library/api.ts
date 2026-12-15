import { request, type RequestOptions } from '../../api/http'
import type {
  CreateTestPointInput,
  CreateRevisionInput,
  FullLibraryTreeNode,
  LibraryProject,
  LibraryTreeNode,
  TestPointRevision,
  SectionTreeNode,
  TestPointTreeNode,
  SaveImplementationInput,
  RevisionTrialResult,
  UpdateDraftRevisionInput,
} from './types'

export function getLibraryProject(
  projectId: string,
  options: RequestOptions = {},
): Promise<LibraryProject> {
  return request<LibraryProject>(`/projects/${encodeURIComponent(projectId)}`, {
    ...options,
    method: 'GET',
  })
}

export function getSectionTree(
  projectId: string,
  sectionId: string | null = null,
  options: RequestOptions = {},
): Promise<LibraryTreeNode[]> {
  const query = sectionId === null ? '' : `?${new URLSearchParams({ section_id: sectionId })}`
  return request<LibraryTreeNode[]>(
    `/projects/${encodeURIComponent(projectId)}/library/tree${query}`,
    {
      ...options,
      method: 'GET',
    },
  )
}

// 从项目根开始逐层读取，为每个目录附上完整的 children。
export async function getFullLibraryTree(
  projectId: string,
  options: RequestOptions = {},
): Promise<FullLibraryTreeNode[]> {
  async function readSection(sectionId: string | null): Promise<FullLibraryTreeNode[]> {
    const nodes = await getSectionTree(projectId, sectionId, options)
    const tree: FullLibraryTreeNode[] = []

    for (const node of nodes) {
      if (node.node_type === 'section') {
        const children = await readSection(node.node_id)
        tree.push({ ...node, children })
      } else {
        tree.push(node)
      }
    }

    return tree
  }

  return readSection(null)
}

export function getLatestTestPointRevision(
  testpointId: string,
  options: RequestOptions = {},
): Promise<TestPointRevision> {
  return request<TestPointRevision>(
    `/library/testpoints/${encodeURIComponent(testpointId)}/revisions/latest`,
    { ...options, method: 'GET' },
  )
}

export function listTestPointRevisions(
  testpointId: string,
  options: RequestOptions = {},
): Promise<TestPointRevision[]> {
  return request<TestPointRevision[]>(
    `/library/testpoints/${encodeURIComponent(testpointId)}/revisions`,
    { ...options, method: 'GET' },
  )
}

export function getTestPointRevision(
  testpointId: string,
  revisionVer: number,
  options: RequestOptions = {},
): Promise<TestPointRevision> {
  return request<TestPointRevision>(
    `/library/testpoints/${encodeURIComponent(testpointId)}/revisions/${revisionVer}`,
    { ...options, method: 'GET' },
  )
}

export function createSection(
  projectId: string,
  name: string,
  parentId: string | null = null,
  options: RequestOptions = {},
): Promise<SectionTreeNode> {
  return request<SectionTreeNode>(`/projects/${encodeURIComponent(projectId)}/library/sections`, {
    ...options,
    method: 'POST',
    body: {
      name,
      parent_id: parentId,
    },
  })
}

export function createTestPoint(
  projectId: string,
  input: CreateTestPointInput,
  options: RequestOptions = {},
): Promise<TestPointTreeNode> {
  return request<TestPointTreeNode>(
    `/projects/${encodeURIComponent(projectId)}/library/testpoints`,
    { ...options, method: 'POST', body: input },
  )
}

export function getLibraryProjectVersions(
  projectId: string,
  options: RequestOptions = {},
): Promise<string[]> {
  return request<string[]>(`/projects/${encodeURIComponent(projectId)}/versions`, {
    ...options,
    method: 'GET',
  })
}

// 后端统一删除目录或用例；删除目录时会同时软删除全部后代。
export function deleteLibraryNode(nodeId: string, options: RequestOptions = {}): Promise<string[]> {
  return request<string[]>(`/library/nodes/${encodeURIComponent(nodeId)}`, {
    ...options,
    method: 'DELETE',
  })
}

export function createRevision(
  testpointId: string,
  input: CreateRevisionInput,
  options: RequestOptions = {},
): Promise<TestPointRevision> {
  return request<TestPointRevision>(
    `/library/testpoints/${encodeURIComponent(testpointId)}/revisions`,
    {
      ...options,
      method: 'POST',
      body: input,
    },
  )
}

export function updateDraftRevision(
  testpointId: string,
  revisionVer: number,
  input: UpdateDraftRevisionInput,
  options: RequestOptions = {},
): Promise<TestPointRevision> {
  return request<TestPointRevision>(
    `/library/testpoints/${encodeURIComponent(testpointId)}/revisions/${revisionVer}`,
    {
      ...options,
      method: 'PUT',
      body: input,
    },
  )
}

export function saveImplementation(
  testpointId: string,
  revisionVer: number,
  input: SaveImplementationInput,
  options: RequestOptions = {},
): Promise<TestPointRevision> {
  return request<TestPointRevision>(
    `/library/testpoints/${encodeURIComponent(testpointId)}/revisions/${revisionVer}/implementation`,
    { ...options, method: 'PUT', body: input },
  )
}

export function getImplementationFiles(
  testpointId: string,
  revisionVer: number,
  options: RequestOptions = {},
): Promise<Record<string, string>> {
  return request<Record<string, string>>(
    `/library/testpoints/${encodeURIComponent(testpointId)}/revisions/${revisionVer}/files`,
    { ...options, method: 'GET' },
  )
}

export function freezeRevision(
  testpointId: string,
  revisionVer: number,
  options: RequestOptions = {},
): Promise<TestPointRevision> {
  return request<TestPointRevision>(
    `/library/testpoints/${encodeURIComponent(testpointId)}/revisions/${revisionVer}/freeze`,
    { ...options, method: 'POST' },
  )
}

export function trialRevision(
  testpointId: string,
  revisionVer: number,
  options: RequestOptions = {},
  envId?: string,
): Promise<RevisionTrialResult> {
  return request<RevisionTrialResult>(
    `/library/testpoints/${encodeURIComponent(testpointId)}/revisions/${revisionVer}/trial`,
    {
      ...options,
      method: 'POST',
      ...(envId ? { body: { env_id: envId } } : {}),
    },
  )
}

export async function getRevisionHistory(
  testpointId: string,
  latestRevisionVer: number,
  options: RequestOptions = {},
): Promise<TestPointRevision[]> {
  const revisions = await listTestPointRevisions(testpointId, options)
  return revisions.filter((revision) => revision.revision_ver <= latestRevisionVer)
}
