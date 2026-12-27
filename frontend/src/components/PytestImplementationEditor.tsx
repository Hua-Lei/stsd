import { useId, useState } from 'react'
import { Alert, App, Button, Form, Input, InputNumber, Modal, Select, Tooltip } from 'antd'
import { copyText } from '../utils/browser'
import {
  CopyOutlined,
  FileTextOutlined,
  PlusOutlined,
  DeleteOutlined,
  LockOutlined,
  RightOutlined,
} from '@ant-design/icons'
import CodeMirror, { EditorView } from '@uiw/react-codemirror'
import { python } from '@codemirror/lang-python'
import type { ImplementationDraft, ImplementationKind } from '../features/library/types'
import {
  createK6Draft,
  createPytestDraft,
  validImplementationPath,
} from '../features/library/implementation'

const editorTheme = EditorView.theme({
  '&': { backgroundColor: '#fbfcff', color: '#263752' },
  '.cm-scroller': { fontFamily: 'Consolas, "SFMono-Regular", monospace', lineHeight: '1.8' },
  '.cm-content': { padding: '16px 0', caretColor: '#315fc4' },
  '.cm-line': { padding: '0 18px 0 10px' },
  '.cm-gutters': {
    backgroundColor: '#f0f4fb',
    borderRight: '1px solid #e4eaf4',
    color: '#96a2b8',
  },
  '.cm-gutterElement': { padding: '0 10px' },
  '.cm-activeLine, .cm-activeLineGutter': { backgroundColor: '#eaf0ff80' },
  '&.cm-focused': { outline: 'none' },
})

const pythonExtensions = [python(), editorTheme]
const plainExtensions = [editorTheme]

