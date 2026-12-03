import preview from '../../mock/library.json'
import { request } from '../../api/http.js'

/**
 * 当前页面通过这个入口取得原型数据；项目信息和初始展开状态也暂存在原型中。
 * 返回独立副本，避免页面修改导入的数据。这个展示模型不是后端响应契约。
 */
export function getLibraryPreview() {
  return structuredClone(preview)
}

/** 读取后端指定目录的一层节点，返回值保持后端契约；当前演示页面尚未调用。 */
export function getSectionTree(projectId, sectionId = null, options = {}) {
  const query = sectionId === null ? '' : `?${new URLSearchParams({ section_id: sectionId })}`
  return request(`/projects/${encodeURIComponent(projectId)}/library/tree${query}`, { ...options, method: 'GET' })
}

/** 读取后端的最新测试点修订；当前演示页面尚未调用。 */
export function getLatestTestPointRevision(testpointId, options = {}) {
  return request(`/library/testpoints/${encodeURIComponent(testpointId)}/revisions/latest`, { ...options, method: 'GET' })
}
