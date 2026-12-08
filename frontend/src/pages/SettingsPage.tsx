import { useState } from 'react'
import { Alert, App, Button, Form, Input, Select, Switch, Tabs } from 'antd'
import { DeleteOutlined, PlusOutlined, SaveOutlined } from '@ant-design/icons'
import type { Account, Preferences, ProjectWorkspace } from '../types/platform'
type ModelDraft = { name: string; url: string; apiKey: string }
export default function SettingsPage({
  account,
  project,
  preferences,
  onPreferences,
  onLogin,
  onLogout,
}: {
  account: Account | null
  project?: Pick<ProjectWorkspace, 'id' | 'name'>
  preferences: Preferences
  onPreferences: (prefs: Preferences) => void
  onLogin: () => void
  onLogout: () => void
}) {
  const [prompt, setPrompt] = useState(preferences.promptTemplates[0]?.id ?? ''),
    [name, setName] = useState<string>(),
    [text, setText] = useState<string>(),
    [modelDrafts, setModelDrafts] = useState<Record<string, ModelDraft>>({}),
    { message } = App.useApp(),
    current = preferences.promptTemplates.find((p) => p.id === prompt)
  const model = project ? modelDrafts[project.id] : undefined
  function changeModel(field: keyof ModelDraft, value: string) {
    if (!project) return
    setModelDrafts((drafts) => ({
      ...drafts,
      [project.id]: {
        ...(drafts[project.id] ?? { name: '', url: '', apiKey: '' }),
        [field]: value,
      },
    }))
  }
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
                    <Form name="account-settings" key={account.id} layout="vertical">
                      <Form.Item label="用户 ID" extra="他人添加你为项目成员时需要填写此 ID">
                        <Input className="readonly-id" value={account.id} readOnly />
                      </Form.Item>
                      <Form.Item label="用户名">
                        <Input value={account.name} readOnly />
                      </Form.Item>
                      <Form.Item label="邮箱">
                        <Input value={account.email} readOnly />
                      </Form.Item>
                      <Button className="logout-button" onClick={onLogout}>
                        退出登录
                      </Button>
                    </Form>
                  ) : (
                    <>
                      <p>当前为游客身份，只能使用示例项目；登录后可创建服务端项目。</p>
                      <Button type="primary" onClick={onLogin}>
                        登录 / 注册
                      </Button>
                    </>
                  )}
                  {account && <p className="muted">账户资料由后端账号提供。</p>}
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
                  <h2 className="model-heading">项目模型配置</h2>
                  <Alert
                    type="info"
                    showIcon
                    title="模型配置接口尚未接入"
                    description={
                      project
                        ? `当前项目：${project.name}。每个项目需要单独配置；此处填写内容暂不提交，也不会用于会话请求。`
                        : '请先选择项目。'
                    }
                  />
                  <label>
                    模型名称
                    <Input
                      aria-label="模型名称"
                      value={model?.name ?? ''}
                      disabled={!project}
                      onChange={(e) => changeModel('name', e.target.value)}
                      placeholder="填写服务方提供的模型标识"
                    />
                  </label>
                  <label>
                    服务地址
                    <Input
                      aria-label="模型服务地址"
                      value={model?.url ?? ''}
                      disabled={!project}
                      onChange={(e) => changeModel('url', e.target.value)}
                      placeholder="模型 API 的 Base URL"
                    />
                  </label>
                  <label>
                    API 密钥
                    <Input.Password
                      aria-label="模型 API 密钥"
                      value={model?.apiKey ?? ''}
                      disabled={!project}
                      autoComplete="new-password"
                      onChange={(e) => changeModel('apiKey', e.target.value)}
                      placeholder="请输入 API 密钥"
                    />
                  </label>
                  <Button icon={<SaveOutlined aria-hidden="true" />} disabled>
                    保存模型配置（尚未接入）
                  </Button>
                </div>
              ),
            },
          ]}
        />
      </section>
    </div>
  )
}
