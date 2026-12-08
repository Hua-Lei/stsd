import { useState } from 'react'
import {
  Alert,
  App,
  Button,
  Collapse,
  Drawer,
  Empty,
  Input,
  Modal,
  Select,
  Tag,
  Tooltip,
} from 'antd'
import {
  ArrowUpOutlined,
  CheckOutlined,
  CopyOutlined,
  DeleteOutlined,
  EditOutlined,
  LinkOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  PlusOutlined,
  SearchOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import { CatIcon } from '../components/Icons'
import { useConversations } from '../hooks/useConversations'
import { newConversation } from '../features/platform/conversations'
import type { Conversation } from '../types/assistant'
import type { Preferences, ProjectWorkspace } from '../types/platform'
import { now } from '../features/library/workspace'
export default function AIPage({
  project,
  preferences,
  reference,
  onReference,
}: {
  project: ProjectWorkspace
  preferences: Preferences
  reference?: string
  onReference: (id: string) => void
}) {
  const [store, setStore, storageError] = useConversations(project.id),
    [query, setQuery] = useState(''),
    [filter, setFilter] = useState('all'),
    [timeRange, setTimeRange] = useState(0),
    [viewTime] = useState(() => Date.now()),
    [collapsed, setCollapsed] = useState(false),
    [input, setInput] = useState(
      reference ? '请分析这次执行中的失败原因，并给出后续排查建议。' : '',
    ),
    [references, setReferences] = useState<string[]>(reference ? [reference] : []),
    [operationId, setOperationId] = useState(''),
    [rename, setRename] = useState<Conversation | null>(null),
    [newName, setNewName] = useState(''),
    { message, modal } = App.useApp()
  const chat = store.conversations.find((c) => c.id === store.activeId) ?? store.conversations[0],
    operationMessage = chat?.messages.find((m) => m.operation?.id === operationId),
    operation = operationMessage?.operation
  function create() {
    const next = newConversation()
    setStore((s) => ({ ...s, activeId: next.id, conversations: [next, ...s.conversations] }))
    setInput('')
    setReferences([])
  }
  function decide(status: 'approved' | 'discarded') {
    setStore((s) => ({
      ...s,
      conversations: s.conversations.map((c) =>
        c.id === chat?.id
          ? {
              ...c,
              status: 'idle',
              updatedAt: now(),
              messages: c.messages.map((m) =>
                m.operation?.id === operationId
                  ? { ...m, operation: { ...m.operation, status } }
                  : m,
              ),
            }
          : c,
      ),
    }))
    void message.success(
      status === 'approved' ? '已演示批准操作；示例记录不写入真实用例。' : '已丢弃这条演示操作',
    )
    setOperationId('')
  }
  const chats = store.conversations
    .filter(
      (c) =>
        c.title.includes(query) &&
        (!timeRange ||
          viewTime - new Date(c.updatedAt.replace(' ', 'T')).getTime() < timeRange * 86400000) &&
        (filter === 'all' ||
          (filter === 'pending' ? c.status === 'awaiting_op' : c.status !== 'awaiting_op')),
    )
    .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt))
  const today = new Date(viewTime).toLocaleDateString('sv-SE'),
    yesterday = new Date(viewTime - 86400000).toLocaleDateString('sv-SE')
  const groups = [
    { label: '今天', items: chats.filter((c) => c.updatedAt.startsWith(today)) },
    { label: '昨天', items: chats.filter((c) => c.updatedAt.startsWith(yesterday)) },
    {
      label: '更早',
      items: chats.filter(
        (c) => !c.updatedAt.startsWith(today) && !c.updatedAt.startsWith(yesterday),
      ),
    },
  ].filter((group) => group.items.length)
  const refOptions = [
    ...project.versions
      .slice(0, 1)
      .map((v) => ({ value: `version:${v.id}`, label: `项目版本 · ${v.id}` })),
    ...Object.values(project.library.testPoints).map((p) => ({
      value: `case:${p.id}`,
      label: `用例 · ${p.name} · r${p.revision}`,
    })),
    ...project.runs.map((r) => ({ value: `run:${r.id}`, label: `执行记录 · ${r.id}` })),
  ]
  const composer = (
    <div className="ai-composer">
      <div className="reference-chips">
        {references.map((id) => (
          <Tag closable key={id} onClose={() => setReferences((v) => v.filter((r) => r !== id))}>
            {refOptions.find((o) => o.value === id)?.label ?? id}
          </Tag>
        ))}
      </div>
      <Input.TextArea
        aria-label="AI 会话输入"
        value={input}
        onChange={(e) => setInput(e.target.value)}
        autoSize={{ minRows: 3, maxRows: 7 }}
        placeholder="描述需求，或从提示词配置开始…"
      />
      <div className="ai-composer-tools">
        <Select<string>
          aria-label="AI 提示词配置"
          variant="borderless"
          placeholder={
            <>
              <ThunderboltOutlined aria-hidden="true" /> 提示词配置
            </>
          }
          value={undefined}
          onChange={(id) => {
            const preset = preferences.promptTemplates.find((p) => p.id === id)
            if (preset) setInput(preset.text.replace('{name}', '当前项目'))
          }}
          options={preferences.promptTemplates.map((p) => ({ value: p.id, label: p.name }))}
        />
        <Select<string>
          aria-label="AI 引用内容"
          variant="borderless"
          placeholder={
            <>
              <LinkOutlined aria-hidden="true" /> 引用内容
            </>
          }
          value={undefined}
          showSearch
          optionFilterProp="label"
          options={refOptions}
          onChange={(id) => setReferences((v) => [...new Set([...v, id])])}
        />
        <Tooltip title="尚未连接模型服务，当前仅展示会话与工作流样式">
          <Button
            type="primary"
            shape="circle"
            aria-label="发送 AI 消息"
            disabled
            icon={<ArrowUpOutlined aria-hidden="true" />}
          />
        </Tooltip>
      </div>
      <p className="muted ai-offline-note">未连接模型服务 · 输入内容仅用于界面演示</p>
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
        </header>
        {!collapsed && (
          <>
            <Button block icon={<PlusOutlined aria-hidden="true" />} onClick={create}>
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
                { value: 'pending', label: '待审批' },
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
              {groups.map((group) => (
                <div className="history-group" key={group.label}>
                  <span className="eyebrow">{group.label}</span>
                  {group.items.map((c) => (
                    <button
                      key={c.id}
                      className={c.id === chat?.id ? 'active' : ''}
                      onClick={() => {
                        setStore((s) => ({ ...s, activeId: c.id }))
                        setInput('')
                        setReferences([])
                      }}
                    >
                      <strong>{c.title}</strong>
                      <span>
                        {c.updatedAt.slice(5, 16)}
                        <i
                          className={`chat-status ${c.status === 'awaiting_op' ? 'pending' : ''}`}
                        />
                        {c.status === 'awaiting_op' ? '待审批' : '已就绪'}
                      </span>
                    </button>
                  ))}
                </div>
              ))}
              {!chats.length && (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的会话" />
              )}
            </div>
          </>
        )}
      </aside>
      <section className="ai-conversation">
        <header className="ai-chat-heading">
          <div>
            <h2>{chat?.title ?? '新对话'}</h2>
            <span className="muted">
              {chat?.status === 'awaiting_op' ? '有待审批的演示操作' : '项目会话 · 保存在此浏览器'}
            </span>
          </div>
          <div className="ai-chat-actions">
            <Tag color={storageError ? 'warning' : 'default'}>
              {storageError ? '暂未保存' : '本机保存'}
            </Tag>
            <Tooltip title="重命名会话">
              <Button
                type="text"
                size="small"
                aria-label="重命名会话"
                disabled={!chat}
                icon={<EditOutlined aria-hidden="true" />}
                onClick={() => {
                  if (chat) {
                    setRename(chat)
                    setNewName(chat.title)
                  }
                }}
              />
            </Tooltip>
            <Tooltip title="删除会话">
              <Button
                type="text"
                size="small"
                aria-label="删除会话"
                disabled={!chat}
                icon={<DeleteOutlined aria-hidden="true" />}
                onClick={() => {
                  if (chat)
                    modal.confirm({
                      title: '删除这个本地会话？',
                      content: chat.title,
                      okButtonProps: { danger: true },
                      onOk: () =>
                        setStore((current) => {
                          const remaining = current.conversations.filter((c) => c.id !== chat.id)
                          return {
                            ...current,
                            conversations: remaining,
                            activeId:
                              current.activeId === chat.id
                                ? (remaining[0]?.id ?? '')
                                : current.activeId,
                          }
                        }),
                    })
                }}
              />
            </Tooltip>
          </div>
        </header>
        {storageError && (
          <Alert type="warning" showIcon title="会话暂未保存到浏览器，刷新后可能丢失。" />
        )}
        {chat?.messages.length ? (
          <>
            <div className="ai-message-list">
              {chat.messages.map((entry) => (
                <article key={entry.id} className={`ai-message ai-message-${entry.role}`}>
                  <span className="message-author">
                    {entry.role === 'user' ? '你' : 'STSD 助手'}
                  </span>
                  <div className="ai-message-text">{entry.text}</div>
                  {entry.references && (
                    <div className="message-references">
                      {entry.references.map((ref) => (
                        <Tag key={ref} icon={<LinkOutlined aria-hidden="true" />}>
                          {ref}
                        </Tag>
                      ))}
                    </div>
                  )}
                  {entry.steps && (
                    <Collapse
                      className="workflow-card"
                      defaultActiveKey={['workflow']}
                      items={[
                        {
                          key: 'workflow',
                          label: `处理过程 · ${entry.steps.length} 个步骤`,
                          children: (
                            <div className="workflow-steps">
                              {entry.steps.map((step, i) => (
                                <div key={i}>
                                  <span
                                    className={`step-number ${step.status === 'done' ? 'done' : ''}`}
                                  >
                                    {step.status === 'done' ? (
                                      <CheckOutlined aria-hidden="true" />
                                    ) : (
                                      i + 1
                                    )}
                                  </span>
                                  <div>
                                    <strong>{step.name}</strong>
                                    <p>{step.detail}</p>
                                  </div>
                                </div>
                              ))}
                              {entry.operation && (
                                <Button
                                  type="link"
                                  onClick={() => setOperationId(entry.operation!.id)}
                                >
                                  查看断言改动 ·{' '}
                                  {entry.operation.status === 'pending'
                                    ? '待审批'
                                    : entry.operation.status === 'approved'
                                      ? '已批准'
                                      : '已丢弃'}
                                </Button>
                              )}
                            </div>
                          ),
                        },
                      ]}
                    />
                  )}{' '}
                  {entry.proposal && (
                    <Button
                      icon={<LinkOutlined aria-hidden="true" />}
                      onClick={() => onReference(`case:${entry.proposal!.pointId}`)}
                    >
                      查看关联用例
                    </Button>
                  )}
                  {entry.role === 'assistant' && (
                    <Button
                      type="text"
                      size="small"
                      icon={<CopyOutlined aria-hidden="true" />}
                      onClick={() => {
                        void navigator.clipboard
                          .writeText(entry.text)
                          .then(() => message.success('已复制回复'))
                          .catch(() => message.error('浏览器不允许复制，请手动选择文本'))
                      }}
                    >
                      复制
                    </Button>
                  )}
                </article>
              ))}
            </div>
            {composer}
          </>
        ) : (
          <div className="ai-empty">
            <CatIcon />
            <h1>
              {
                ['今天想一起梳理什么？', '从哪个想法开始验证？', '一起把下一步变清晰。'][
                  (chat?.id ?? '').split('').reduce((sum, c) => sum + c.charCodeAt(0), 0) % 3
                ]
              }
            </h1>
            <p className="muted">从项目文档、用例或一次执行开始。</p>
            {composer}
          </div>
        )}
      </section>
      <Drawer
        title="补充返回结构断言 · 演示审批"
        size={500}
        open={!!operationId}
        onClose={() => setOperationId('')}
        footer={
          <div className="approval-actions">
            <Button
              type="primary"
              disabled={operation?.status !== 'pending'}
              onClick={() => decide('approved')}
            >
              批准
            </Button>
            <Button
              danger
              disabled={operation?.status !== 'pending'}
              onClick={() => decide('discarded')}
            >
              丢弃
            </Button>
          </div>
        }
      >
        <Alert
          type="info"
          showIcon
          title="这是预置会话中的演示操作"
          description="可以查看改动并体验审批状态；本操作不调用模型，也不会修改项目用例。"
        />
        <h3>写入前</h3>
        <pre className="approval-code">{formatJson(operation?.before)}</pre>
        <h3>写入后</h3>
        <pre className="approval-code">{formatJson(operation?.after)}</pre>
        <Tag>
          {operation?.status === 'pending'
            ? '等待审批'
            : operation?.status === 'approved'
              ? '已批准'
              : '已丢弃'}
        </Tag>
      </Drawer>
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
          onChange={(e) => setNewName(e.target.value)}
        />
      </Modal>
    </div>
  )
}
function formatJson(text?: string) {
  try {
    return JSON.stringify(JSON.parse(text ?? ''), null, 2)
  } catch {
    return text ?? ''
  }
}
