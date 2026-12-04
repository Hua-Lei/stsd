import { useState, type FormEvent, type ReactNode } from 'react'
import TopBar from './TopBar'
import Sidebar from './Sidebar'
import type { Project } from '../features/library/types'

interface AppLayoutProps {
  project: Project
  version: string
  query: string
  onQueryChange: (value: string) => void
  onVersionChange: (value: string) => void
  notice: string
  onNotice: (message: string) => void
  onDismissNotice: () => void
  pointCount: number
  children: ReactNode
}

/** 共用外框放置顶栏、侧栏、提示与 AI 演示入口；children 提供具体页面。 */
export default function AppLayout({
  project,
  version,
  query,
  onQueryChange,
  onVersionChange,
  notice,
  onNotice,
  onDismissNotice,
  pointCount,
  children,
}: AppLayoutProps) {
  const [chatOpen, setChatOpen] = useState(false)
  const [message, setMessage] = useState('')
  const [chatReply, setChatReply] = useState('这是本地演示。你可以先选择一个测试点，再描述希望补充的测试场景。')

  function sendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!message.trim()) return
    setChatReply(`已记录你的想法：“${message.trim()}”。这是本地示例回复，没有调用 AI 服务。`)
    setMessage('')
  }

  return (
    <div className="platform">
      <TopBar query={query} onQueryChange={onQueryChange} onNotice={onNotice} />
      <div className="platform-body">
        <Sidebar project={project} version={version} onNotice={onNotice} onVersionChange={onVersionChange} />
        {children}
      </div>

      {!chatOpen && <div className="ai-preview" aria-hidden="true">...</div>}
      <button className="ai-launcher" aria-expanded={chatOpen} aria-controls="ai-conversation" onClick={() => setChatOpen(!chatOpen)}>
        {chatOpen ? 'Close AI Agent' : 'Talk to AI Agent ...'}
      </button>
      {chatOpen && (
        <section className="ai-conversation" id="ai-conversation" aria-label="AI 本地演示对话">
          <div className="chat-heading"><strong>AI Agent</strong><button aria-label="关闭对话" onClick={() => setChatOpen(false)}>×</button></div>
          <p>{chatReply}</p>
          <form onSubmit={sendMessage}><input aria-label="输入演示消息" placeholder="描述一个测试场景…" value={message}
            onChange={(event) => setMessage(event.target.value)} /><button type="submit">Send</button></form>
        </section>
      )}
      {notice && <div className="notice" role="status"><span>{notice}</span><button aria-label="关闭提示" onClick={onDismissNotice}>×</button></div>}
      <span className="sr-only">共 {pointCount} 个示例测试点。</span>
    </div>
  )
}
