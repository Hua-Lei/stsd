import { useEffect, useRef, useState } from 'react'
import { Alert, App, Button, Collapse, Empty, Input, Select, Spin, Tag, Tooltip } from 'antd'
import {
  ArrowUpOutlined,
  CopyOutlined,
  DeleteOutlined,
  EditOutlined,
  LinkOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import { CatIcon } from '../components/Icons'
import AgentOperationDrawer from '../components/AgentOperationDrawer'
import { operationNames, operationStatus } from '../features/agent/presentation'
import { useAgentSessions } from '../features/agent/useAgentSessions'
import type {
  AgentMessage,
  ContextReference,
  SessionStatus,
  SessionView,
} from '../features/agent/types'
import type { Preferences, ProjectWorkspace } from '../types/platform'

const statusNames: Record<SessionStatus, string> = {
  idle: '已就绪',
  running: '处理中',
  awaiting_op: '待审批',
}
const referenceNames: Record<ContextReference['kind'], string> = {
  project_version: '项目版本',
  section: '目录',
  testpoint: '用例',
  testpoint_revision: '用例修订',
  task_run: '执行记录',
}
function dateLabel(value: string | null) {
  if (!value) return '时间未知'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? '时间未知'
    : date.toLocaleString('zh-CN', {
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      })
}
function dayKey(value: string | null) {
  return value ? new Date(value).toLocaleDateString('sv-SE') : ''
}
export default function AIPage({
  project,
  preferences,
  actorId,
  onReference,
  initialSessionId,
  onReply,
}: {
  project: ProjectWorkspace
  preferences: Preferences
  actorId: string
  onReference: (id: string) => void
  initialSessionId?: string
  onReply?: (session: SessionView) => void
}) {
  const api = useAgentSessions(project.id, actorId, initialSessionId, onReply)
  const [query, setQuery] = useState(''),
    [filter, setFilter] = useState('all'),
    [timeRange, setTimeRange] = useState(0)
  const [collapsed, setCollapsed] = useState(false),
    [input, setInput] = useState(''),
    [operationId, setOperationId] = useState('')
  const { message } = App.useApp()
  const end = useRef<HTMLDivElement>(null)
  const chat =
    api.detail?.status === 'ready' && api.detail.value.session_id === api.activeId
      ? api.detail.value
      : undefined
  const messages = chat?.messages ?? []
  const operations = [...(chat?.operations ?? []), ...(api.pending?.operations ?? [])]
  const operation = operations.find((item) => item.operation_id === operationId)
  const blocked = api.busy || !actorId || (!!api.activeId && (!chat || chat.status === 'running'))
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'nearest' })
  }, [messages.length, api.pending?.answer, api.pending?.thinking])
  async function send() {
    const prompt = input.trim()
    if (!prompt || blocked) return
    const accepted = await api.send(prompt)
    if (accepted.accepted) setInput('')
  }
  function select(id: string) {
    api.select(id)
    setInput('')
    setOperationId('')
  }
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(timer)
  }, [])
  const today = new Date(now).toLocaleDateString('sv-SE'),
    yesterday = new Date(now - 86400000).toLocaleDateString('sv-SE')
  const chats = (api.history.status === 'ready' ? api.history.value : [])
    .filter(
      (c) =>
        c.title.toLowerCase().includes(query.toLowerCase()) &&
        (filter === 'all' || c.status === filter) &&
        (!timeRange ||
          now - new Date(c.updated_at ?? c.created_at ?? '').getTime() < timeRange * 86400000),
    )
    .sort((a, b) => (b.updated_at ?? '').localeCompare(a.updated_at ?? ''))
  const groups = [
    { label: '今天', items: chats.filter((c) => dayKey(c.updated_at) === today) },
    { label: '昨天', items: chats.filter((c) => dayKey(c.updated_at) === yesterday) },
    {
      label: '更早',
      items: chats.filter((c) => ![today, yesterday].includes(dayKey(c.updated_at))),
    },
  ].filter((group) => group.items.length)
  function renderMessage(entry: AgentMessage) {
    return (
      <article key={entry.message_id} className={`ai-message ai-message-${entry.role}`}>
        <span className="message-author">
          {entry.role === 'user' ? '你' : entry.role === 'tool' ? '工具结果' : 'STSD 助手'}
        </span>
        {entry.role === 'tool' ? (
          <Collapse
            className="workflow-card"
            items={[
              {
                key: entry.message_id,
                label: `工具调用结果 · ${entry.tool_call_id ?? ''}`,
                children: <pre className="approval-code">{entry.content}</pre>,
              },
            ]}
          />
        ) : (
          <div className="ai-message-text">{entry.content}</div>
        )}
        {!!entry.references?.length && (
          <div className="message-references">
            {entry.references.map((ref, i) => (
              <Tag
                key={i}
                icon={<LinkOutlined aria-hidden="true" />}
                onClick={
                  ref.kind === 'task_run' ? () => onReference(`run:${ref.target_id}`) : undefined
                }
              >
                {referenceNames[ref.kind]} · {ref.target_id}
                {ref.revision_ver ? ` · r${ref.revision_ver}` : ''}
              </Tag>
            ))}
          </div>
        )}
        {!!entry.tool_calls?.length && (
          <Collapse
            className="workflow-card"
            items={[
              {
                key: entry.message_id,
                label: `工具调用 · ${entry.tool_calls.length} 项`,
                children: entry.tool_calls.map((call) => (
                  <div key={call.call_id}>
                    <strong>{call.name}</strong>
                    <pre className="approval-code">{call.arguments}</pre>
                  </div>
                )),
              },
            ]}
          />
        )}
        {entry.role === 'assistant' && entry.content && (
          <Button
            type="text"
            size="small"
            icon={<CopyOutlined aria-hidden="true" />}
            onClick={() => {
              void navigator.clipboard
                .writeText(entry.content)
                .then(() => message.success('已复制回复'))
                .catch(() => message.error('浏览器不允许复制，请手动选择文本'))
            }}
          >
            复制
          </Button>
        )}
      </article>
    )
  }
  const composer = (
    <div className="ai-composer">
      <Input.TextArea
        aria-label="AI 会话输入"
        value={input}
        onChange={(e) => setInput(e.target.value)}
        disabled={api.busy}
        autoSize={{ minRows: 3, maxRows: 7 }}
        placeholder="描述需求，或从提示词配置开始…"
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault()
            void send()
          }
        }}
      />
      <div className="ai-composer-tools">
        <Select<string>
          aria-label="AI 提示词配置"
          variant="borderless"
          disabled={api.busy}
          placeholder={
            <>
              <ThunderboltOutlined aria-hidden="true" /> 提示词配置
            </>
          }
          value={undefined}
          onChange={(id) => {
            const preset = preferences.promptTemplates.find((p) => p.id === id)
            if (preset) setInput(preset.text.replace('{name}', project.name))
          }}
          options={preferences.promptTemplates.map((p) => ({ value: p.id, label: p.name }))}
        />
        <Tooltip title="新增业务引用将在后续接入">
          <Select
            aria-label="AI 引用内容"
            variant="borderless"
            disabled
            placeholder={
              <>
                <LinkOutlined aria-hidden="true" /> 引用内容
              </>
            }
            options={[]}
          />
        </Tooltip>
        <Button
          type="primary"
          shape="circle"
          aria-label="发送 AI 消息"
          icon={<ArrowUpOutlined aria-hidden="true" />}
          loading={api.busy}
          disabled={blocked || !input.trim()}
          onClick={() => void send()}
        />
      </div>
      {!actorId && <p className="muted ai-offline-note">请先登录后使用 AI 会话。</p>}
    </div>
  )
  return (
    <div className={`ai-page glass-card ${collapsed ? 'history-collapsed' : ''}`}>
      <aside className="ai-history">
        <header>
          <Button
            type="text"
            aria-label={collapsed ? '展开会话列表' : '收起会话列表'}
            icon={
              collapsed ? (
                <MenuUnfoldOutlined aria-hidden="true" />
              ) : (
                <MenuFoldOutlined aria-hidden="true" />
              )
            }
            onClick={() => setCollapsed(!collapsed)}
          />
          {!collapsed && <strong>AI 会话</strong>}
          {!collapsed && (
            <Button
              type="text"
              aria-label="刷新会话列表"
              disabled={api.busy}
              icon={<ReloadOutlined aria-hidden="true" />}
              onClick={api.refreshHistory}
            />
          )}
        </header>
        {!collapsed && (
          <>
            <Button
              block
              icon={<PlusOutlined aria-hidden="true" />}
              disabled={api.busy}
              onClick={() => select('')}
            >
              新建对话
            </Button>
            <Input
              prefix={<SearchOutlined aria-hidden="true" />}
              aria-label="搜索会话"
              placeholder="搜索会话"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              allowClear
            />
            <Select
              aria-label="会话状态筛选"
              value={filter}
              onChange={setFilter}
              options={[
                { value: 'all', label: '全部状态' },
                { value: 'awaiting_op', label: '待审批' },
                { value: 'running', label: '处理中' },
                { value: 'idle', label: '已就绪' },
              ]}
            />
            <Select
              aria-label="会话时间范围"
              value={timeRange}
              onChange={setTimeRange}
              options={[
                { value: 0, label: '全部时间' },
                { value: 7, label: '最近 7 天' },
                { value: 30, label: '最近 30 天' },
              ]}
            />
            <div className="history-entries">
              {api.history.status === 'loading' ? (
                <Spin aria-label="正在读取会话列表" />
              ) : api.history.status === 'error' ? (
                <Alert
                  type="error"
                  showIcon
                  title="读取会话列表失败"
                  description={api.history.message}
                  action={
                    <Button size="small" onClick={api.refreshHistory}>
                      重试
                    </Button>
                  }
                />
              ) : (
                <>
                  {groups.map((group) => (
                    <div className="history-group" key={group.label}>
                      <span className="eyebrow">{group.label}</span>
                      {group.items.map((c) => (
                        <button
                          key={c.session_id}
                          disabled={api.busy}
                          className={c.session_id === api.activeId ? 'active' : ''}
                          onClick={() => select(c.session_id)}
                        >
                          <strong>{c.title}</strong>
                          <span>
                            {dateLabel(c.updated_at)}
                            <i
                              className={`chat-status ${c.status === 'awaiting_op' ? 'pending' : c.status === 'running' ? 'running' : ''}`}
                            />
                            {statusNames[c.status]}
                          </span>
                        </button>
                      ))}
                    </div>
                  ))}
                  {!chats.length && (
                    <Empty
                      image={Empty.PRESENTED_IMAGE_SIMPLE}
                      description={api.history.value.length ? '没有匹配的会话' : '当前项目暂无会话'}
                    />
                  )}
                </>
              )}
            </div>
          </>
        )}
      </aside>
      <section className="ai-conversation">
        <header className="ai-chat-heading">
          <div>
            <h2>{chat?.title ?? (api.activeId ? '会话详情' : '新对话')}</h2>
            <span className="muted">
              {api.busy ? '正在接收回复' : chat ? statusNames[chat.status] : '当前项目的 AI 会话'}
            </span>
          </div>
          <div className="ai-chat-actions">
            <Tag>后端会话</Tag>
            <Tooltip title="后端暂未提供会话重命名接口">
              <span>
                <Button
                  type="text"
                  size="small"
                  aria-label="重命名会话"
                  disabled
                  icon={<EditOutlined aria-hidden="true" />}
                />
              </span>
            </Tooltip>
            <Tooltip title="后端暂未提供会话删除接口">
              <span>
                <Button
                  type="text"
                  size="small"
                  aria-label="删除会话"
                  disabled
                  icon={<DeleteOutlined aria-hidden="true" />}
                />
              </span>
            </Tooltip>
            <Button
              type="text"
              size="small"
              aria-label="刷新当前会话"
              disabled={!api.activeId || api.busy}
              icon={<ReloadOutlined aria-hidden="true" />}
              onClick={api.refreshDetail}
            />
          </div>
        </header>
        {api.error && (
          <Alert
            className="ai-session-notice"
            type="error"
            showIcon
            title="本轮请求失败"
            description={api.error}
          />
        )}
        {api.detail?.status === 'loading' && (
          <Spin className="ai-session-notice" aria-label="正在读取会话详情" />
        )}
        {api.detail?.status === 'error' && (
          <Alert
            className="ai-session-notice"
            type="error"
            showIcon
            title="读取会话详情失败"
            description={api.detail.message}
            action={
              <Button size="small" onClick={api.refreshDetail}>
                重试
              </Button>
            }
          />
        )}
        {chat?.status === 'awaiting_op' && !api.busy && (
          <Alert
            className="ai-session-notice"
            type="warning"
            showIcon
            title="当前会话有待审批操作；继续提问会作废尚未处理的操作。"
          />
        )}
        {messages.length || api.pending || operations.length ? (
          <>
            <div className="ai-message-list">
              {messages.map(renderMessage)}
              {api.pending && (
                <>
                  {api.pending.prompt && (
                    <article className="ai-message ai-message-user">
                      <span className="message-author">你</span>
                      <div className="ai-message-text">{api.pending.prompt}</div>
                    </article>
                  )}
                  {(api.pending.answer || api.pending.thinking || api.pending.tools.length > 0) && (
                    <article className="ai-message ai-message-assistant">
                      <span className="message-author">STSD 助手</span>
                      <div className="ai-message-text">{api.pending.answer}</div>
                      {api.pending.thinking && (
                        <Collapse
                          className="workflow-card"
                          items={[
                            {
                              key: 'thinking',
                              label: '处理过程',
                              children: (
                                <div className="ai-message-text">{api.pending.thinking}</div>
                              ),
                            },
                          ]}
                        />
                      )}
                      {api.pending.tools.map((call) => (
                        <Tag key={call.tool_call_id}>调用工具：{call.name}</Tag>
                      ))}
                    </article>
                  )}
                </>
              )}
              {operations.map((op) => (
                <Button
                  key={op.operation_id}
                  type="link"
                  onClick={() => setOperationId(op.operation_id)}
                >
                  {operationNames[op.kind] ?? op.kind} · {operationStatus(op)}
                </Button>
              ))}
              {api.busy && <Spin size="small" aria-label="正在生成回复" />}
              <div ref={end} />
            </div>
            {composer}
          </>
        ) : api.detail?.status === 'loading' || api.detail?.status === 'error' ? (
          <div className="ai-empty">{composer}</div>
        ) : (
          <div className="ai-empty">
            <CatIcon />
            <h1>今天想一起梳理什么？</h1>
            <p className="muted">输入第一条消息后创建会话。</p>
            {composer}
          </div>
        )}
      </section>
      <AgentOperationDrawer
        operation={operation}
        onClose={() => setOperationId('')}
        busy={api.busy}
        canDecide={!!operation && api.canDecide(operation.operation_id)}
        requestError={api.error}
        onDecide={(id, decision) => {
          void api.decide(id, decision)
        }}
      />
    </div>
  )
}
