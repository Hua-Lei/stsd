/** 前端展示模型与后端读接口的 TypeScript 类型。 */

export type TestPointStatus = 'frozen' | 'draft'
export type RevisionStatus = TestPointStatus | null

export interface ProjectVersion {
  value: string
  label: string
}

export interface Project {
  id: string
  name: string
  initial: string
  versions: ProjectVersion[]
}

export interface CaseNode {
  id: string
  name: string
  children?: CaseNode[]
}

export interface Revision {
  version: string
  status: RevisionStatus
  date: string
  summary: string
}

export type TestPointJson = Record<string, unknown>

export interface TestPoint {
  status: TestPointStatus | null
  description: string
  json: TestPointJson
  revisions: Revision[]
}

export type TestPointMap = Record<string, TestPoint>

export interface LibraryPreview {
  project: Project
  initialExpandedIds: string[]
  tree: CaseNode[]
  testPoints: TestPointMap
}

export type SelectionMode = 'all' | 'frozen' | 'draft' | 'clear'
export type CaseAction = 'Try Run' | 'Add to Task' | 'Freeze' | 'Revise'

/** 用例库 get_section_tree 的节点读模型。 */
export interface SectionTreeNode {
  node_type: 'section'
  node_id: string
  project_id: string
  parent_id: string | null
  name: string
  created_at: string
}

export interface TestPointTreeNode
  extends Omit<SectionTreeNode, 'node_type'> {
  node_type: 'testpoint'
  latest_revision_ver: number
  latest_revision_status: TestPointStatus
  latest_frozen_revision_ver: number | null
}

export type LibraryTreeNode = SectionTreeNode | TestPointTreeNode

/** 用例库 get_testpoint_detail 的读模型，implementation 由声明契约决定。 */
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
