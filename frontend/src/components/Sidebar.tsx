import { useRef } from 'react'
import { Button, Select, Tooltip } from 'antd'
import {
  DatabaseOutlined,
  FileTextOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MessageOutlined,
  SettingOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons'
import type { PageId, ProjectWorkspace } from '../types/platform'
const items = [
  { id: 'project', label: '项目管理', icon: <FileTextOutlined aria-hidden="true" /> },
  { id: 'library', label: '用例库', icon: <DatabaseOutlined aria-hidden="true" /> },
  { id: 'tasks', label: '任务 & 结果', icon: <UnorderedListOutlined aria-hidden="true" /> },
  { id: 'ai', label: 'AI工具', icon: <MessageOutlined aria-hidden="true" /> },
] as const
interface Props {
  page: PageId
  projects: Pick<ProjectWorkspace, 'id' | 'name'>[]
  projectId: string
  projectLocked?: boolean
  backend?: boolean
  width: number
  onProject: (id: string) => void
  onWidth: (width: number) => void
  onNavigate: (page: PageId) => void
}
export default function Sidebar({
  page,
  projects,
  projectId,
  projectLocked = false,
  backend = false,
  width,
  onProject,
  onWidth,
  onNavigate,
}: Props) {
  const drag = useRef<{ x: number; width: number } | null>(null),
    narrow = width < 120
  return (
    <>
      <aside
        className={`sidebar workspace-sidebar ${narrow ? 'nav-narrow' : ''} ${width === 0 ? 'nav-collapsed' : ''}`}
        style={{ width, flexBasis: width }}
        aria-label="主导航"
      >
        <div className="sidebar-project">
          <span className="nav-section-label">当前项目</span>
          <Select
            aria-label="选择项目"
            value={projectId || undefined}
            disabled={projectLocked}
            placeholder="选择项目"
            options={projects.map((p) => ({ value: p.id, label: p.name }))}
            onChange={onProject}
            popupMatchSelectWidth={250}
          />
        </div>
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
          <div className="workspace-note">
            <i className="online-dot" />
            {backend ? '数据来自服务端' : '本地示例数据'}
          </div>
          <button
            className={`nav-item ${page === 'settings' ? 'active' : ''}`}
            title="设置"
            aria-label="设置"
            onClick={() => onNavigate('settings')}
          >
            <SettingOutlined aria-hidden="true" />
            <span>设置</span>
          </button>
          <Button
            type="text"
            className="collapse-navigation"
            aria-label="收起导航"
            icon={<MenuFoldOutlined aria-hidden="true" />}
            onClick={() => onWidth(0)}
          />
        </div>
        <div
          className="sidebar-resizer"
          role="separator"
          aria-label="调整导航宽度"
          aria-orientation="vertical"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'ArrowLeft') onWidth(Math.max(0, width - 24))
            if (e.key === 'ArrowRight') onWidth(Math.min(300, width + 24))
          }}
          onPointerDown={(e) => {
            drag.current = { x: e.clientX, width }
            e.currentTarget.setPointerCapture(e.pointerId)
          }}
          onPointerMove={(e) => {
            if (drag.current) {
              const next = Math.max(
                0,
                Math.min(300, drag.current.width + e.clientX - drag.current.x),
              )
              onWidth(next < 52 ? 0 : next)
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
      {width === 0 && (
        <div className="navigation-reveal">
          <Button
            aria-label="展开导航"
            icon={<MenuUnfoldOutlined aria-hidden="true" />}
            onClick={() => onWidth(184)}
          />
        </div>
      )}
    </>
  )
}
