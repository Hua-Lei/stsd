import { useEffect, useRef, useState } from 'react'
import type { CSSProperties, PointerEvent } from 'react'
import { Alert, App, Button, Collapse, Input, Select, Spin, Tag, Tooltip } from 'antd'
import {
  CopyOutlined,
  MinusOutlined,
  PlusOutlined,
  PushpinOutlined,
  ReloadOutlined,
  SendOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import { useAgentConversation } from '../features/agent/useAgentConversation'
import { operationNames, operationStatus } from '../features/agent/presentation'
import type { SessionView } from '../features/agent/types'
import type { AssistantMode } from '../types/assistant'
import type { Preferences } from '../types/platform'
import AgentOperationDrawer from './AgentOperationDrawer'
import { CatIcon } from './Icons'

interface Props {
  projectId?: string
  projectName?: string
  actorId: string
  prompts: Preferences['promptTemplates']
  allowDock?: boolean
  mode: AssistantMode
  onMode: (mode: AssistantMode) => void
  onReply?: (session: SessionView) => void
}
export default function Assistant({
  projectId,
  projectName,
  actorId,
  prompts,
  allowDock = true,
  mode,
  onMode,
  onReply,
}: Props) {
  const api = useAgentConversation(projectId ?? '', actorId, onReply)
  const { message } = App.useApp()
  const [input, setInput] = useState(''),
    [preset, setPreset] = useState('free'),
    [operationId, setOperationId] = useState('')
  const [position, setPosition] = useState<{ left: number; top: number } | null>(null),
    [launcherPosition, setLauncherPosition] = useState<{ left: number; top: number } | null>(null),
    [launcherDragging, setLauncherDragging] = useState(false)
  const panel = useRef<HTMLElement>(null),
    launcherDock = useRef<HTMLDivElement>(null),
    launcherDrag = useRef<{
      pointerId: number
      x: number
      y: number
      left: number
      top: number
      moved: boolean
    } | null>(null),
    suppressLauncherClick = useRef(false),
    end = useRef<HTMLDivElement>(null),
    drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null)
  const chat = api.detail?.status === 'ready' ? api.detail.value : undefined
  const operations = [...(chat?.operations ?? []), ...(api.pending?.operations ?? [])]
  const operation = operations.find((op) => op.operation_id === operationId)
  const blocked =
    api.busy || !actorId || !projectId || (!!api.activeId && (!chat || chat.status === 'running'))
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [chat?.messages.length, api.pending?.answer, mode, api.busy])
  useEffect(() => {
    const clamp = () => {
      setPosition((current) =>
        current
          ? {
              left: Math.min(
                current.left,
                Math.max(12, innerWidth - (panel.current?.offsetWidth ?? 400) - 12),
              ),
              top: Math.min(
                current.top,
                Math.max(72, innerHeight - (panel.current?.offsetHeight ?? 450) - 12),
              ),
            }
          : null,
      )
      setLauncherPosition((current) =>
        current ? clampLauncherPosition(current.left, current.top) : null,
      )
    }
    window.addEventListener('resize', clamp)
    return () => window.removeEventListener('resize', clamp)
  }, [])
  function create() {
    if (api.busy) return
    api.select('')
    setInput('')
    setPreset('free')
    setOperationId('')
    if (mode === 'minimized') onMode('floating')
  }
  async function send() {
    const prompt = input.trim()
    if (!prompt || blocked) return
    const outcome = await api.send(prompt)
    if (outcome.accepted) setInput('')
  }
  function pointerDown(event: PointerEvent<HTMLElement>) {
    if (mode !== 'floating' || (event.target as HTMLElement).closest('button, input, .ant-select'))
      return
    const rect = panel.current!.getBoundingClientRect()
    drag.current = { x: event.clientX, y: event.clientY, left: rect.left, top: rect.top }
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  function pointerMove(event: PointerEvent<HTMLElement>) {
    if (!drag.current || !panel.current) return
    setPosition({
      left: Math.max(
        12,
        Math.min(
          innerWidth - panel.current.offsetWidth - 12,
          drag.current.left + event.clientX - drag.current.x,
        ),
      ),
      top: Math.max(
        66,
        Math.min(
          innerHeight - panel.current.offsetHeight - 12,
          drag.current.top + event.clientY - drag.current.y,
        ),
      ),
    })
  }
  function clampLauncherPosition(left: number, top: number) {
    return {
      left: Math.max(8, Math.min(innerWidth - (launcherDock.current?.offsetWidth ?? 58) - 8, left)),
      top: Math.max(8, Math.min(innerHeight - (launcherDock.current?.offsetHeight ?? 60) - 8, top)),
    }
  }
  function launcherPointerDown(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 || !launcherDock.current) return
    const rect = launcherDock.current.getBoundingClientRect()
    suppressLauncherClick.current = false
    launcherDrag.current = {
      pointerId: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      left: rect.left,
      top: rect.top,
      moved: false,
    }
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  function launcherPointerMove(event: PointerEvent<HTMLButtonElement>) {
    const current = launcherDrag.current
    if (!current || current.pointerId !== event.pointerId) return
    const dx = event.clientX - current.x,
      dy = event.clientY - current.y
    if (!current.moved && Math.hypot(dx, dy) < 4) return
    current.moved = true
    setLauncherDragging(true)
    setLauncherPosition(clampLauncherPosition(current.left + dx, current.top + dy))
  }
  function launcherPointerUp(event: PointerEvent<HTMLButtonElement>) {
    const current = launcherDrag.current
    if (!current || current.pointerId !== event.pointerId) return
    suppressLauncherClick.current = current.moved
    launcherDrag.current = null
    setLauncherDragging(false)
    event.currentTarget.releasePointerCapture(event.pointerId)
  }
  const floatingStyle: CSSProperties =
    mode === 'floating' && position
      ? { left: position.left, top: position.top, right: 'auto', bottom: 'auto' }
      : {}
  return (
    <>
      {mode !== 'minimized' && (
        <section
          ref={panel}
          className={`glass-card assistant-panel assistant-${mode}`}
          style={floatingStyle}
          aria-label="用例助手"
        >
          <header
            className="assistant-heading"
            onPointerDown={pointerDown}
            onPointerMove={pointerMove}
            onPointerUp={() => {
              drag.current = null
            }}
            onPointerCancel={() => {
              drag.current = null
            }}
          >
            <span className="assistant-avatar">
              <CatIcon />
            </span>
            <div>
              <strong>用例助手</strong>
              <span>
                <i className="online-dot" />
                当前项目的即时对话
              </span>
            </div>
            <div className="assistant-window-actions">
              {allowDock && (
                <Tooltip title={mode === 'docked' ? '恢复浮窗' : '停靠到右侧'}>
                  <Button
                    type="text"
                    size="small"
                    aria-label={mode === 'docked' ? '恢复浮窗' : '停靠右侧栏'}
                    icon={<PushpinOutlined aria-hidden="true" />}
                    onClick={() => {
                      setPosition(null)
                      onMode(mode === 'docked' ? 'floating' : 'docked')
                    }}
                  />
                </Tooltip>
              )}
              <Tooltip title="最小化">
                <Button
                  type="text"
                  size="small"
                  aria-label="最小化助手"
                  icon={<MinusOutlined aria-hidden="true" />}
                  onClick={() => onMode('minimized')}
                />
              </Tooltip>
            </div>
          </header>
          <div className="assistant-sessionbar">
            <span className="session-title">{chat?.title ?? '新对话'}</span>
            <Button
              type="text"
              size="small"
              aria-label="刷新当前对话"
              disabled={!api.activeId || api.busy}
              icon={<ReloadOutlined aria-hidden="true" />}
              onClick={api.refreshDetail}
            />
            <Button
              type="text"
              size="small"
              aria-label="新建对话"
              disabled={api.busy}
              icon={<PlusOutlined aria-hidden="true" />}
              onClick={create}
            />
          </div>
          <div className="assistant-context">
            <span className="assistant-bound-case">
              <span className="context-dot" />
              {projectName ?? '尚未选择项目'}
            </span>
            <span>历史记录在 AI 页查看</span>
          </div>
          <div className="chat-messages">
            {api.error && (
              <Alert type="error" showIcon title="本轮请求失败" description={api.error} />
            )}
            {api.detail?.status === 'loading' && <Spin aria-label="正在回读当前对话" />}
            {api.detail?.status === 'error' && (
              <Alert
                type="error"
                showIcon
                title="当前对话回读失败"
                description={api.detail.message}
                action={
                  <Button size="small" onClick={api.refreshDetail}>
                    重试
                  </Button>
                }
              />
            )}
            {chat?.status === 'awaiting_op' && !api.busy && (
              <Alert type="warning" showIcon title="当前有待审批操作，继续提问会作废未处理操作。" />
            )}
            {!chat?.messages.length && !api.pending && !api.activeId && (
              <div className="assistant-welcome">
                <CatIcon />
                <h3>从一个想法开始</h3>
                <p>输入需求，或选择已配置的提示词。</p>
              </div>
            )}
            {chat?.messages.map((entry) => (
              <div key={entry.message_id} className={`chat-message chat-${entry.role}`}>
                <span className="message-author">
                  {entry.role === 'user' ? '你' : entry.role === 'tool' ? '工具结果' : 'STSD 助手'}
                </span>
                {entry.role === 'tool' ? (
                  <Collapse
                    size="small"
                    items={[
                      {
                        key: entry.message_id,
                        label: `工具结果 · ${entry.tool_call_id ?? ''}`,
                        children: <pre className="approval-code">{entry.content}</pre>,
                      },
                    ]}
                  />
                ) : (
                  <p>{entry.content}</p>
                )}
                {!!entry.tool_calls?.length && (
                  <Collapse
                    size="small"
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
                        .catch(() => message.error('复制失败，请手动选择文本'))
                    }}
                  >
                    复制
                  </Button>
                )}
              </div>
            ))}
            {api.pending && (
              <>
                {api.pending.prompt && (
                  <div className="chat-message chat-user">
                    <span className="message-author">你</span>
                    <p>{api.pending.prompt}</p>
                  </div>
                )}
                {api.pending.answer && (
                  <div className="chat-message chat-assistant">
                    <span className="message-author">STSD 助手</span>
                    <p>{api.pending.answer}</p>
                  </div>
                )}
                {api.pending.thinking && (
                  <Collapse
                    size="small"
                    items={[
                      {
                        key: 'thinking',
                        label: '处理过程',
                        children: <div className="ai-message-text">{api.pending.thinking}</div>,
                      },
                    ]}
                  />
                )}
                {api.pending.tools.map((call) => (
                  <Tag key={call.tool_call_id}>调用工具：{call.name}</Tag>
                ))}
              </>
            )}
            {operations.map((op) => (
              <Button
                key={op.operation_id}
                size="small"
                type="link"
                onClick={() => setOperationId(op.operation_id)}
              >
                {operationNames[op.kind] ?? op.kind} · {operationStatus(op)}
              </Button>
            ))}
            {api.busy && (
              <div className="assistant-thinking">
                <i />
                <i />
                <i />
                <span>正在处理请求</span>
              </div>
            )}
            <div ref={end} />
          </div>
          <div className="assistant-composer">
            <div className="prompt-select">
              <ThunderboltOutlined aria-hidden="true" />
              <span>提示词</span>
              <Select
                variant="borderless"
                size="small"
                aria-label="提示词配置"
                value={preset}
                disabled={api.busy}
                options={[
                  { value: 'free', label: '自由输入' },
                  ...prompts.map((p) => ({ value: p.id, label: p.name })),
                ]}
                onChange={(id) => {
                  setPreset(id)
                  const found = prompts.find((p) => p.id === id)
                  if (found) setInput(found.text.replace('{name}', projectName ?? '当前项目'))
                }}
              />
            </div>
            <div className="message-input">
              <Input.TextArea
                aria-label="输入助手消息"
                autoSize={{ minRows: 2, maxRows: 5 }}
                value={input}
                disabled={api.busy}
                placeholder="输入需求，或选择提示词配置…"
                onChange={(event) => setInput(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault()
                    void send()
                  }
                }}
              />
              <div>
                <span>Enter 发送 · Shift + Enter 换行</span>
                <Button
                  type="primary"
                  size="small"
                  aria-label="发送助手消息"
                  loading={api.busy}
                  disabled={blocked || !input.trim()}
                  icon={<SendOutlined aria-hidden="true" />}
                  onClick={() => void send()}
                >
                  发送
                </Button>
              </div>
            </div>
            <p className="assistant-disclaimer">
              {!actorId
                ? '请先登录后使用 AI 会话。'
                : !projectId
                  ? '请先选择项目。'
                  : '发送后保存到后端，历史记录在 AI 页查看。'}
            </p>
          </div>
        </section>
      )}
      <div
        ref={launcherDock}
        className={`cat-dock ${launcherDragging ? 'is-dragging' : ''}`}
        style={
          launcherPosition ? { ...launcherPosition, right: 'auto', bottom: 'auto' } : undefined
        }
        data-label-side={launcherPosition && launcherPosition.left < 160 ? 'right' : undefined}
      >
        <Tooltip
          title={
            launcherDragging ? undefined : mode === 'minimized' ? '打开用例助手' : '最小化助手'
          }
        >
          <button
            className="cat-launcher"
            aria-label={mode === 'minimized' ? '打开用例助手' : '切换助手窗口'}
            onPointerDown={launcherPointerDown}
            onPointerMove={launcherPointerMove}
            onPointerUp={launcherPointerUp}
            onPointerCancel={() => {
              suppressLauncherClick.current = !!launcherDrag.current?.moved
              launcherDrag.current = null
              setLauncherDragging(false)
            }}
            onLostPointerCapture={() => {
              launcherDrag.current = null
              setLauncherDragging(false)
            }}
            onClick={() => {
              if (suppressLauncherClick.current) {
                suppressLauncherClick.current = false
                return
              }
              onMode(mode === 'minimized' ? 'floating' : 'minimized')
            }}
          >
            <CatIcon />
          </button>
        </Tooltip>
        <Tooltip title="新建对话">
          <button
            className="cat-plus"
            aria-label="小猫新建对话"
            disabled={api.busy}
            onClick={create}
          >
            <PlusOutlined aria-hidden="true" />
          </button>
        </Tooltip>
      </div>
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
    </>
  )
}
