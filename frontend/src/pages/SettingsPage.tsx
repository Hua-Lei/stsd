import { useState } from 'react'
import { Alert, App, Button, Form, Input, Select, Switch, Tabs } from 'antd'
import { DeleteOutlined, PlusOutlined, SaveOutlined } from '@ant-design/icons'
import type { Account, Preferences } from '../types/platform'
export default function SettingsPage({
  account,
  preferences,
  onAccount,
  onPreferences,
  onLogin,
  onLogout,
}: {
  account: Account | null
  preferences: Preferences
  onAccount: (account: Account) => void
  onPreferences: (prefs: Preferences) => void
  onLogin: () => void
  onLogout: () => void
}) {
  const [prompt, setPrompt] = useState(preferences.promptTemplates[0]?.id ?? ''),
    [name, setName] = useState<string>(),
    [text, setText] = useState<string>(),
    { message } = App.useApp(),
    current = preferences.promptTemplates.find((p) => p.id === prompt)
  return (
    <div className="settings-page">
      <div className="page-title-row">
        <div>
          <span className="eyebrow">PREFERENCES</span>
          <h1>设置</h1>
        </div>
        <span className="muted">此浏览器的本地配置</span>
      </div>
      <section className="glass-card settings-card">
        <Tabs
          tabPosition="left"
          items={[
            {
              key: 'account',
              label: '账户信息',
              children: (
                <div className="settings-section">
                  <h2>账户信息</h2>
                  {account ? (
                    <Form
                      name="account-settings"
                      key={account.email}
                      layout="vertical"
                      initialValues={account}
                      onFinish={(values) => {
                        onAccount(values as Account)
                        void message.success('账户显示信息已更新')
                      }}
                    >
                      <Form.Item label="用户 ID" extra="他人添加你为项目成员时需要填写此 ID">
                        <Input className="readonly-id" value={account.id} readOnly />
                      </Form.Item>
                      <Form.Item
                        name="name"
                        label="用户名"
                        rules={[{ required: true, whitespace: true }]}
                      >
                        <Input maxLength={32} />
                      </Form.Item>
                      <Form.Item
                        name="email"
                        label="邮箱"
                        rules={[{ required: true }, { type: 'email' }]}
                      >
                        <Input />
                      </Form.Item>
                      <Button
                        type="primary"
                        htmlType="submit"
                        icon={<SaveOutlined aria-hidden="true" />}
                      >
                        保存
                      </Button>
                      <Button className="logout-button" onClick={onLogout}>
                        退出演示账户
                      </Button>
                    </Form>
                  ) : (
                    <>
                      <p>当前为游客身份。创建的项目和修改保存在本机。</p>
                      <Button type="primary" onClick={onLogin}>
                        登录 / 注册
                      </Button>
                    </>
                  )}
                  <p className="muted">用户名和邮箱的修改只保存在本机，登录凭据不变。</p>
                </div>
              ),
            },
            {
              key: 'notifications',
              label: '通知偏好',
              children: (
                <div className="settings-section">
                  <h2>通知偏好</h2>
                  {(
                    [
                      { key: 'notifyTasks', label: '任务执行完成' },
                      { key: 'notifyAI', label: 'AI 会话新消息' },
                      { key: 'notifyUpdates', label: '用例写入更新' },
                    ] as const
                  ).map((item) => (
                    <div className="preference-row" key={item.key}>
                      <span>{item.label}</span>
                      <Switch
                        aria-label={item.label}
                        checked={preferences[item.key]}
                        onChange={(checked) =>
                          onPreferences({ ...preferences, [item.key]: checked })
                        }
                      />
                    </div>
                  ))}
                </div>
              ),
            },
            {
              key: 'ai',
              label: 'AI 配置',
              children: (
                <div className="settings-section">
                  <h2>提示词配置</h2>
                  <div className="prompt-manager">
                    <Select
                      aria-label="选择提示词"
                      value={prompt || undefined}
                      options={preferences.promptTemplates.map((p) => ({
                        value: p.id,
                        label: p.name,
                      }))}
                      onChange={(id) => {
                        setPrompt(id)
                        setName(undefined)
                        setText(undefined)
                      }}
                    />
                    <Button
                      icon={<PlusOutlined aria-hidden="true" />}
                      onClick={() => {
                        setPrompt('')
                        setName('新提示词')
                        setText(undefined)
                      }}
                    >
                      新建
                    </Button>
                    <Button
                      aria-label="删除提示词"
                      icon={<DeleteOutlined aria-hidden="true" />}
                      disabled={!current}
                      onClick={() => {
                        onPreferences({
                          ...preferences,
                          promptTemplates: preferences.promptTemplates.filter(
                            (p) => p.id !== prompt,
                          ),
                        })
                        setPrompt('')
                        setName(undefined)
                        setText(undefined)
                      }}
                    />
                  </div>
                  <label>
                    名称
                    <Input
                      aria-label="提示词名称"
                      value={name ?? current?.name ?? ''}
                      onChange={(e) => setName(e.target.value)}
                      maxLength={40}
                    />
                  </label>
                  <label>
                    提示词内容
                    <Input.TextArea
                      aria-label="提示词内容"
                      rows={5}
                      value={text ?? current?.text ?? ''}
                      onChange={(e) => setText(e.target.value)}
                    />
                  </label>
                  <Button
                    icon={<SaveOutlined aria-hidden="true" />}
                    disabled={!(name ?? current?.name)?.trim() || !(text ?? current?.text)?.trim()}
                    onClick={() => {
                      const value = {
                        id: prompt || crypto.randomUUID(),
                        name: (name ?? current?.name ?? '').trim(),
                        text: (text ?? current?.text ?? '').trim(),
                      }
                      onPreferences({
                        ...preferences,
                        promptTemplates: current
                          ? preferences.promptTemplates.map((p) => (p.id === prompt ? value : p))
                          : [...preferences.promptTemplates, value],
                      })
                      setPrompt(value.id)
                      setName(undefined)
                      setText(undefined)
                      void message.success('提示词已保存')
                    }}
                  >
                    保存提示词
                  </Button>
                  <h2 className="model-heading">模型配置</h2>
                  <Alert type="info" title="仅保存连接配置草稿，当前会话页没有连接模型服务。" />
                  <label>
                    模型名称
                    <Input
                      value={preferences.modelName}
                      onChange={(e) => onPreferences({ ...preferences, modelName: e.target.value })}
                      placeholder="例如模型服务中的模型标识"
                    />
                  </label>
                  <label>
                    服务地址
                    <Input
                      value={preferences.modelUrl}
                      onChange={(e) => onPreferences({ ...preferences, modelUrl: e.target.value })}
                      placeholder="https://example.com/v1"
                    />
                  </label>
                </div>
              ),
            },
          ]}
        />
      </section>
    </div>
  )
}
