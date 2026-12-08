import { useEffect, useState } from 'react'
import { Alert, App, Button, Form, Input, InputNumber, Select, Switch, Tabs } from 'antd'
import { DeleteOutlined, PlusOutlined, SaveOutlined } from '@ant-design/icons'
import {
  getLLMConfig,
  updateLLMConfig,
  type LLMConfigView,
  type LLMProtocol,
} from '../features/platform/llm'
import type { Account, Preferences } from '../types/platform'
export default function SettingsPage({
  account,
  preferences,
  onPreferences,
  onLogin,
  onLogout,
}: {
  account: Account | null
  preferences: Preferences
  onPreferences: (prefs: Preferences) => void
  onLogin: () => void
  onLogout: () => void
}) {
  const [prompt, setPrompt] = useState(preferences.promptTemplates[0]?.id ?? ''),
    [name, setName] = useState<string>(),
    [text, setText] = useState<string>(),
    { message } = App.useApp(),
    current = preferences.promptTemplates.find((p) => p.id === prompt)
  const [llm, setLlm] = useState<LLMConfigView | null>(null),
    [protocol, setProtocol] = useState<LLMProtocol>('openai'),
    [model, setModel] = useState(''),
    [baseUrl, setBaseUrl] = useState(''),
    [apiKey, setApiKey] = useState(''),
    [maxTokens, setMaxTokens] = useState(4096),
    [llmReady, setLlmReady] = useState(false),
    [llmError, setLlmError] = useState<string | null>(null),
    [llmSaving, setLlmSaving] = useState(false)

  useEffect(() => {
    let cancelled = false
    getLLMConfig()
      .then((value) => {
        if (cancelled) return
        setLlm(value)
        setProtocol(value.protocol)
        setModel(value.model)
        setBaseUrl(value.base_url ?? '')
        setMaxTokens(value.max_tokens)
        setLlmReady(true)
        setLlmError(null)
      })
      .catch((error: unknown) => {
        if (cancelled) return
        setLlmError(error instanceof Error ? error.message : '读取模型配置失败')
      })
    return () => {
      cancelled = true
    }
  }, [])

  const saveLLMConfig = async () => {
    setLlmSaving(true)
    try {
      const value = await updateLLMConfig({
        protocol,
        model,
        base_url: baseUrl.trim() || null,
        ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
        max_tokens: maxTokens,
      })
      setLlm(value)
      setApiKey('')
      setLlmError(null)
      void message.success('模型配置已保存，下一轮对话生效')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '保存模型配置失败')
    } finally {
      setLlmSaving(false)
    }
  }

  return (
    <div className="settings-page">
      <div className="page-title-row">
        <div>
          <span className="eyebrow">PREFERENCES</span>
          <h1>设置</h1>
        </div>
        <span className="muted">偏好保存在此浏览器，模型服务保存在服务端</span>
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
                      key={account.id}
                      layout="vertical"
                    >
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
                  {account && (
                    <p className="muted">账户资料由后端账号提供。</p>
                  )}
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
                  <h2 className="model-heading">模型服务</h2>
                  <Alert
                    type="info"
                    title="配置保存在服务端，下一轮 AI 对话生效；密钥保存后不再返回。"
                  />
                  {llmError && <Alert type="warning" title={llmError} />}
                  <label>
                    接口协议
                    <Select
                      aria-label="接口协议"
                      value={protocol}
                      onChange={(value) => setProtocol(value as LLMProtocol)}
                      options={[
                        { value: 'openai', label: 'OpenAI 兼容（Chat Completions）' },
                        { value: 'anthropic', label: 'Anthropic 兼容（Messages）' },
                      ]}
                    />
                  </label>
                  <label>
                    模型名称
                    <Input
                      value={model}
                      onChange={(e) => setModel(e.target.value)}
                      placeholder="例如模型服务中的模型标识"
                    />
                  </label>
                  <label>
                    服务地址
                    <Input
                      value={baseUrl}
                      onChange={(e) => setBaseUrl(e.target.value)}
                      placeholder={
                        protocol === 'anthropic'
                          ? 'https://api.anthropic.com（自动补 /v1/messages）'
                          : 'https://api.openai.com/v1（留空使用官方地址）'
                      }
                    />
                  </label>
                  <label>
                    API 密钥
                    <Input.Password
                      autoComplete="off"
                      value={apiKey}
                      onChange={(e) => setApiKey(e.target.value)}
                      placeholder={
                        llm?.api_key_set
                          ? `已保存${llm.api_key_hint ? `（末四位 ${llm.api_key_hint}）` : ''}，留空保持不变`
                          : '未配置'
                      }
                    />
                  </label>
                  <label>
                    最大输出 tokens（Anthropic）
                    <InputNumber
                      aria-label="最大输出 tokens"
                      min={1}
                      value={maxTokens}
                      onChange={(value) => setMaxTokens(Number(value) || 4096)}
                    />
                  </label>
                  <Button
                    type="primary"
                    icon={<SaveOutlined aria-hidden="true" />}
                    loading={llmSaving}
                    disabled={!llmReady}
                    onClick={() => void saveLLMConfig()}
                  >
                    保存模型配置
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
