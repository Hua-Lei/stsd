import { useCallback, useEffect, useRef, useState } from 'react'
import { randomId } from '../utils/browser'
import {
  Alert,
  App,
  Button,
  Checkbox,
  Form,
  Input,
  InputNumber,
  Select,
  Spin,
  Switch,
  Tabs,
} from 'antd'
import { DeleteOutlined, PlusOutlined, SaveOutlined } from '@ant-design/icons'
import {
  getLLMConfig,
  updateLLMConfig,
  type LLMConfigView,
  type LLMProtocol,
} from '../features/platform/llm'
import type { Account, Preferences } from '../types/platform'
type LLMForm = {
  protocol: LLMProtocol
  model: string
  baseUrl: string
  maxTokens: number | null
  timeout: number | null
}
export default function SettingsPage({
  account,
  projectId,
  actorId,
  preferences,
  onPreferences,
  onLogin,
  onLogout,
}: {
  account: Account | null
  projectId: string
  actorId: string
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
    [llmForm, setLlmForm] = useState<LLMForm>({
      protocol: 'openai',
      model: '',
      baseUrl: '',
      maxTokens: 4096,
      timeout: 180,
    }),
    [apiKey, setApiKey] = useState(''),
    [clearKey, setClearKey] = useState(false),
    [llmStatus, setLlmStatus] = useState<'loading' | 'ready' | 'error'>('loading'),
    [llmError, setLlmError] = useState<string | null>(null),
    [llmSaving, setLlmSaving] = useState(false),
    [llmReload, setLlmReload] = useState(0)
  const saveLock = useRef(false),
    saving = useRef<AbortController | null>(null)
  const applyConfig = useCallback((value: LLMConfigView) => {
    setLlm(value)
    setLlmForm({
      protocol: value.protocol,
      model: value.model,
      baseUrl: value.base_url ?? '',
      maxTokens: value.max_tokens,
      timeout: value.timeout,
    })
    setApiKey('')
    setClearKey(false)
  }, [])
  const canConfigure = Boolean(projectId && actorId)
  const fieldsDisabled = !canConfigure || llmStatus !== 'ready' || llmSaving
  const validTokens =
    llmForm.protocol !== 'anthropic' ||
    (llmForm.maxTokens !== null && Number.isInteger(llmForm.maxTokens) && llmForm.maxTokens > 0)
  const validTimeout =
    llmForm.timeout !== null && Number.isFinite(llmForm.timeout) && llmForm.timeout > 0
  const validForm = validTokens && validTimeout

  useEffect(() => {
    if (!canConfigure) {
      // oxlint-disable-next-line react/set-state-in-effect
      setLlm(null)
      return
    }
    const controller = new AbortController()
    // oxlint-disable-next-line react/set-state-in-effect
    setLlmStatus('loading')
    setLlmError(null)
    getLLMConfig(projectId, actorId, { signal: controller.signal })
      .then((value) => {
        if (controller.signal.aborted) return
        applyConfig(value)
        setLlmStatus('ready')
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setLlmStatus('error')
        setLlmError(error instanceof Error ? error.message : '读取模型配置失败')
      })
    return () => controller.abort()
  }, [canConfigure, projectId, actorId, llmReload, applyConfig])
  useEffect(() => () => saving.current?.abort(), [])

  const saveLLMConfig = async () => {
    if (saveLock.current || fieldsDisabled || !validForm) return
    saveLock.current = true
    const controller = new AbortController()
    saving.current = controller
    setLlmSaving(true)
    setLlmError(null)
    try {
      const value = await updateLLMConfig(
        projectId,
        {
          protocol: llmForm.protocol,
          model: llmForm.model.trim(),
          base_url: llmForm.baseUrl.trim() || null,
          ...(clearKey ? { api_key: '' } : apiKey.trim() ? { api_key: apiKey.trim() } : {}),
          ...(llmForm.protocol === 'anthropic' ? { max_tokens: llmForm.maxTokens! } : {}),
          timeout: llmForm.timeout!,
        },
        actorId,
        { signal: controller.signal },
      )
      if (controller.signal.aborted) return
      applyConfig(value)
      void message.success('当前项目的模型配置已保存')
    } catch (error) {
      if (!controller.signal.aborted)
        setLlmError(error instanceof Error ? error.message : '保存模型配置失败')
    } finally {
      saveLock.current = false
      if (!controller.signal.aborted) setLlmSaving(false)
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
                        id: prompt || randomId(),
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
                  <h2 className="model-heading">当前项目的模型配置</h2>
                  {!canConfigure && (
                    <Alert
                      type="warning"
                      showIcon
                      title="先选择后端项目并登录"
                      description="模型配置按项目和登录账号分别保存，示例项目与游客身份不适用。"
                    />
                  )}
                  <Alert
                    type="info"
                    showIcon
                    title="只对当前项目与当前登录账号生效"
                    description="保存到服务端后，该成员在该项目的后续模型调用使用新配置。密钥不会返回原文；保存配置不代表已验证模型连接。"
                  />
                  {canConfigure && llmStatus === 'loading' && (
                    <Spin aria-label="正在读取模型配置" />
                  )}
                  {llmError && (
                    <Alert
                      type="error"
                      showIcon
                      title={llmStatus === 'error' ? '模型配置读取失败' : '模型配置保存失败'}
                      description={llmError}
                      action={
                        llmStatus === 'error' ? (
                          <Button size="small" onClick={() => setLlmReload((value) => value + 1)}>
                            重试读取
                          </Button>
                        ) : undefined
                      }
                    />
                  )}
                  {llmStatus === 'ready' && !llm?.model && (
                    <Alert type="warning" showIcon title="当前未配置模型" />
                  )}
                  <label>
                    接口协议
                    <Select
                      aria-label="接口协议"
                      style={{ width: '100%', marginTop: 9 }}
                      disabled={fieldsDisabled}
                      value={llmForm.protocol}
                      onChange={(value) => setLlmForm((form) => ({ ...form, protocol: value }))}
                      options={[
                        { value: 'openai', label: 'OpenAI 兼容（Chat Completions）' },
                        { value: 'anthropic', label: 'Anthropic 兼容（Messages）' },
                      ]}
                    />
                  </label>
                  <label>
                    模型名称
                    <Input
                      aria-label="模型名称"
                      disabled={fieldsDisabled}
                      value={llmForm.model}
                      onChange={(e) => setLlmForm((form) => ({ ...form, model: e.target.value }))}
                      placeholder="填写模型标识；留空保存表示不配置模型"
                    />
                  </label>
                  <label>
                    服务地址
                    <Input
                      aria-label="模型服务地址"
                      disabled={fieldsDisabled}
                      value={llmForm.baseUrl}
                      onChange={(e) => setLlmForm((form) => ({ ...form, baseUrl: e.target.value }))}
                      placeholder={
                        llmForm.protocol === 'anthropic'
                          ? 'https://api.anthropic.com（自动补 /v1/messages）'
                          : 'https://api.openai.com/v1（留空使用官方地址）'
                      }
                    />
                  </label>
                  <label>
                    API 密钥
                    <Input.Password
                      aria-label="模型 API 密钥"
                      autoComplete="off"
                      disabled={fieldsDisabled || clearKey}
                      value={apiKey}
                      onChange={(e) => setApiKey(e.target.value)}
                      placeholder={
                        llm?.api_key_set
                          ? `已保存${llm.api_key_hint ? `（末四位 ${llm.api_key_hint}）` : ''}，留空保持不变`
                          : '未配置'
                      }
                    />
                  </label>
                  <Checkbox
                    aria-label="清除已保存的密钥"
                    checked={clearKey}
                    disabled={fieldsDisabled || !llm?.api_key_set}
                    onChange={(e) => {
                      setClearKey(e.target.checked)
                      if (e.target.checked) setApiKey('')
                    }}
                  >
                    清除已保存的密钥（保存后生效）
                  </Checkbox>
                  {llmForm.protocol === 'anthropic' && (
                    <label>
                      最大输出 tokens（Anthropic）
                      <InputNumber
                        aria-label="最大输出 tokens"
                        min={1}
                        precision={0}
                        disabled={fieldsDisabled}
                        status={validTokens ? undefined : 'error'}
                        value={llmForm.maxTokens}
                        onChange={(value) => setLlmForm((form) => ({ ...form, maxTokens: value }))}
                      />
                    </label>
                  )}
                  <label>
                    请求超时（秒）
                    <InputNumber
                      aria-label="请求超时秒数"
                      min={1}
                      precision={0}
                      disabled={fieldsDisabled}
                      status={validTimeout ? undefined : 'error'}
                      value={llmForm.timeout}
                      onChange={(value) => setLlmForm((form) => ({ ...form, timeout: value }))}
                    />
                  </label>
                  <Button
                    type="primary"
                    icon={<SaveOutlined aria-hidden="true" />}
                    loading={llmSaving}
                    disabled={fieldsDisabled || !validForm}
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
