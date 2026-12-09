import { request, type RequestOptions } from '../../api/http'

export type LLMProtocol = 'openai' | 'anthropic'

export interface LLMConfigView {
  project_id: string
  protocol: LLMProtocol
  model: string
  base_url: string | null
  api_key_set: boolean
  api_key_hint: string | null
  max_tokens: number
  timeout: number
}

export interface UpdateLLMConfigInput {
  protocol: LLMProtocol
  model: string
  base_url: string | null
  /** 省略表示保留已保存的密钥；空字符串表示清除。 */
  api_key?: string
  max_tokens?: number
  timeout?: number
}

function configPath(projectId: string): string {
  return `/projects/${encodeURIComponent(projectId)}/llm/config`
}

export function getLLMConfig(
  projectId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<LLMConfigView> {
  return request<LLMConfigView>(configPath(projectId), {
    ...options,
    method: 'GET',
    actorId,
  })
}

export function updateLLMConfig(
  projectId: string,
  input: UpdateLLMConfigInput,
  actorId: string,
  options: RequestOptions = {},
): Promise<LLMConfigView> {
  return request<LLMConfigView>(configPath(projectId), {
    ...options,
    method: 'PUT',
    actorId,
    body: input,
  })
}
