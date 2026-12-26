import { useEffect, useRef, useState } from 'react'
import { copyText } from '../utils/browser'
import {
  Alert,
  App,
  Button,
  Collapse,
  Empty,
  Input,
  Popover,
  Select,
  Spin,
  Tag,
  Tooltip,
} from 'antd'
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
import ApprovalPanel from '../components/ApprovalPanel'
import MarkdownText from '../components/MarkdownText'
import ReferencePicker from '../features/agent/ReferencePicker'
import ReferenceTag from '../features/agent/ReferenceTag'
import {
  contextReferenceKey,
  pickedReferenceKey,
  pickedReferenceTitle,
  toContextReference,
  type PickedReference,
} from '../features/agent/references'
import { useAgentFocus, useAgentUnread, useDocumentVisible } from '../features/agent/unread'
import { useAgentSessions } from '../features/agent/useAgentSessions'
import WorkflowStep from '../features/agent/WorkflowStep'
import type { AgentMessage, SessionStatus, SessionView, ToolCall } from '../features/agent/types'
import type { Preferences, ProjectWorkspace } from '../types/platform'

const statusNames: Record<SessionStatus, string> = {
  idle: '已就绪',
  running: '处理中',
  awaiting_op: '待审批',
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
  active = true,
}: {
  project: ProjectWorkspace
  preferences: Preferences
  actorId: string
  onReference: (id: string) => void
  initialSessionId?: string
  onReply?: (session: SessionView) => void
  active?: boolean
}) {
  const api = useAgentSessions(project.id, actorId, initialSessionId, onReply)
  const [query, setQuery] = useState(''),
    [filter, setFilter] = useState('all'),
    [timeRange, setTimeRange] = useState(0)
  const [collapsed, setCollapsed] = useState(false),
    [input, setInput] = useState(''),
    [references, setReferences] = useState<PickedReference[]>([]),
    [operationId, setOperationId] = useState(''),
    [pinnedTurn, setPinnedTurn] = useState(''),
    [hoverTurn, setHoverTurn] = useState<{ sessionId: string; index: number } | null>(null)
  const { message } = App.useApp()
  const unread = useAgentUnread(project.id, actorId)
  const visible = useDocumentVisible()
  const pendingUser = useRef<HTMLElement>(null)
  const approvalAnchor = useRef<HTMLDivElement>(null)
  const [sentAt, setSentAt] = useState(0)
  useAgentFocus(project.id, actorId, api.activeId, visible && active)
  const chat =
    api.detail?.status === 'ready' && api.detail.value.session_id === api.activeId
      ? api.detail.value
      : undefined
  const messages = chat?.messages ?? []
  const turns = messages.filter((entry) => entry.role === 'user')
  const lastUserId = turns.at(-1)?.message_id ?? ''
  const messageNodes = useRef(new Map<string, HTMLElement>())
  const dashNodes = useRef<(HTMLButtonElement | null)[]>([])
  const railRef = useRef<HTMLElement>(null)
  const messageListRef = useRef<HTMLDivElement>(null)
  const scrolledSession = useRef('')
  const pinnedIndex = turns.findIndex((turn) => turn.message_id === pinnedTurn)
  const hoverIndex = hoverTurn && hoverTurn.sessionId === api.activeId ? hoverTurn.index : -1
  const activeTurn = turns[hoverIndex] ?? turns[pinnedIndex >= 0 ? pinnedIndex : turns.length - 1]
  const toolResults = new Map<string, string>()
  for (const entry of messages)
    if (entry.role === 'tool' && entry.tool_call_id)
      toolResults.set(entry.tool_call_id, entry.content)
  const operations = [...(chat?.operations ?? []), ...(api.pending?.operations ?? [])].filter(
    (item) => item.status === 'pending',
  )
  const operation = operations.find((item) => item.operation_id === operationId)
  const blocked = api.busy || !actorId || (!!api.activeId && (!chat || chat.status === 'running'))
  const runningHere = api.busy && (!api.activeId || api.runningSessionId === api.activeId)
  useEffect(() => {
    if (!sentAt || !api.pending?.prompt) return
    pendingUser.current?.scrollIntoView({ block: 'start', behavior: 'instant' })
  }, [sentAt, api.pending?.prompt])
  useEffect(() => {
    if (!chat || !lastUserId || scrolledSession.current === api.activeId) return
    scrolledSession.current = api.activeId
    const frame = requestAnimationFrame(() => {
      messageNodes.current.get(lastUserId)?.scrollIntoView({ block: 'start', behavior: 'instant' })
    })
    return () => cancelAnimationFrame(frame)
  }, [api.activeId, chat, lastUserId])
  useEffect(() => {
    if (!operations.length || api.busy) return
    const frame = requestAnimationFrame(() => {
      approvalAnchor.current?.scrollIntoView({ block: 'nearest', behavior: 'instant' })
    })
    return () => cancelAnimationFrame(frame)
  }, [api.activeId, operations.length, api.busy])
  useEffect(() => {
    function handle(event: PointerEvent) {
      const rail = railRef.current
      const list = messageListRef.current
      if (!rail || !list) return
      const target = event.target
      if (target instanceof Element && target.closest('.ai-turn-popover')) return
      const rect = rail.getBoundingClientRect()
      const listRect = list.getBoundingClientRect()
      const horizontal =
        event.clientX < rect.left
          ? rect.left - event.clientX
          : event.clientX > rect.right
            ? event.clientX - rect.right
            : 0
      const top = Math.min(listRect.top, rect.top)
      const bottom = Math.max(listRect.bottom, rect.bottom)
      if (horizontal > 80 || event.clientY < top || event.clientY > bottom) {
        setHoverTurn((current) => (current ? null : current))
        return
      }
      let nearest = -1
      let nearestDistance = Number.POSITIVE_INFINITY
      dashNodes.current.forEach((node, index) => {
        if (!node || index >= turns.length) return
        const box = node.getBoundingClientRect()
        const distance = Math.abs(event.clientY - (box.top + box.height / 2))
        if (distance < nearestDistance) {
          nearestDistance = distance
          nearest = index
        }
      })
      if (nearest < 0) return
      setHoverTurn((current) =>
        current?.sessionId === api.activeId && current.index === nearest
          ? current
          : { sessionId: api.activeId, index: nearest },
      )
    }
    function clear() {
      setHoverTurn(null)
    }
    window.addEventListener('pointermove', handle, { passive: true })
    window.addEventListener('blur', clear)
    return () => {
      window.removeEventListener('pointermove', handle)
      window.removeEventListener('blur', clear)
    }
  }, [api.activeId, turns.length])
  async function send() {
    const originalInput = input
    const prompt = originalInput.trim()
    if (!prompt || blocked) return
    const sentReferences = references
    setInput('')
    setReferences([])
    setSentAt((value) => value + 1)
    const outcome = await api.send(prompt, sentReferences.map(toContextReference))
    if (!outcome.accepted) {
      setInput(originalInput)
      setReferences(sentReferences)
    }
  }
  function select(id: string) {
    api.select(id)
    setInput('')
    setReferences([])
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
        (filter === 'all' ||
          (c.session_id === api.runningSessionId ? 'running' : c.status) === filter) &&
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
    if (entry.role === 'tool') return null
    const toolCalls: ToolCall[] = entry.tool_calls ?? []
    if (entry.role === 'assistant' && !entry.content && !toolCalls.length) return null
    const workflowOnly = entry.role === 'assistant' && !entry.content && toolCalls.length > 0
    return (
      <article
        key={entry.message_id}
        ref={
          entry.role === 'user'
            ? (node) => {
                if (node) messageNodes.current.set(entry.message_id, node)
                else messageNodes.current.delete(entry.message_id)
              }
            : undefined
        }
        className={`ai-message ai-message-${entry.role}${workflowOnly ? ' ai-message-workflow' : ''}`}
      >
        {entry.role === 'assistant' ? (
          entry.content ? (
            <MarkdownText className="ai-message-markdown" text={entry.content} />
          ) : null
        ) : (
          <div className="ai-message-text">{entry.content}</div>
        )}
        {!!entry.references?.length && (
          <div className="message-references">
            {entry.references.map((ref, i) => (
              <ReferenceTag
                key={`${contextReferenceKey(ref)}-${i}`}
                projectId={project.id}
                reference={ref}
                onClick={
                  ref.kind === 'task_run' ? () => onReference(`run:${ref.target_id}`) : undefined
                }
              />
            ))}
          </div>
        )}
        {!!toolCalls.length && (
          <div className="ai-workflow-steps">
            {toolCalls.map((call) => (
              <WorkflowStep
                key={call.call_id}
                name={call.name}
                arguments={call.arguments}
                result={toolResults.get(call.call_id)}
              />
            ))}
          </div>
        )}
        {entry.role === 'assistant' && entry.content && (
          <Button
            type="text"
            size="small"
            icon={<CopyOutlined aria-hidden="true" />}
            onClick={() => {
              void copyText(entry.content).then((ok) =>
                ok
                  ? message.success('已复制回复')
                  : message.error('浏览器不允许复制，请手动选择文本'),
              )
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
      {references.length > 0 && (
        <div className="reference-chips">
          {references.map((reference) => (
            <Tag
              key={pickedReferenceKey(reference)}
              icon={<LinkOutlined aria-hidden="true" />}
              closable={!api.busy}
              onClose={() =>
                setReferences((current) =>
                  current.filter(
                    (item) => pickedReferenceKey(item) !== pickedReferenceKey(reference),
                  ),
                )
              }
            >
              {pickedReferenceTitle(reference)}
            </Tag>
          ))}
        </div>
      )}
      <Input.TextArea
        aria-label="AI 会话输入"
        value={input}
        onChange={(e) => setInput(e.target.value)}
        readOnly={api.busy}
        autoSize={{ minRows: 2, maxRows: 5 }}
        placeholder={
          api.busy && !runningHere
            ? '其它会话正在生成回复，完成后可继续提问'
            : api.busy
              ? '正在生成回复…'
              : '描述需求，或从提示词配置开始…'
        }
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
        <ReferencePicker
          projectId={project.id}
          value={references}
          onChange={setReferences}
          disabled={blocked}
        />
        <Button
          type="primary"
          shape="circle"
          aria-label="发送 AI 消息"
          icon={<ArrowUpOutlined aria-hidden="true" />}
          loading={api.busy}
          disabled={!api.busy && (blocked || !input.trim())}
          onClick={() => void send()}
        />
      </div>
      {!actorId && <p className="muted ai-offline-note">请先登录后使用 AI 会话。</p>}
    </div>
  )
  return (
    <div
      className={`ai-page glass-card ${collapsed ? 'history-collapsed' : ''}`}
      style={active ? undefined : { display: 'none' }}
      aria-hidden={!active || undefined}
    >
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
                      {group.items.map((c) => {
                        const status = c.session_id === api.runningSessionId ? 'running' : c.status
                        return (
                          <button
                            key={c.session_id}
                            className={c.session_id === api.activeId ? 'active' : ''}
                            onClick={() => select(c.session_id)}
                          >
                            <strong>{c.title}</strong>
                            <span>
                              {unread.has(c.session_id) && (
                                <i
                                  className="chat-unread"
                                  role="img"
                                  aria-label="未读回复"
                                  title="未读回复"
                                />
                              )}
                              {dateLabel(c.updated_at)}
                              <i
                                className={`chat-status ${status === 'awaiting_op' ? 'pending' : status === 'running' ? 'running' : ''}`}
                              />
                              {statusNames[status]}
                            </span>
                          </button>
                        )
                      })}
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
              {runningHere
                ? '正在接收回复'
                : chat
                  ? statusNames[chat.status]
                  : api.busy
                    ? '其它会话正在生成回复'
                    : '当前项目的 AI 会话'}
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
              onClick={() => api.refreshDetail()}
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
              <Button size="small" onClick={() => api.refreshDetail()}>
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
        {chat?.status === 'running' && !api.busy && (
          <Alert
            className="ai-session-notice"
            type="info"
            showIcon
            title="该会话正在后台处理中，状态将自动同步。"
            action={
              <Button size="small" loading={api.cancelling} onClick={() => void api.cancel()}>
                停止 / 解锁
              </Button>
            }
          />
        )}
        {messages.length || api.pending || operations.length ? (
          <>
            {turns.length > 1 && (
              <Popover
                arrow={false}
                placement="rightTop"
                autoAdjustOverflow={false}
                mouseEnterDelay={0}
                mouseLeaveDelay={0.15}
                motion={{ motionName: '' }}
                classNames={{ root: 'ai-turn-popover' }}
                onOpenChange={(open) => {
                  if (!open) setHoverTurn(null)
                }}
                content={
                  activeTurn ? (
                    <div className="ai-turn-preview">
                      <p>{activeTurn.content}</p>
                      {!!activeTurn.references?.length && (
                        <div className="message-references">
                          {activeTurn.references.map((ref, index) => (
                            <ReferenceTag
                              key={`${contextReferenceKey(ref)}-${index}`}
                              projectId={project.id}
                              reference={ref}
                            />
                          ))}
                        </div>
                      )}
                    </div>
                  ) : null
                }
              >
                <nav ref={railRef} className="ai-turn-rail" aria-label="提问导航">
                  {turns.map((turn, index) => {
                    const distance = hoverIndex >= 0 ? Math.abs(index - hoverIndex) : 99
                    const width =
                      distance === 0 ? 30 : distance === 1 ? 22 : distance === 2 ? 16 : 10
                    return (
                      <button
                        key={turn.message_id}
                        ref={(node) => {
                          dashNodes.current[index] = node
                        }}
                        type="button"
                        className={`ai-turn-dash level-${Math.min(distance, 3)}${turn.message_id === pinnedTurn ? ' pinned' : ''}`}
                        aria-label={`跳转到提问：${turn.content.slice(0, 40)}`}
                        onClick={() => {
                          setPinnedTurn(turn.message_id)
                          messageNodes.current
                            .get(turn.message_id)
                            ?.scrollIntoView({ block: 'start', behavior: 'smooth' })
                        }}
                      >
                        <span className="ai-turn-bar" style={{ width }} />
                      </button>
                    )
                  })}
                </nav>
              </Popover>
            )}
            <div ref={messageListRef} className="ai-message-list">
              {messages.map(renderMessage)}
              {api.pending && (
                <>
                  {api.pending.prompt && (
                    <article ref={pendingUser} className="ai-message ai-message-user">
                      <div className="ai-message-text">{api.pending.prompt}</div>
                      {!!api.pending.references.length && (
                        <div className="message-references">
                          {api.pending.references.map((reference, index) => (
                            <ReferenceTag
                              key={`${contextReferenceKey(reference)}-${index}`}
                              projectId={project.id}
                              reference={reference}
                            />
                          ))}
                        </div>
                      )}
                    </article>
                  )}
                  {(api.pending.answer || api.pending.thinking || api.pending.tools.length > 0) && (
                    <article className="ai-message ai-message-assistant">
                      {api.pending.answer && (
                        <MarkdownText className="ai-message-markdown" text={api.pending.answer} />
                      )}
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
                      {!!api.pending.tools.length && (
                        <div className="ai-workflow-steps">
                          {api.pending.tools.map((call) => (
                            <WorkflowStep
                              key={call.tool_call_id}
                              name={call.name}
                              arguments={JSON.stringify(call.arguments)}
                            />
                          ))}
                        </div>
                      )}
                    </article>
                  )}
                </>
              )}
              {!!operations.length && (
                <div ref={approvalAnchor}>
                  <ApprovalPanel
                    operations={operations}
                    busy={api.busy}
                    onInspect={setOperationId}
                    onResolve={(decisions) => {
                      void api.resolve(decisions)
                    }}
                  />
                </div>
              )}
              {api.busy && (
                <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                  <Spin size="small" aria-label="正在生成回复" />
                  <Button
                    size="small"
                    type="link"
                    loading={api.cancelling}
                    onClick={() => void api.cancel()}
                  >
                    停止生成
                  </Button>
                </div>
              )}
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
        onResolve={(decisions) => {
          void api.resolve(decisions)
        }}
      />
    </div>
  )
}
