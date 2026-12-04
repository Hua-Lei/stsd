import type { ChangeEvent } from 'react'
import { Chevron } from './Icons'
import type { Project } from '../features/library/types'

const navigation = ['Project Overview', 'UseCase Repository', 'Task & Result', 'AI Session'] as const

interface SidebarProps {
  project: Project
  version: string
  onVersionChange: (value: string) => void
  onNotice: (message: string) => void
}

export default function Sidebar({ project, version, onVersionChange, onNotice }: SidebarProps) {
  return (
    <aside className="sidebar" aria-label="项目导航">
      <div className="project-switcher">
        <span className="project-logo">{project.initial}</span>
        <button className="project-name" onClick={() => onNotice(`当前项目：${project.name}`)}>{project.name}<Chevron /></button>
        <label className="version-switcher">
          <span className="sr-only">项目版本</span>
          <select
            value={version}
            onChange={(event: ChangeEvent<HTMLSelectElement>) => onVersionChange(event.target.value)}
          >
            {project.versions.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
          </select>
          <Chevron />
        </label>
      </div>
      <nav className="sidebar-nav">
        {navigation.map((item) => (
          <button key={item} className={`nav-item ${item === 'UseCase Repository' ? 'nav-item--active' : ''}`}
            aria-current={item === 'UseCase Repository' ? 'page' : undefined}
            onClick={() => { if (item !== 'UseCase Repository') onNotice(`${item} 页面稍后接入，当前保留用例库页面。`) }}>
            {item}
          </button>
        ))}
      </nav>
    </aside>
  )
}
