import { getAccessToken, handleUnauthorized } from '../features/access/session'

export interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown
  /** 身份由 Authorization 令牌决定；仅为兼容既有调用点保留。 */
  actorId?: string
}
export class ApiError extends Error {
  status: number
  code: string
  constructor(
    message: string,
    {
      status = 0,
      code = 'HTTP_ERROR',
      cause,
    }: { status?: number; code?: string; cause?: unknown } = {},
  ) {
    super(message, { cause })
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}
export async function request<T = unknown>(
  path: string,
  { body, actorId, headers, ...options }: RequestOptions = {},
): Promise<T> {
  const requestHeaders = new Headers(headers)
  if (body !== undefined) requestHeaders.set('Content-Type', 'application/json')
  void actorId
  const token = getAccessToken()
  if (token) requestHeaders.set('Authorization', `Bearer ${token}`)
  let response: Response, content: string
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      headers: requestHeaders,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    content = await response.text()
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') throw error
    throw new ApiError('无法连接后端服务，请检查服务是否启动。', {
      code: 'NETWORK_ERROR',
      cause: error,
    })
  }
  let data: unknown = null
  if (content) {
    try {
      data = JSON.parse(content)
    } catch (error) {
      if (response.ok)
        throw new ApiError('接口没有返回有效的 JSON 数据。', {
          status: response.status,
          code: 'INVALID_JSON',
          cause: error,
        })
    }
  }
  if (!response.ok) {
    const detail =
      data && typeof data === 'object' && 'error' in data
        ? (data as { error?: { message?: string; code?: string } }).error
        : undefined
    if (response.status === 401 && detail?.code !== 'INVALID_CREDENTIALS') handleUnauthorized()
    throw new ApiError(detail?.message || `请求失败（HTTP ${response.status}）`, {
      status: response.status,
      code: detail?.code || `HTTP_${response.status}`,
    })
  }
  return data as T
}
