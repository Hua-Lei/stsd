import type { JsonObject } from '../../types/library'
import type { VersionDocument, VersionDocumentKind } from '../../types/platform'

/** 与后端 `REQUIREMENTS_MAX_CHARS` 对齐：单份需求文档的提交字数上限。 */
export const REQUIREMENTS_MAX_CHARS = 20_000

export const documentKindNames: Record<VersionDocumentKind, string> = {
  requirements: '需求文档',
  openapi: '接口文档',
}

export function parseOpenapiText(text: string): JsonObject {
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    throw new Error('接口文档不是有效的 JSON')
  }
  if (
    !parsed ||
    typeof parsed !== 'object' ||
    Array.isArray(parsed) ||
    !('paths' in parsed) ||
    typeof parsed.paths !== 'object' ||
    !parsed.paths ||
    Array.isArray(parsed.paths)
  ) {
    throw new Error('需要包含 paths 对象的 OpenAPI 文档')
  }
  return parsed as JsonObject
}

export function documentCharCount(document: VersionDocument): number {
  return document.text.length
}
