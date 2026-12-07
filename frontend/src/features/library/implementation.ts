import type { ImplementationDraft, SaveImplementationInput, TestImplementation } from './types'

export function implementationText(
  implementation: TestImplementation,
  files: Record<string, string>,
): string {
  return JSON.stringify(
    {
      kind: implementation.kind,
      requirements: implementation.requirements,
      runtime_spec: implementation.runtime_spec,
      inputs: implementation.inputs,
      files,
    },
    null,
    2,
  )
}

/** 编辑器使用可读文件内容；提交时补齐后端要求的文件哈希。 */
export async function prepareImplementation(text: string): Promise<SaveImplementationInput> {
  let draft: ImplementationDraft
  try {
    draft = JSON.parse(text) as ImplementationDraft
  } catch {
    throw new Error('JSON 格式不正确，请修正后保存。')
  }
  if (
    !draft ||
    draft.kind !== 'pytest' ||
    !draft.files ||
    typeof draft.files !== 'object' ||
    Array.isArray(draft.files)
  )
    throw new Error('实现需要 kind 为 pytest，并提供 files 文件内容。')
  const paths = Object.keys(draft.files).sort()
  if (!paths.length) throw new Error('请至少提供一个实现文件。')
  const files: Record<string, string> = {}
  const sourceFiles = []
  for (const path of paths) {
    const content = draft.files[path]
    if (typeof content !== 'string') throw new Error(`文件 ${path} 的内容必须是字符串。`)
    files[path] = content
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(content))
    const hex = Array.from(new Uint8Array(digest), (byte) =>
      byte.toString(16).padStart(2, '0'),
    ).join('')
    sourceFiles.push({ path, content_hash: `sha256:${hex}` })
  }
  return {
    implementation: {
      kind: draft.kind,
      requirements: draft.requirements,
      runtime_spec: draft.runtime_spec,
      inputs: draft.inputs,
      source: { files: sourceFiles },
    },
    files,
  }
}
