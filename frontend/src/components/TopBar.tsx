import { Avatar, Badge, Button, Dropdown, Popover, Tooltip } from 'antd'
import {
  AppstoreOutlined,
  BellOutlined,
  DownOutlined,
  PlusOutlined,
  QuestionCircleOutlined,
  SettingOutlined,
} from '@ant-design/icons'
import type { Account, CreateKind } from '../types/platform'
interface Props {
  account: Account | null
  allowAdd?: boolean
  dataSourceLabel?: string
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
  dataSourceLabel = '本地演示',
  unreadCount,
  onAdd,
  onNotifications,
  onHelp,
  onSettings,
  onLogin,
}: Props) {
  return (
    <header className="topbar">
      <a href="#welcome" className="brand" aria-label="STSD 欢迎页">
        <span className="brand-icon">
          <AppstoreOutlined aria-hidden="true" />
        </span>
        <strong>STSD</strong>
      </a>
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
          <Button className="global-add" icon={<PlusOutlined aria-hidden="true" />}>
            添加 <DownOutlined aria-hidden="true" />
          </Button>
        </Dropdown>
      )}
      <div className="topbar-tools">
        <span className="demo-badge">
          <i />
          {dataSourceLabel}
        </span>
        <Tooltip title="通知中心">
          <Badge dot={unreadCount > 0} offset={[-5, 5]}>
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
