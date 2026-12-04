import { useState, type ChangeEvent } from 'react'
import { Chevron, UserAvatar } from './Icons'

interface TopBarProps {
  query: string
  onQueryChange: (value: string) => void
  onNotice: (message: string) => void
}

export default function TopBar({ query, onQueryChange, onNotice }: TopBarProps) {
  const [newMenuOpen, setNewMenuOpen] = useState(false)

  return (
    <header className="topbar">
      <span className="brand">TestPlatform</span>
      <div className="new-control">
        <button className="new-button" aria-expanded={newMenuOpen} onClick={() => setNewMenuOpen(!newMenuOpen)}>
          New <Chevron />
        </button>
        {newMenuOpen && (
          <div className="new-menu">
            {['Section', 'Test Point'].map((label) => (
              <button key={label} onClick={() => { setNewMenuOpen(false); onNotice(`New ${label}：当前为本地页面演示。`) }}>
                New {label}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="search-box">
        <input
          aria-label="搜索用例"
          placeholder="Search ..."
          value={query}
          onChange={(event: ChangeEvent<HTMLInputElement>) => onQueryChange(event.target.value)}
        />
        {query && <button className="search-clear" aria-label="清空搜索" onClick={() => onQueryChange('')}>×</button>}
      </div>
      <div className="account-tools">
        <button className="help-button" aria-label="查看用例库帮助" onClick={() => onNotice('点击名称查看详情；勾选用于批量选择。蓝色为 Frozen，红色为 In revision。')}>?</button>
        <button className="avatar-button" aria-label="当前用户" onClick={() => onNotice('本地演示用户：Annie')}><UserAvatar /></button>
      </div>
    </header>
  )
}
