import { request, type RequestOptions } from '../../api/http'

export type LLMProtocol = 'openai' | 'anthropic'

export interface LLMConfigView {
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
}

export function getLLMConfig(options: RequestOptions = {}): Promise<LLMConfigView> {
  return request<LLMConfigView>('/llm/config', { ...options, method: 'GET' })
}

export function updateLLMConfig(
  input: UpdateLLMConfigInput,
  options: RequestOptions = {},
): Promise<LLMConfigView> {
  return request<LLMConfigView>('/llm/config', {
    ...options,
    method: 'PUT',
    body: input,
  })
}
