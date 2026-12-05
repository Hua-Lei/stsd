import { lazy, Suspense, useMemo, useState } from 'react'
import { App, Button, Dropdown, Empty, Spin, Tooltip } from 'antd'
import {
  AlignLeftOutlined,
  CheckOutlined,
  ClockCircleOutlined,
  CodeOutlined,
  CopyOutlined,
  EditOutlined,
  ExportOutlined,
  FileTextOutlined,
  HistoryOutlined,
  LockOutlined,
  MoreOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
  SaveOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import type { CaseAction, TestPoint } from '../types/library'
import { parseDocument, pretty } from '../features/library/workspace'
import { RevisionBadge, RunBadge } from './StatusMark'
import { useLocalStorage } from '../hooks/useLocalStorage'

const JsonEditor = lazy(() => import('./JsonEditor'))
const isDrafts = (value: unknown): value is Record<string, string> =>
  !!value &&
  typeof value === 'object' &&
  !Array.isArray(value) &&
  Object.values(value).every((v) => typeof v === 'string')
interface Props {
  point?: TestPoint
  onSave: (id: string, text: string) => void
  onAction: (action: CaseAction, id: string) => void
  onUpdate: (id: string) => void
}
export default function CaseDetails({ point, onSave, onAction, onUpdate }: Props) {
  const { message, modal } = App.useApp()
  const [tab, setTab] = useState<'json' | 'history'>('json'),
    [version, setVersion] = useState<number | null>(null)
  const [drafts, setDrafts] = useLocalStorage<Record<string, string>>(
    'stsd.editor-drafts.v2',
    () => ({}),
    isDrafts,
  )
  const key = point ? `${point.id}:${point.revision}` : ''
  const historical =
    point && version !== null && version !== point.revision
      ? point.revisions.find((r) => r.version === version)
      : undefined
  const saved = pretty(point?.json ?? {}),
    value = historical ? pretty(historical.json) : (drafts[key] ?? saved)
  const dirty = !historical && value !== saved,
    readOnly = !!historical || point?.status === 'frozen'
  const error = useMemo(() => {
    try {
      parseDocument(value)
      return ''
    } catch (e) {
      return e instanceof Error ? e.message : 'JSON 格式错误'
    }
  }, [value])
  if (!point)
    return (
      <section className="glass-card editor-panel">
        <Empty description="从左侧选择一个用例，开始查看或编辑。" />
      </section>
    )
  function action(action: CaseAction) {
    if (!point) return
    if (dirty && ['run', 'freeze', 'revise'].includes(action)) {
      void message.warning('请先保存当前 JSON，再执行此操作。')
      return
    }
    onAction(action, point.id)
  }
  function clearDraft() {
    setDrafts((current) => {
      const next = { ...current }
      delete next[key]
      return next
    })
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      void message.success('JSON 已复制')
    } catch {
      void message.warning('浏览器不允许剪贴板访问，可在编辑器中全选复制。')
    }
  }
  return (
    <section className="glass-card editor-panel" aria-label="用例详情">
      <div className="editor-heading">
        <div className="breadcrumb">
          <span>接口测试</span>
          <span>/</span>
          <span>用例详情</span>
        </div>
        <span className="mono point-code">
          TC-{point.id.replace('point-', '').slice(0, 5).padStart(3, '0')}
        </span>
      </div>
      <div className="case-heading">
        <div>
          <div className="case-title-row">
            <h2>{point.name}</h2>
            <span className="revision-number">r{historical?.version ?? point.revision}</span>
          </div>
          <div className="case-tags">
            <RevisionBadge status={historical?.status ?? point.status} />
            <RunBadge status={point.runStatus} />
            <span className="method-pill">{point.method}</span>
            <span className="request-path mono">{point.path}</span>
          </div>
        </div>
        <Tooltip title="编辑名称和描述">
          <Button
            type="text"
            aria-label="编辑用例信息"
            icon={<EditOutlined aria-hidden="true" />}
            onClick={() => action('edit')}
          />
        </Tooltip>
      </div>
      <div className="case-actions">
        <Button
          icon={<SaveOutlined aria-hidden="true" />}
          disabled={readOnly || !dirty || !!error}
          onClick={() => {
            onSave(point.id, value)
            clearDraft()
          }}
        >
          保存
        </Button>
        <Button
          type="primary"
          icon={<PlayCircleOutlined aria-hidden="true" />}
          loading={point.runStatus === 'running'}
          onClick={() => action('run')}
        >
          试运行
        </Button>
        <Button icon={<PlusOutlined aria-hidden="true" />} onClick={() => action('task')}>
          加入任务
        </Button>
        <Button
          icon={<LockOutlined aria-hidden="true" />}
          disabled={point.status === 'frozen' || !!historical}
          onClick={() => action('freeze')}
        >
          冻结
        </Button>
        <Button icon={<EditOutlined aria-hidden="true" />} onClick={() => action('revise')}>
          新建修订
        </Button>
        <Dropdown
          menu={{
            items: [
              { key: 'export', label: '导出 JSON', icon: <ExportOutlined aria-hidden="true" /> },
              {
                key: 'duplicate',
                label: '复制为新用例',
                icon: <CopyOutlined aria-hidden="true" />,
              },
            ],
            onClick: ({ key }) => action(key as CaseAction),
          }}
        >
          <Button aria-label="更多用例操作" icon={<MoreOutlined aria-hidden="true" />} />
        </Dropdown>
      </div>
      {point.unread && (
        <button className="update-notice" onClick={() => onUpdate(point.id)}>
          <ThunderboltOutlined aria-hidden="true" />
          <span>智能助手写入了更新</span>
          <strong>查看差异 →</strong>
          <i className="update-dot" />
        </button>
      )}
      <p className="case-description">
        <FileTextOutlined aria-hidden="true" />
        <span>{point.description || '暂无描述，可通过编辑信息补充。'}</span>
      </p>
      <div className="editor-tabbar">
        <div className="editor-tabs">
          <button className={tab === 'json' ? 'active' : ''} onClick={() => setTab('json')}>
            <CodeOutlined aria-hidden="true" />
            JSON 编辑器{dirty && <i className="unsaved-dot" />}
          </button>
          <button className={tab === 'history' ? 'active' : ''} onClick={() => setTab('history')}>
            <HistoryOutlined aria-hidden="true" />
            修订历史<span>{point.revisions.length}</span>
          </button>
        </div>
        {tab === 'json' && (
          <div className="code-tools">
            <Tooltip title="格式化 JSON">
              <Button
                size="small"
                type="text"
                aria-label="格式化 JSON"
                icon={<AlignLeftOutlined aria-hidden="true" />}
                disabled={readOnly || !!error}
                onClick={() =>
                  setDrafts((current) => ({ ...current, [key]: pretty(parseDocument(value)) }))
                }
              />
            </Tooltip>
            <Tooltip title="复制 JSON">
              <Button
                size="small"
                type="text"
                aria-label="复制 JSON"
                icon={<CopyOutlined aria-hidden="true" />}
                onClick={() => void copy()}
              />
            </Tooltip>
            {dirty && (
              <Tooltip title="放弃未保存的更改">
                <Button
                  size="small"
                  type="text"
                  aria-label="放弃草稿"
                  icon={<ReloadOutlined aria-hidden="true" />}
                  onClick={() =>
                    modal.confirm({
                      title: '放弃当前未保存的更改？',
                      content: '恢复到最近保存的内容。',
                      onOk: clearDraft,
                    })
                  }
                />
              </Tooltip>
            )}
          </div>
        )}
      </div>
      {tab === 'json' ? (
        <>
          <div className={`editor-context ${readOnly ? 'readonly' : ''}`}>
            <span>
              {historical ? (
                <>
                  <ClockCircleOutlined aria-hidden="true" />
                  正在查看历史版本 r{historical.version}
                </>
              ) : point.status === 'frozen' ? (
                <>
                  <LockOutlined aria-hidden="true" />
                  冻结版本只读 · 新建修订后可编辑
                </>
              ) : (
                <>
                  <EditOutlined aria-hidden="true" />
                  正在编辑 r{point.revision}
                </>
              )}
            </span>
            {historical && <button onClick={() => setVersion(null)}>返回最新修订</button>}
          </div>
          <div className="code-editor">
            <Suspense
              fallback={
                <div className="editor-loading">
                  <Spin size="small" />
                  正在加载编辑器…
                </div>
              }
            >
              <JsonEditor
                value={value}
                readOnly={readOnly}
                onChange={(text) => setDrafts((current) => ({ ...current, [key]: text }))}
              />
            </Suspense>
          </div>
        </>
      ) : (
        <div className="history-list">
          {point.revisions.map((revision, index) => (
            <button
              key={revision.version}
              className="history-item"
              onClick={() => {
                setVersion(revision.version)
                setTab('json')
              }}
            >
              <span className={`history-node ${index === 0 ? 'latest' : ''}`} />
              <div>
                <div className="history-item-title">
                  <strong>r{revision.version}</strong>
                  <RevisionBadge status={revision.status} />
                  {index === 0 && <span className="current-version">最新修订</span>}
                </div>
                <p>{revision.summary}</p>
                <time>{revision.at}</time>
              </div>
              <span className="view-version">查看 →</span>
            </button>
          ))}
        </div>
      )}
      <footer className="editor-statusbar">
        <span className="mono">
          JSON <i /> UTF-8
        </span>
        <span
          className={error ? 'validation-error' : dirty ? 'draft-indicator' : 'saved-indicator'}
        >
          {error ? (
            'JSON 格式有误'
          ) : dirty ? (
            '有未保存的更改'
          ) : (
            <>
              <CheckOutlined aria-hidden="true" />
              已保存到本机
            </>
          )}
        </span>
        <span className="status-time">{point.updatedAt.slice(5, 16)}</span>
      </footer>
    </section>
  )
}
