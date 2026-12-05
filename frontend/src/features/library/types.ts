/** 用例库后端读接口的响应类型，本地演示数据类型位于 src/types/library.ts。 */
export type TestPointStatus = 'frozen' | 'draft'

export interface SectionTreeNode {
  node_type: 'section'
  node_id: string
  project_id: string
  parent_id: string | null
  name: string
  created_at: string
}

export interface TestPointTreeNode extends Omit<SectionTreeNode, 'node_type'> {
  node_type: 'testpoint'
  latest_revision_ver: number
  latest_revision_status: TestPointStatus
  latest_frozen_revision_ver: number | null
}

export type LibraryTreeNode = SectionTreeNode | TestPointTreeNode

export interface TestPointRevision {
  testpoint_id: string
  project_id: string
  revision_ver: number
  name: string
  description: string
  implementation: unknown
  proj_ver: string
  status: TestPointStatus
  testpoint_deleted: boolean
  created_at: string
  created_by: string
}
