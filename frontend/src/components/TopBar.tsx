import { Avatar, Badge, Button, Dropdown, Popover, Select, Tooltip } from 'antd'
import {
  AppstoreOutlined,
  BellOutlined,
  DownOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  PlusOutlined,
  QuestionCircleOutlined,
  SettingOutlined,
} from '@ant-design/icons'
import type { Account, CreateKind, ProjectWorkspace } from '../types/platform'
interface Props {
  account: Account | null
  allowAdd?: boolean
  workspace?: {
    collapsed: boolean
    projects: Pick<ProjectWorkspace, 'id' | 'name'>[]
    projectId: string
    onProject: (id: string) => void
    onToggleNavigation: () => void
  }
  unreadCount: number
  onAdd: (kind: CreateKind) => void
  onNotifications: () => void
  onHelp: () => void
  onSettings: () => void
  onLogin: () => void
}
export default function TopBar({
  account,
  allowAdd = true,
  workspace,
  unreadCount,
  onAdd,
  onNotifications,
  onHelp,
  onSettings,
  onLogin,
}: Props) {
  return (
    <header className={`topbar ${workspace ? 'workspace-topbar' : ''}`}>
      <div className={`topbar-navigation ${workspace?.collapsed ? 'is-collapsed' : ''}`}>
        <a href="#welcome" className="brand" aria-label="STSD 欢迎页">
          <span className="brand-icon">
            <AppstoreOutlined aria-hidden="true" />
          </span>
          <strong>STSD</strong>
        </a>
        {workspace && (
          <Tooltip title={workspace.collapsed ? '展开导航' : '收起导航'}>
            <Button
              type="text"
              className="collapse-navigation"
              aria-label={workspace.collapsed ? '展开导航' : '收起导航'}
              aria-expanded={!workspace.collapsed}
              icon={
                workspace.collapsed ? (
                  <MenuUnfoldOutlined aria-hidden="true" />
                ) : (
                  <MenuFoldOutlined aria-hidden="true" />
                )
              }
              onClick={workspace.onToggleNavigation}
            />
          </Tooltip>
        )}
      </div>
      <div className="topbar-project-actions">
        {workspace && (
          <Select
            className="topbar-project-select"
            aria-label="选择项目"
            value={workspace.projectId || undefined}
            placeholder="选择项目"
            options={workspace.projects.map((project) => ({
              value: project.id,
              label: project.name,
            }))}
            onChange={workspace.onProject}
            popupMatchSelectWidth={250}
          />
        )}
        {allowAdd && (
          <Dropdown
            menu={{
              items: [
                { key: 'project', label: '项目' },
                { key: 'task', label: '任务' },
                { key: 'case', label: '用例' },
              ],
              onClick: ({ key }) => onAdd(key as CreateKind),
            }}
            trigger={['click']}
          >
            <Button
              className="global-add"
              aria-label="添加"
              icon={<PlusOutlined aria-hidden="true" />}
            >
              <span className="global-add-label">
                添加 <DownOutlined aria-hidden="true" />
              </span>
            </Button>
          </Dropdown>
        )}
      </div>
      <div className="topbar-tools">
        <Tooltip title="通知中心">
          <Badge className="topbar-notifications" dot={unreadCount > 0} offset={[-5, 5]}>
            <Button
              type="text"
              aria-label="通知中心"
              icon={<BellOutlined aria-hidden="true" />}
              onClick={onNotifications}
            />
          </Badge>
        </Tooltip>
        <Tooltip title="帮助文档">
          <Button
            type="text"
            className="topbar-help"
            aria-label="帮助文档"
            icon={<QuestionCircleOutlined aria-hidden="true" />}
            onClick={onHelp}
          />
        </Tooltip>
        {account ? (
          <Popover
            trigger="click"
            placement="bottomRight"
            content={
              <div className="account-popover">
                <Avatar size={42}>{account.name.slice(0, 1)}</Avatar>
                <strong>{account.name}</strong>
                <span>{account.email}</span>
                {account.id && (
                  <span className="account-id" title="用户 ID">
                    ID {account.id}
                  </span>
                )}
                <Button icon={<SettingOutlined aria-hidden="true" />} onClick={onSettings}>
                  设置
                </Button>
              </div>
            }
          >
            <button className="avatar-button" aria-label="账户信息">
              <Avatar size={32} className="user-avatar">
                {account.name.slice(0, 1)}
              </Avatar>
            </button>
          </Popover>
        ) : (
          <Button onClick={onLogin}>登录</Button>
        )}
      </div>
    </header>
  )
}
