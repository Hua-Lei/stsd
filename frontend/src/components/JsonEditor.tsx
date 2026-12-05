import CodeMirror from '@uiw/react-codemirror'
import { json, jsonParseLinter } from '@codemirror/lang-json'
import { linter, lintGutter } from '@codemirror/lint'

const extensions = [json(), linter(jsonParseLinter()), lintGutter()]
export default function JsonEditor({
  value,
  onChange,
  readOnly,
}: {
  value: string
  onChange: (text: string) => void
  readOnly: boolean
}) {
  return (
    <CodeMirror
      value={value}
      height="100%"
      extensions={extensions}
      readOnly={readOnly}
      editable={!readOnly}
      onChange={onChange}
      aria-label="用例 JSON 编辑器"
      basicSetup={{
        lineNumbers: true,
        foldGutter: true,
        highlightActiveLine: !readOnly,
        autocompletion: true,
      }}
    />
  )
}
