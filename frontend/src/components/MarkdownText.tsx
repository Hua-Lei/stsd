import { memo } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

function MarkdownText({ text, className = '' }: { text: string; className?: string }) {
  return (
    <div className={`markdown-text ${className}`.trim()}>
      <Markdown remarkPlugins={[remarkGfm]}>{text}</Markdown>
    </div>
  )
}

export default memo(MarkdownText)
