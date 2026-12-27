import type {
  ImplementationDraft,
  K6ImplementationDraft,
  PytestImplementationDraft,
  SaveImplementationInput,
  TestImplementation,
} from './types'

const K6_VERSION_RE = /^(?:\d+\.\d+(?:\.\d+)?|latest|\*)$/
const K6_DURATION_RE = /^(?:\d+(?:ms|s|m|h))+$/

export function createPytestDraft(): PytestImplementationDraft {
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

export function createK6Draft(): K6ImplementationDraft {
  return {
    kind: 'k6',
    requirements: { k6_version: '0.54' },
    runtime_spec: { main_file: 'load_test.js', vus: 10, duration: '10s' },
    inputs: ['base_url'],
    files: {
      'load_test.js': [
        "import http from 'k6/http';",
        "import { check, sleep } from 'k6';",
        '',
        'export const options = {',
        '  thresholds: {',
        "    http_req_failed: ['rate<0.01'],",
        "    http_req_duration: ['p(95)<500'],",
        '  },',
        '};',
        '',
        'export default function () {',
        "  const baseUrl = (__ENV.STSD_BASE_URL || '').replace(/\\/+$/, '');",
        '  const res = http.get(`${baseUrl}/api/health`);',
        '  check(res, {',
        "    'status is 200': (r) => r.status === 200,",
        '  });',
        '  sleep(0.2);',
        '}',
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
    if (
      !value ||
      !value.files ||
      typeof value.files !== 'object' ||
      Array.isArray(value.files) ||
      !Object.values(value.files).every((item) => typeof item === 'string') ||
      typeof value.runtime_spec?.main_file !== 'string' ||
      !Array.isArray(value.inputs)
    ) {
      return false
    }
    if (value.kind === 'pytest') {
      return (
        typeof value.requirements?.python_version === 'string' &&
        Array.isArray(value.requirements?.pip)
      )
    }
    if (value.kind === 'k6') {
      return typeof value.requirements?.k6_version === 'string'
    }
    return false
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
    (draft.kind !== 'pytest' && draft.kind !== 'k6') ||
    !draft.files ||
    typeof draft.files !== 'object' ||
    Array.isArray(draft.files)
  )
    throw new Error('实现需要 kind 为 pytest 或 k6，并提供 files 文件内容。')
  const paths = Object.keys(draft.files).sort()
  if (!paths.length) throw new Error('请至少提供一个实现文件。')
  if (!draft.runtime_spec || !Object.hasOwn(draft.files, draft.runtime_spec.main_file))
    throw new Error('入口文件必须属于当前实现文件。')
  if (!Array.isArray(draft.inputs) || !draft.inputs.length)
    throw new Error('请至少声明一个执行时需要填入的绑定名。')
  if (
    draft.inputs.some((name) => typeof name !== 'string' || !/^[A-Za-z][A-Za-z0-9_]*$/.test(name))
  )
    throw new Error('绑定名只能包含字母、数字和下划线，且以字母开头。')
  if (new Set(draft.inputs).size !== draft.inputs.length) throw new Error('绑定名不能重复。')

  if (draft.kind === 'pytest') {
    if (!/^\d+\.\d+(?:\.\d+)?$/.test(draft.requirements?.python_version ?? ''))
      throw new Error('Python 版本请填写为 3.14 或 3.14.10。')
    if (
      !Array.isArray(draft.requirements.pip) ||
      draft.requirements.pip.some(
        (line) => typeof line !== 'string' || /[\r\n]/.test(line) || line.trim().startsWith('-'),
      )
    )
      throw new Error('pip 依赖每行填写一个包，不能以 - 开头。')
  } else {
    const version = (draft.requirements?.k6_version ?? '').trim()
    if (!K6_VERSION_RE.test(version))
      throw new Error('k6 版本请填写如 0.54、latest 或 *。')
    const { vus, duration, iterations } = draft.runtime_spec
    if (vus != null && (!Number.isInteger(vus) || vus < 1))
      throw new Error('并发数（VUs）必须是正整数。')
    if (duration != null && duration !== '' && !K6_DURATION_RE.test(duration.trim()))
      throw new Error('持续时间格式如 10s、1m30s 或 500ms。')
    if (iterations != null && (!Number.isInteger(iterations) || iterations < 1))
      throw new Error('迭代次数（iterations）必须是正整数。')
  }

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

  if (draft.kind === 'k6') {
    const runtimeSpec: K6ImplementationDraft['runtime_spec'] = {
      main_file: draft.runtime_spec.main_file,
    }
    if (draft.runtime_spec.vus != null) runtimeSpec.vus = draft.runtime_spec.vus
    if (draft.runtime_spec.duration && draft.runtime_spec.duration.trim()) {
      runtimeSpec.duration = draft.runtime_spec.duration.trim()
    }
    if (draft.runtime_spec.iterations != null) {
      runtimeSpec.iterations = draft.runtime_spec.iterations
    }
    return {
      implementation: {
        kind: 'k6',
        requirements: { k6_version: draft.requirements.k6_version.trim() },
        runtime_spec: runtimeSpec,
        inputs: draft.inputs,
        source: { files: sourceFiles },
      },
      files,
    }
  }

  return {
    implementation: {
      kind: 'pytest',
      requirements: draft.requirements,
      runtime_spec: draft.runtime_spec,
      inputs: draft.inputs,
      source: { files: sourceFiles },
    },
    files,
  }
}
