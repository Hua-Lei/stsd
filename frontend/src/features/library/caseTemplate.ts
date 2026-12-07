/** 前端拟议的测试规则 JSON；字段和断言语义待与后端解析脚本共同确认。 */
export interface CaseJsonDraft {
  schema_version: '0.1'
  request: {
    method: string
    path: string
    headers: Record<string, string>
    query: Record<string, unknown>
    body: unknown
    timeout_ms: number
  }
  assertions: {
    type: string
    operator: string
    expected: unknown
    path?: string
  }[]
}

export function createCaseJsonTemplate(): CaseJsonDraft {
  return {
    schema_version: '0.1',
    request: {
      method: 'GET',
      path: '/api/example',
      headers: {},
      query: {},
      body: null,
      timeout_ms: 10000,
    },
    assertions: [{ type: 'status_code', operator: 'equals', expected: 200 }],
  }
}

export function parseCaseJson(text: string): CaseJsonDraft {
  let value: unknown
  try {
    value = JSON.parse(text)
  } catch {
    throw new Error('JSON 格式不正确，请修正后保存到本机。')
  }
  if (
    !value ||
    typeof value !== 'object' ||
    !('schema_version' in value) ||
    value.schema_version !== '0.1' ||
    !('request' in value) ||
    !value.request ||
    typeof value.request !== 'object' ||
    !('assertions' in value) ||
    !Array.isArray(value.assertions)
  )
    throw new Error('请使用包含 schema_version、request、assertions 的暂定测试 JSON 格式。')
  return value as CaseJsonDraft
}

export function isLegacyImplementationText(text: string): boolean {
  try {
    const value: unknown = JSON.parse(text)
    return !!value && typeof value === 'object' && 'kind' in value && value.kind === 'pytest'
  } catch {
    return false
  }
}