export default function PytestImplementationEditor({
  value,
  onChange,
  readOnly,
}: {
  value: string
  onChange: (text: string) => void
  readOnly: boolean
}) {
  const { message } = App.useApp()
  const draft = JSON.parse(value) as ImplementationDraft
  const isK6 = draft.kind === 'k6'
  const paths = Object.keys(draft.files)
  const [selected, setSelected] = useState(draft.runtime_spec.main_file)
  const [adding, setAdding] = useState(false)
  const [fileName, setFileName] = useState('')
  const [fileError, setFileError] = useState('')
  const [configurationOpen, setConfigurationOpen] = useState(false)
  const configurationId = useId()
  const active = paths.includes(selected) ? selected : paths[0]
  const content = draft.files[active] ?? ''
  const configurationSummary = isK6
    ? `k6 ${draft.requirements.k6_version || '0.54'} · 入口 ${draft.runtime_spec.main_file}${draft.runtime_spec.vus ? ` · ${draft.runtime_spec.vus} VUs` : ''}${draft.runtime_spec.duration ? ` · ${draft.runtime_spec.duration}` : ''}`
    : `Python ${draft.requirements.python_version || '未设置'} · 入口 ${draft.runtime_spec.main_file} · ${draft.requirements.pip.filter((item) => item.trim()).length} 项依赖`

  async function copyCode() {
    const ok = await copyText(content)
    if (ok) {
      void message.success('代码已复制')
    } else {
      void message.error('复制失败，请在编辑器中全选复制。')
    }
  }
  function change(next: ImplementationDraft) {
    onChange(JSON.stringify(next, null, 2))
  }
  function switchPlatform(nextKind: ImplementationKind) {
    if (nextKind === draft.kind || readOnly) return
    const nextDraft = nextKind === 'k6' ? createK6Draft() : createPytestDraft()
    setSelected(nextDraft.runtime_spec.main_file)
    change(nextDraft)
  }
  function addFile() {
    const path = fileName.trim()
    if (!validImplementationPath(path) || Object.hasOwn(draft.files, path)) {
      setFileError(
        `请填写不重复的相对路径，例如 ${isK6 ? 'helpers.js' : 'helpers.py'}；不能包含 .. 或反斜杠。`,
      )
      return
    }
    change({ ...draft, files: { ...draft.files, [path]: '' } })
    setSelected(path)
    setAdding(false)
  }
  return (
    <div className="backend-pytest-editor">
      <section className="backend-pytest-configuration">
        <button
          type="button"
          className="backend-pytest-configuration-toggle"
          aria-label="测试执行配置"
          aria-expanded={configurationOpen}
          aria-controls={configurationId}
          onClick={() => setConfigurationOpen((open) => !open)}
        >
          <RightOutlined aria-hidden="true" />
          <strong>执行配置</strong>
          <span className="backend-pytest-configuration-summary" title={configurationSummary}>
            {configurationSummary}
          </span>
        </button>
        <div
          id={configurationId}
          className={`overview-collapse backend-pytest-configuration-collapse ${configurationOpen ? '' : 'is-collapsed'}`}
          aria-hidden={!configurationOpen}
          inert={!configurationOpen}
        >
          <div className="overview-collapse-inner">
            <Form
              className="backend-pytest-configuration-form"
              layout="vertical"
              disabled={readOnly}
            >
              <div className="backend-pytest-settings">
                <Form.Item label="执行引擎">
                  <Select<ImplementationKind>
                    aria-label="执行引擎"
                    value={draft.kind}
                    options={[
                      { value: 'pytest', label: 'pytest（功能 / 接口测试）' },
                      { value: 'k6', label: 'k6（性能 / 压力测试）' },
                    ]}
                    onChange={switchPlatform}
                  />
                </Form.Item>
                <Form.Item label={isK6 ? 'k6 入口脚本' : 'pytest 入口文件'}>
                  <Select
                    aria-label={isK6 ? 'k6 入口脚本' : 'pytest 入口文件'}
                    value={draft.runtime_spec.main_file}
                    options={paths.map((path) => ({ value: path, label: path }))}
                    onChange={(path) =>
                      change({
                        ...draft,
                        runtime_spec: { ...draft.runtime_spec, main_file: path },
                      } as ImplementationDraft)
                    }
                  />
                </Form.Item>
              </div>
              {isK6 ? (
                <div className="backend-pytest-settings">
                  <Form.Item label="k6 版本">
                    <Input
                      aria-label="k6 版本"
                      value={draft.requirements.k6_version}
                      placeholder="0.54"
                      onChange={(e) =>
                        change({
                          ...draft,
                          requirements: { k6_version: e.target.value },
                        })
                      }
                    />
                  </Form.Item>
                  <Form.Item label="并发数 (VUs，可选)">
                    <InputNumber
                      aria-label="并发数 VUs"
                      min={1}
                      max={1000}
                      style={{ width: '100%' }}
                      value={draft.runtime_spec.vus ?? null}
                      placeholder="留空使用脚本内 options"
                      onChange={(val) =>
                        change({
                          ...draft,
                          runtime_spec: {
                            ...draft.runtime_spec,
                            vus: typeof val === 'number' ? val : null,
                          },
                        })
                      }
                    />
                  </Form.Item>
                  <Form.Item label="持续时间 (duration，可选)">
                    <Input
                      aria-label="持续时间"
                      value={draft.runtime_spec.duration ?? ''}
                      placeholder="如 10s、30s、1m"
                      onChange={(e) =>
                        change({
                          ...draft,
                          runtime_spec: {
                            ...draft.runtime_spec,
                            duration: e.target.value || null,
                          },
                        })
                      }
                    />
                  </Form.Item>
                  <Form.Item label="迭代次数 (iterations，可选)">
                    <InputNumber
                      aria-label="迭代次数"
                      min={1}
                      style={{ width: '100%' }}
                      value={draft.runtime_spec.iterations ?? null}
                      placeholder="留空按 duration 执行"
                      onChange={(val) =>
                        change({
                          ...draft,
                          runtime_spec: {
                            ...draft.runtime_spec,
                            iterations: typeof val === 'number' ? val : null,
                          },
                        })
                      }
                    />
                  </Form.Item>
                </div>
              ) : (
                <>
                  <Form.Item label="Python 版本">
                    <Input
                      aria-label="Python 版本"
                      value={draft.requirements.python_version}
                      onChange={(e) =>
                        change({
                          ...draft,
                          requirements: {
                            ...draft.requirements,
                            python_version: e.target.value,
                          },
                        })
                      }
                    />
                  </Form.Item>
                  <Form.Item label="pip 依赖（每行一个）">
                    <Input.TextArea
                      aria-label="pip 依赖"
                      rows={2}
                      value={draft.requirements.pip.join('\n')}
                      onChange={(e) =>
                        change({
                          ...draft,
                          requirements: {
                            ...draft.requirements,
                            pip: e.target.value.split('\n'),
                          },
                        })
                      }
                    />
                  </Form.Item>
                </>
              )}
            </Form>
          </div>
        </div>
      </section>
      <div className="backend-code-card">
        <div className="backend-file-toolbar">
          <FileTextOutlined className="backend-file-icon" aria-hidden="true" />
          <Select
            aria-label="当前实现文件"
            value={active}
            options={paths.map((path) => ({ value: path, label: path }))}
            onChange={setSelected}
          />
          <Button
            icon={<PlusOutlined aria-hidden="true" />}
            disabled={readOnly}
            onClick={() => {
              setFileName('')
              setFileError('')
              setAdding(true)
            }}
          >
            添加文件
          </Button>
          <Tooltip title="移除当前文件">
            <Button
              danger
              type="text"
              aria-label="移除当前文件"
              icon={<DeleteOutlined aria-hidden="true" />}
              disabled={readOnly || paths.length < 2 || active === draft.runtime_spec.main_file}
              onClick={() => {
                const files = { ...draft.files }
                delete files[active]
                change({ ...draft, files })
                setSelected(draft.runtime_spec.main_file)
              }}
            />
          </Tooltip>
          <Button
            aria-label="复制代码"
            type="text"
            icon={<CopyOutlined aria-hidden="true" />}
            onClick={() => void copyCode()}
          >
            复制代码
          </Button>
        </div>
        <div className="backend-implementation-editor">
          <CodeMirror
            key={`${draft.kind}:${active}`}
            value={draft.files[active] ?? ''}
            extensions={isK6 ? plainExtensions : pythonExtensions}
            height="100%"
            readOnly={readOnly}
            editable={!readOnly}
            aria-label={isK6 ? 'k6 脚本编辑器' : 'pytest 文件编辑器'}
            onChange={(nextContent) =>
              change({ ...draft, files: { ...draft.files, [active]: nextContent } })
            }
            basicSetup={{ lineNumbers: true, foldGutter: true, highlightActiveLine: !readOnly }}
          />
        </div>
        <div className="backend-code-statusbar">
          <span>
            {isK6 ? 'JavaScript (k6)' : 'Python'} <i /> UTF-8
          </span>
          <span>
            {content.split('\n').length} 行
            {readOnly && (
              <>
                {' '}
                · <LockOutlined aria-hidden="true" /> 只读
              </>
            )}
          </span>
        </div>
      </div>
      <Modal
        title="添加实现文件"
        open={adding}
        onCancel={() => setAdding(false)}
        onOk={addFile}
        okText="添加文件"
        cancelText="取消"
      >
        {fileError && <Alert type="error" title={fileError} />}
        <Input
          aria-label="新文件路径"
          value={fileName}
          onChange={(e) => setFileName(e.target.value)}
          placeholder={isK6 ? 'helpers.js' : 'helpers.py'}
        />
      </Modal>
    </div>
  )
}
