import { request } from '../../api/http'

// 真实接口入口保留独立；当前工作台的数据与操作由本地演示模型提供。
export function getSectionTree(
  projectId: string,
  sectionId: string | null = null,
  options: RequestInit = {},
) {
  const query = sectionId === null ? '' : `?${new URLSearchParams({ section_id: sectionId })}`
  return request(`/projects/${encodeURIComponent(projectId)}/library/tree${query}`, {
    ...options,
    method: 'GET',
  })
}
export function getLatestTestPointRevision(testpointId: string, options: RequestInit = {}) {
  return request(`/library/testpoints/${encodeURIComponent(testpointId)}/revisions/latest`, {
    ...options,
    method: 'GET',
  })
}
