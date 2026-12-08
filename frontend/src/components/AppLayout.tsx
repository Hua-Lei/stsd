import { useState, type CSSProperties, type ReactNode } from 'react'
import { Button, Tooltip } from 'antd'
import { PauseOutlined, CaretRightOutlined } from '@ant-design/icons'
import AmbientBackground from './AmbientBackground'
import type { PageId } from '../types/platform'
export default function AppLayout({
  topbar,
  sidebar,
  children,
  assistant,
  docked,
  page,
  navigationWidth,
}: {
  topbar: ReactNode
  sidebar?: ReactNode
  children: ReactNode
  assistant?: ReactNode
  docked?: boolean
  page: PageId
  navigationWidth?: number
}) {
  const landing = ['welcome', 'start', 'auth'].includes(page),
    [paused, setPaused] = useState(false)
  return (
    <div
      className={`platform page-${page} ${sidebar ? 'has-navigation' : ''}`}
      style={
        sidebar ? ({ '--navigation-width': `${navigationWidth}px` } as CSSProperties) : undefined
      }
    >
      <AmbientBackground scene={page} cats={landing} paused={paused} />
      {topbar}
      <div className="platform-body">
        {sidebar}
        <main
          className={`page-content ${page === 'library' ? 'workspace' : ''} ${docked ? 'workspace-docked' : ''}`}
          aria-label={`${page} 主内容区`}
        >
          {children}
        </main>
        {assistant}
      </div>
      {landing && (
        <footer className="landing-scene-footer">
          <span>
            ASCII CAT GARDEN <i /> 慢一点，也在向前。
          </span>
          <Tooltip title={paused ? '继续背景动画' : '暂停背景动画'}>
            <Button
              type="text"
              aria-label={paused ? '继续猫咪动画' : '暂停猫咪动画'}
              icon={
                paused ? (
                  <CaretRightOutlined aria-hidden="true" />
                ) : (
                  <PauseOutlined aria-hidden="true" />
                )
              }
              onClick={() => setPaused(!paused)}
            />
          </Tooltip>
        </footer>
      )}
    </div>
  )
}
