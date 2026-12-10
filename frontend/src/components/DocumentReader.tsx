import { useRef, useState } from 'react'
import { Empty } from 'antd'
import { FileTextOutlined } from '@ant-design/icons'
export interface DocumentEntry {
  id: string
  name: string
}
interface Props {
  text: string
  /** 传入时侧边栏展示文档列表；不传时展示当前文档的目录。 */
  documents?: DocumentEntry[]
  activeDocumentId?: string
  onSelectDocument?: (id: string) => void
}
export default function DocumentReader({
  text,
  documents,
  activeDocumentId,
  onSelectDocument,
}: Props) {
  const root = useRef<HTMLDivElement>(null),
    [active, setActive] = useState(0)
  const sections = text
    .split(/(?=^#{1,3} )/m)
    .filter((s) => s.trim())
    .map((body, index) => ({
      body,
      title: body.match(/^#{1,3} (.+)/)?.[1] ?? '文档正文',
      level: body.match(/^(#{1,3}) /)?.[1].length ?? 1,
      id: index,
    }))
  if (!text.trim())
    return <Empty description="这个版本还没有文档" image={Empty.PRESENTED_IMAGE_SIMPLE} />
  return (
    <div className="document-reader">
      {documents ? (
        <nav className="document-outline document-list" aria-label="版本文档列表">
          {documents.length ? (
            documents.map((doc) => (
              <button
                key={doc.id}
                type="button"
                className={activeDocumentId === doc.id ? 'active' : ''}
                onClick={() => onSelectDocument?.(doc.id)}
              >
                <FileTextOutlined aria-hidden="true" />
                <span>{doc.name}</span>
              </button>
            ))
          ) : (
            <span className="document-list-empty muted">暂无文档</span>
          )}
        </nav>
      ) : (
        <nav className="document-outline" aria-label="文档目录">
          {sections.map((s) => (
            <button
              key={s.id}
              className={active === s.id ? 'active' : ''}
              style={{ paddingLeft: 12 + Math.max(0, s.level - 1) * 10 }}
              onClick={() => {
                setActive(s.id)
                root.current
                  ?.querySelector(`[data-section="${s.id}"]`)
                  ?.scrollIntoView({ behavior: 'smooth', block: 'start' })
              }}
            >
              {s.title}
            </button>
          ))}
        </nav>
      )}
      <div
        className="document-body"
        ref={root}
        onScroll={() => {
          if (!root.current) return
          const top = root.current.getBoundingClientRect().top
          const nodes = [...root.current.querySelectorAll<HTMLElement>('[data-section]')]
          const current = nodes.filter((el) => el.getBoundingClientRect().top - top < 100).at(-1)
          if (current) setActive(Number(current.dataset.section))
        }}
      >
        {sections.map((s) => (
          <section key={s.id} data-section={s.id}>
            {s.body.split('\n').map((line, i) =>
              line.startsWith('### ') ? (
                <h4 key={i}>{line.slice(4)}</h4>
              ) : line.startsWith('## ') ? (
                <h3 key={i}>{line.slice(3)}</h3>
              ) : line.startsWith('# ') ? (
                <h2 key={i}>{line.slice(2)}</h2>
              ) : line.startsWith('- ') ? (
                <p className="document-bullet" key={i}>
                  • {line.slice(2)}
                </p>
              ) : line.trim() ? (
                <p key={i}>{line}</p>
              ) : null,
            )}
          </section>
        ))}
      </div>
    </div>
  )
}
