import { useState } from 'react'
import { Button, Checkbox, Tag } from 'antd'
import { AuditOutlined, RightOutlined } from '@ant-design/icons'
import type { OperationDecisionItem } from '../features/agent/api'
import type { AgentOperation } from '../features/agent/types'
import { operationNames, operationSummary } from '../features/agent/presentation'

interface Selection {
  signature: string
  ids: Set<string>
}

export default function ApprovalPanel({
  operations,
  busy,
  compact = false,
  onInspect,
  onResolve,
}: {
  operations: AgentOperation[]
  busy: boolean
  compact?: boolean
  onInspect: (operationId: string) => void
  onResolve: (decisions: OperationDecisionItem[]) => void
}) {
  const pending = operations.filter((item) => item.status === 'pending')
  const signature = pending.map((item) => item.operation_id).join('|')
  const [selection, setSelection] = useState<Selection | null>(null)
  const selectedIds =
    selection?.signature === signature
      ? selection.ids
      : new Set(pending.map((item) => item.operation_id))
  const multiple = pending.length > 1
  const allSelected = pending.length > 0 && selectedIds.size === pending.length
  const groups = new Map<string, AgentOperation[]>()
  for (const item of pending) {
    const group = groups.get(item.kind) ?? []
    group.push(item)
    groups.set(item.kind, group)
  }
  if (!pending.length) return null

  function updateSelection(ids: Set<string>) {
    setSelection({ signature, ids })
  }
  function toggle(operationId: string) {
    const next = new Set(selectedIds)
    if (next.has(operationId)) next.delete(operationId)
    else next.add(operationId)
    updateSelection(next)
  }
  function toggleAll() {
    updateSelection(allSelected ? new Set() : new Set(pending.map((item) => item.operation_id)))
  }
  function invertSelection() {
    updateSelection(
      new Set(
        pending
          .filter((item) => !selectedIds.has(item.operation_id))
          .map((item) => item.operation_id),
      ),
    )
  }
  function submitAll() {
    onResolve(
      pending.map((item) => ({
        operation_id: item.operation_id,
        action: selectedIds.has(item.operation_id) ? 'approve' : 'discard',
      })),
    )
  }
  function approveSelected() {
    onResolve(
      pending
        .filter((item) => selectedIds.has(item.operation_id))
        .map((item) => ({
          operation_id: item.operation_id,
          action: 'approve' as const,
        })),
    )
  }
  function rejectAll() {
    onResolve(
      pending.map((item) => ({
        operation_id: item.operation_id,
        action: 'discard' as const,
      })),
    )
  }

  return (
    <section
      className={`approval-panel${compact ? ' approval-panel-compact' : ''}`}
      aria-label="待审批操作"
    >
      <header className="approval-panel-head">
        <span className="approval-panel-badge" aria-hidden="true">
          <AuditOutlined />
        </span>
        <div className="approval-panel-titles">
          <strong>待审批操作</strong>
          <span className="muted">
            {multiple ? `共 ${pending.length} 项 · 已选 ${selectedIds.size} 项` : '1 项写入待确认'}
          </span>
        </div>
        {multiple && (
          <div className="approval-panel-tools">
            <Button type="link" size="small" disabled={busy} onClick={toggleAll}>
              {allSelected ? '取消全选' : '全选'}
            </Button>
            <span className="approval-tool-divider" aria-hidden="true" />
            <Button type="link" size="small" disabled={busy} onClick={invertSelection}>
              反选
            </Button>
          </div>
        )}
      </header>
      <div className="approval-panel-body">
        {[...groups.entries()].map(([kind, items]) => (
          <section className="approval-group" key={kind}>
            <div className="approval-group-head">
              <span className="approval-group-name">{operationNames[kind] ?? kind}</span>
              <Tag variant="filled">{items.length} 项</Tag>
            </div>
            <ul className="approval-rows">
              {items.map((item) => {
                const checked = selectedIds.has(item.operation_id)
                return (
                  <li
                    className={`approval-row${checked ? ' is-selected' : ''}`}
                    key={item.operation_id}
                  >
                    {multiple && (
                      <Checkbox
                        aria-label={`选择 ${operationSummary(item)}`}
                        checked={checked}
                        disabled={busy}
                        onChange={() => toggle(item.operation_id)}
                      />
                    )}
                    <button
                      type="button"
                      className="approval-row-main"
                      disabled={busy}
                      onClick={() => onInspect(item.operation_id)}
                    >
                      <span className="approval-row-title">{operationSummary(item)}</span>
                      <span className="approval-row-meta">#{item.operation_id.slice(0, 8)}</span>
                      <RightOutlined className="approval-row-arrow" aria-hidden="true" />
                    </button>
                    <div className="approval-row-actions">
                      <Button
                        size="small"
                        disabled={busy}
                        onClick={() =>
                          onResolve([
                            {
                              operation_id: item.operation_id,
                              action: 'approve',
                            },
                          ])
                        }
                      >
                        批准
                      </Button>
                      <Button
                        size="small"
                        danger
                        disabled={busy}
                        onClick={() =>
                          onResolve([
                            {
                              operation_id: item.operation_id,
                              action: 'discard',
                            },
                          ])
                        }
                      >
                        拒绝
                      </Button>
                    </div>
                  </li>
                )
              })}
            </ul>
          </section>
        ))}
      </div>
      {multiple && (
        <footer className="approval-panel-foot">
          <span className="approval-panel-hint">未勾选的操作会随“提交审批”一并拒绝</span>
          <div className="approval-panel-actions">
            <Button
              size="small"
              disabled={busy || selectedIds.size === 0 || selectedIds.size === pending.length}
              onClick={approveSelected}
            >
              仅批准已选
            </Button>
            <Button size="small" danger disabled={busy} onClick={rejectAll}>
              全部拒绝
            </Button>
            <Button size="small" type="primary" disabled={busy} onClick={submitAll}>
              提交审批
            </Button>
          </div>
        </footer>
      )}
    </section>
  )
}
