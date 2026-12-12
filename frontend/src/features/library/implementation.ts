import type { ImplementationDraft, SaveImplementationInput, TestImplementation } from './types'

export function createPytestDraft(): ImplementationDraft {
  return {
    kind: 'pytest',
    requirements: { python_version: '3.14', pip: ['pytest'] },
    runtime_spec: { main_file: 'test_api.py' },
    inputs: ['base_url'],
    files: {
      'test_api.py': [
        'import os',
        'from urllib.error import HTTPError',
        'from urllib.request import urlopen',
        '',
        '',
        'def test_api():',
        '    base_url = os.environ["STSD_BASE_URL"].rstrip("/")',
        '    # 修改路径和预期状态码，匹配实际被测接口。',
        '    try:',
        '        with urlopen(f"{base_url}/api/example", timeout=10) as response:',
        '            status = response.status',
        '    except HTTPError as response:',
        '        status = response.code',
        '    assert status == 200',
        '',
      ].join('\n'),
    },
  }
}

export function validImplementationPath(path: string): boolean {
  return (
    !!path &&
    !path.startsWith('/') &&
    !/^[a-z]:/i.test(path) &&
    !path.includes('\\') &&
    !path.includes('\0') &&
    path.split('/').every((part) => part !== '' && part !== '.' && part !== '..')
  )
}

export function isPytestDraftText(text: string): boolean {
  try {
    const value = JSON.parse(text)
    return (
      value?.kind === 'pytest' &&
      !!value.files &&
      typeof value.files === 'object' &&
      !Array.isArray(value.files) &&
      Object.values(value.files).every((item) => typeof item === 'string') &&
      typeof value.requirements?.python_version === 'string' &&
      Array.isArray(value.requirements?.pip) &&
      typeof value.runtime_spec?.main_file === 'string' &&
      Array.isArray(value.inputs)
    )
  } catch {
    return false
  }
}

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
  if (!/^\d+\.\d+(?:\.\d+)?$/.test(draft.requirements?.python_version ?? ''))
    throw new Error('Python 版本请填写为 3.14 或 3.14.10。')
  if (
    !Array.isArray(draft.requirements.pip) ||
    draft.requirements.pip.some(
      (line) => typeof line !== 'string' || /[\r\n]/.test(line) || line.trim().startsWith('-'),
    )
  )
    throw new Error('pip 依赖每行填写一个包，不能以 - 开头。')
  if (!draft.runtime_spec || !Object.hasOwn(draft.files, draft.runtime_spec.main_file))
    throw new Error('入口文件必须属于当前实现文件。')
  if (!Array.isArray(draft.inputs) || !draft.inputs.length)
    throw new Error('请至少声明一个执行时需要填入的绑定名。')
  if (
    draft.inputs.some((name) => typeof name !== 'string' || !/^[A-Za-z][A-Za-z0-9_]*$/.test(name))
  )
    throw new Error('绑定名只能包含字母、数字和下划线，且以字母开头。')
  if (new Set(draft.inputs).size !== draft.inputs.length) throw new Error('绑定名不能重复。')
  const files: Record<string, string> = {}
  const sourceFiles = []
  for (const path of paths) {
    if (!validImplementationPath(path)) throw new Error(`文件路径 ${path} 必须是安全的相对路径。`)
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
