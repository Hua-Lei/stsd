export class ApiError extends Error {
  constructor(message, { status = 0, code = 'HTTP_ERROR', cause } = {}) {
    super(message, { cause })
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

/**
 * 发送以 /api 为前缀的 JSON 请求，path 从 /projects 等业务路径开始。
 * 调用者通过 actorId 为需要记录操作者的请求添加标识；接口错误与网络故障
 * 统一转成 ApiError。主动取消仍抛出 AbortError，便于页面忽略取消结果。
 */
export async function request(path, { body, actorId, headers, ...options } = {}) {
  const requestHeaders = new Headers(headers)
  if (body !== undefined) requestHeaders.set('Content-Type', 'application/json')
  if (actorId) requestHeaders.set('X-Actor-Id', actorId)
  const requestBody = body === undefined ? undefined : JSON.stringify(body)

  let response
  let content
  try {
    response = await fetch(`/api${path}`, { ...options, headers: requestHeaders, body: requestBody })
    content = await response.text()
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError('无法连接后端服务，请检查服务是否启动。', { code: 'NETWORK_ERROR', cause: error })
  }

  let data = null
  if (content) {
    try {
      data = JSON.parse(content)
    } catch (error) {
      if (response.ok) {
        throw new ApiError('接口没有返回有效的 JSON 数据。', { status: response.status, code: 'INVALID_JSON', cause: error })
      }
    }
  }

  if (!response.ok) {
    throw new ApiError(data?.error?.message || `请求失败（HTTP ${response.status}）`, {
      status: response.status,
      code: data?.error?.code || `HTTP_${response.status}`,
    })
  }
  return data
}
