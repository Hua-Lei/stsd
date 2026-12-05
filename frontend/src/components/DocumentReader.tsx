import { useRef, useState } from 'react'
import { Empty } from 'antd'
export default function DocumentReader({ text }: { text: string }) {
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
