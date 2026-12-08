import { useRef } from 'react'
import { Tooltip } from 'antd'
import {
  DatabaseOutlined,
  FileTextOutlined,
  MessageOutlined,
  SettingOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons'
import type { PageId } from '../types/platform'
const items = [
  { id: 'project', label: '项目管理', icon: <FileTextOutlined aria-hidden="true" /> },
  { id: 'library', label: '用例库', icon: <DatabaseOutlined aria-hidden="true" /> },
  { id: 'tasks', label: '任务 & 结果', icon: <UnorderedListOutlined aria-hidden="true" /> },
  { id: 'ai', label: 'AI工具', icon: <MessageOutlined aria-hidden="true" /> },
] as const
interface Props {
  page: PageId
  width: number
  onWidth: (width: number) => void
  onNavigate: (page: PageId) => void
}
export default function Sidebar({ page, width, onWidth, onNavigate }: Props) {
  const drag = useRef<{ x: number; width: number } | null>(null),
    narrow = width < 120
  return (
    <aside
      className={`sidebar workspace-sidebar ${narrow ? 'nav-narrow' : ''}`}
      aria-label="主导航"
    >
      <nav>
        {items.map((item) => (
          <Tooltip key={item.id} title={narrow ? item.label : undefined} placement="right">
            <button
              aria-label={item.label}
              className={`nav-item ${page === item.id ? 'active' : ''}`}
              aria-current={page === item.id ? 'page' : undefined}
              onClick={() => onNavigate(item.id)}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          </Tooltip>
        ))}
      </nav>
      <div className="sidebar-bottom">
        <Tooltip title={narrow ? '设置' : undefined} placement="right">
          <button
            className={`nav-item ${page === 'settings' ? 'active' : ''}`}
            aria-label="设置"
            aria-current={page === 'settings' ? 'page' : undefined}
            onClick={() => onNavigate('settings')}
          >
            <SettingOutlined aria-hidden="true" />
            <span>设置</span>
          </button>
        </Tooltip>
      </div>
      <div
        className="sidebar-resizer"
        role="separator"
        aria-label="调整导航宽度"
        aria-orientation="vertical"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') e.preventDefault()
          if (e.key === 'ArrowLeft') onWidth(Math.max(72, width - 24))
          if (e.key === 'ArrowRight') onWidth(narrow ? 184 : Math.min(300, width + 24))
        }}
        onPointerDown={(e) => {
          drag.current = { x: e.clientX, width }
          e.currentTarget.setPointerCapture(e.pointerId)
        }}
        onPointerMove={(e) => {
          if (drag.current) {
            const next = Math.max(
              72,
              Math.min(300, drag.current.width + e.clientX - drag.current.x),
            )
            onWidth(next)
          }
        }}
        onPointerUp={() => {
          drag.current = null
        }}
        onPointerCancel={() => {
          drag.current = null
        }}
        onLostPointerCapture={() => {
          drag.current = null
        }}
      />
    </aside>
  )
}
