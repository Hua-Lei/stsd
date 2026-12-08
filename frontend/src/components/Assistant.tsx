import { useEffect, useRef, useState } from 'react'
import type { CSSProperties, PointerEvent } from 'react'
import { App, Button, Empty, Input, Modal, Popover, Select, Tooltip } from 'antd'
import {
  ArrowUpOutlined,
  CheckOutlined,
  DeleteOutlined,
  EditOutlined,
  HistoryOutlined,
  MinusOutlined,
  PlusOutlined,
  PushpinOutlined,
  RobotOutlined,
  SendOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import presets from '../mock/assistant.json'
import { useConversations } from '../hooks/useConversations'
import { now, pretty } from '../features/library/workspace'
import type { TestPoint } from '../types/library'
import type { AssistantMode, ChatMessage, Conversation, Proposal } from '../types/assistant'
import { CatIcon } from './Icons'
import { newConversation } from '../features/platform/conversations'

interface Props {
  projectId: string
  allowDock?: boolean
  onReply?: (title: string) => void
  point?: TestPoint
  mode: AssistantMode
  onMode: (mode: AssistantMode) => void
  onWrite: (proposal: Proposal) => boolean
  onUpdate: (id: string) => void
}
export default function Assistant({
  projectId,
  allowDock = true,
  point,
  mode,
  onMode,
  onWrite,
  onUpdate,
  onReply,
}: Props) {
  const { message, modal } = App.useApp()
  const [store, setStore, storageError] = useConversations(projectId)
  const [input, setInput] = useState(''),
    [preset, setPreset] = useState('free'),
    [busy, setBusy] = useState<string[]>([]),
    [historyOpen, setHistoryOpen] = useState(false)
  const [rename, setRename] = useState<Conversation | null>(null),
    [newName, setNewName] = useState(''),
    [position, setPosition] = useState<{ left: number; top: number } | null>(null),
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
    drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null),
    timers = useRef<ReturnType<typeof setTimeout>[]>([])
  const conversation =
    store.conversations.find((c) => c.id === store.activeId) ?? store.conversations[0]
  const isBusy = !!conversation && busy.includes(conversation.id)
  useEffect(() => () => timers.current.forEach(clearTimeout), [])
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [conversation?.messages.length, isBusy, mode])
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
    const next = newConversation()
    setStore((current) => ({
      ...current,
      activeId: next.id,
      conversations: [next, ...current.conversations],
    }))
    setInput('')
    setPreset('free')
    setHistoryOpen(false)
    if (mode === 'minimized') onMode('floating')
  }
  function append(id: string, entry: ChatMessage) {
    if (entry.role === 'assistant') onReply?.(entry.text.slice(0, 60))
    setStore((current) => ({
      ...current,
      conversations: current.conversations.map((c) =>
        c.id === id ? { ...c, updatedAt: now(), messages: [...c.messages, entry] } : c,
      ),
    }))
  }
  function send() {
    const text = input.trim()
    if (!text || isBusy) return
    let session = conversation
    if (!session) {
      session = newConversation()
      setStore((current) => ({
        ...current,
        activeId: session!.id,
        conversations: [session!, ...current.conversations],
      }))
    }
    const id = session.id,
      snapshot = point ? structuredClone(point) : undefined,
      selectedPreset = preset
    setStore((current) => ({
      ...current,
      conversations: current.conversations.map((c) =>
        c.id === id
          ? {
              ...c,
              title: c.messages.length === 0 ? text.replace(/请|「|」/g, '').slice(0, 18) : c.title,
              updatedAt: now(),
            }
          : c,
      ),
    }))
    append(id, { id: crypto.randomUUID(), role: 'user', text })
    setInput('')
    setBusy((ids) => [...ids, id])
    timers.current.push(
      setTimeout(() => {
        if (!snapshot)
          append(id, {
            id: crypto.randomUUID(),
            role: 'assistant',
            text: '请先在左侧选择一个用例，我会根据当前用例生成本地示例建议。',
          })
        else if (selectedPreset === 'review')
          append(id, {
            id: crypto.randomUUID(),
            role: 'assistant',
            text: `「${snapshot.name}」目前包含请求与响应断言。建议关注分页边界、空结果及错误响应。本条为本地预设审阅回复，不会修改用例。`,
          })
        else {
          const json = structuredClone(snapshot.json),
            assertions = Array.isArray(json.assertions) ? json.assertions : []
          const assertion =
            selectedPreset === 'error'
              ? { field: 'error.message', type: 'string' }
              : { field: 'data.total', type: 'number' }
          json.assertions = assertions.some((item) => pretty(item) === pretty(assertion))
            ? assertions
            : [...assertions, assertion]
          append(id, {
            id: crypto.randomUUID(),
            role: 'assistant',
            text: `已为「${snapshot.name}」准备${selectedPreset === 'error' ? '错误响应' : '返回结构'}断言。你可以选择写入，并在用例上查看前后差异。`,
            proposal: {
              pointId: snapshot.id,
              revision: snapshot.revision,
              base: pretty(snapshot.json),
              json,
              name: snapshot.name,
              frozen: snapshot.status === 'frozen',
            },
          })
        }
        setBusy((ids) => ids.filter((item) => item !== id))
      }, 650),
    )
  }
  function apply(entry: ChatMessage) {
    if (!entry.proposal || !conversation) return
    const write = () => {
      if (onWrite(entry.proposal!)) {
        setStore((current) => ({
          ...current,
          conversations: current.conversations.map((c) =>
            c.id === conversation.id
              ? {
                  ...c,
                  messages: c.messages.map((m) =>
                    m.id === entry.id ? { ...m, applied: true } : m,
                  ),
                }
              : c,
          ),
        }))
        void message.success('已写入用例，更新提示点已出现')
      }
    }
    if (entry.proposal.frozen)
      modal.confirm({
        title: '新建修订并写入？',
        content: '此用例已冻结，将创建新的草稿修订，原冻结版本保持只读。',
        okText: '新建修订并写入',
        onOk: write,
      })
    else write()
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
    const dx = event.clientX - current.x
    const dy = event.clientY - current.y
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
  const history = (
    <div className="conversation-history">
      <div className="conversation-history-heading">
        <strong>会话记录</strong>
        <Button
          type="text"
          size="small"
          icon={<PlusOutlined aria-hidden="true" />}
          onClick={create}
        >
          新建
        </Button>
      </div>
      {store.conversations.length ? (
        store.conversations.map((c) => (
          <div
            className={`conversation-item ${c.id === conversation?.id ? 'active' : ''}`}
            key={c.id}
          >
            <button
              className="conversation-select"
              onClick={() => {
                setStore((current) => ({ ...current, activeId: c.id }))
                setHistoryOpen(false)
                setInput('')
              }}
            >
              <strong>{c.title}</strong>
              <span>
                {c.updatedAt.slice(5, 16)} · {c.messages.filter((m) => m.role === 'user').length}{' '}
                条消息
              </span>
            </button>
            <Button
              type="text"
              size="small"
              aria-label={`重命名会话 ${c.title}`}
              icon={<EditOutlined aria-hidden="true" />}
              onClick={() => {
                setRename(c)
                setNewName(c.title)
                setHistoryOpen(false)
              }}
            />
            <Button
              type="text"
              size="small"
              aria-label={`删除会话 ${c.title}`}
              icon={<DeleteOutlined aria-hidden="true" />}
              onClick={() =>
                modal.confirm({
                  title: '删除这个本地会话？',
                  content: c.title,
                  okButtonProps: { danger: true },
                  onOk: () =>
                    setStore((current) => {
                      const remaining = current.conversations.filter((item) => item.id !== c.id)
                      return {
                        ...current,
                        conversations: remaining,
                        activeId:
                          current.activeId === c.id ? (remaining[0]?.id ?? '') : current.activeId,
                      }
                    }),
                })
              }
            />
          </div>
        ))
      ) : (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无会话" />
      )}
    </div>
  )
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
                随时一起完善用例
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
            <Popover
              content={history}
              trigger="click"
              placement="bottomRight"
              open={historyOpen}
              onOpenChange={setHistoryOpen}
            >
              <Button type="text" size="small" icon={<HistoryOutlined aria-hidden="true" />}>
                会话记录
              </Button>
            </Popover>
            <span className="session-title">{conversation?.title ?? '新对话'}</span>
            <Button
              type="text"
              size="small"
              aria-label="新建对话"
              icon={<PlusOutlined aria-hidden="true" />}
              onClick={create}
            />
          </div>
          <div className="assistant-context">
            <FileContext name={point?.name} />
            <span>{storageError ? '无法自动保存' : '自动保存'}</span>
          </div>
          <div className="chat-messages">
            {!conversation?.messages.length && (
              <div className="assistant-welcome">
                <CatIcon />
                <h3>从一个想法开始</h3>
                <p>
                  一起检查请求、补充断言，
                  <br />
                  让每个用例更完整。
                </p>
                <button
                  onClick={() => {
                    setPreset('complete')
                    setInput(presets.presets[0].text.replace('{name}', point?.name ?? '当前用例'))
                  }}
                >
                  <ThunderboltOutlined aria-hidden="true" />
                  补充当前用例的断言 <ArrowUpOutlined aria-hidden="true" />
                </button>
              </div>
            )}
            {conversation?.messages.map((entry) => (
              <div key={entry.id} className={`chat-message chat-${entry.role}`}>
                <span className="message-author">{entry.role === 'user' ? '你' : '用例助手'}</span>
                <p>{entry.text}</p>
                {entry.proposal && (
                  <div className="proposal-card">
                    <CodeProposal />
                    <span>
                      {entry.proposal.name} · r{entry.proposal.revision}
                    </span>
                    {entry.applied ? (
                      <Button
                        size="small"
                        type="text"
                        icon={<CheckOutlined aria-hidden="true" />}
                        onClick={() => onUpdate(entry.proposal!.pointId)}
                      >
                        查看写入更新
                      </Button>
                    ) : (
                      <Button
                        size="small"
                        icon={<EditOutlined aria-hidden="true" />}
                        onClick={() => apply(entry)}
                      >
                        {entry.proposal.frozen ? '新建修订并写入' : '写入当前用例'}
                      </Button>
                    )}
                  </div>
                )}
              </div>
            ))}
            {isBusy && (
              <div className="assistant-thinking">
                <i />
                <i />
                <i />
                <span>正在准备示例建议</span>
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
                options={[
                  { value: 'free', label: '自由输入' },
                  ...presets.presets.map((p) => ({ value: p.id, label: p.name })),
                ]}
                onChange={(id) => {
                  setPreset(id)
                  const found = presets.presets.find((p) => p.id === id)
                  if (found) setInput(found.text.replace('{name}', point?.name ?? '当前用例'))
                }}
              />
            </div>
            <div className="message-input">
              <Input.TextArea
                aria-label="输入助手消息"
                autoSize={{ minRows: 2, maxRows: 5 }}
                value={input}
                placeholder="输入需求，或选择提示词配置…"
                onChange={(event) => setInput(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault()
                    send()
                  }
                }}
              />
              <div>
                <span>Enter 发送 · Shift + Enter 换行</span>
                <Button
                  type="primary"
                  size="small"
                  aria-label="发送助手消息"
                  loading={isBusy}
                  disabled={!input.trim()}
                  icon={<SendOutlined aria-hidden="true" />}
                  onClick={send}
                >
                  发送
                </Button>
              </div>
            </div>
            <p className="assistant-disclaimer">
              <RobotOutlined aria-hidden="true" />
              本地演示回复，不调用模型服务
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
          <button className="cat-plus" aria-label="小猫新建对话" onClick={create}>
            <PlusOutlined aria-hidden="true" />
          </button>
        </Tooltip>
      </div>
      <Modal
        title="重命名会话"
        open={!!rename}
        onCancel={() => setRename(null)}
        okButtonProps={{ disabled: !newName.trim() }}
        onOk={() => {
          setStore((current) => ({
            ...current,
            conversations: current.conversations.map((c) =>
              c.id === rename?.id ? { ...c, title: newName.trim() } : c,
            ),
          }))
          setRename(null)
        }}
      >
        <Input
          aria-label="会话名称"
          maxLength={40}
          value={newName}
          onChange={(event) => setNewName(event.target.value)}
        />
      </Modal>
    </>
  )
}
function FileContext({ name }: { name?: string }) {
  return (
    <span className="assistant-bound-case">
      <span className="context-dot" />
      {name ?? '尚未选择用例'}
    </span>
  )
}
function CodeProposal() {
  return <span className="code-proposal-icon">{'{}'}</span>
}
