import { useMemo, useState } from 'react'
import { Alert, Empty, Modal, Space, Spin, Switch, Tag } from 'antd'
import {
  computeSnapshotDiff,
  type DiffLine,
  type FileDiffItem,
  type RevisionSnapshot,
} from '../features/library/diff'

const fileStatusLabels: Record<FileDiffItem['status'], { label: string; color: string }> = {
  added: { label: '新增文件', color: 'green' },
  removed: { label: '已删除', color: 'red' },
  modified: { label: '已修改', color: 'gold' },
  unchanged: { label: '无变化', color: 'default' },
}

function lineStyle(kind: DiffLine['kind']) {
  if (kind === 'add') {
    return { backgroundColor: '#f6ffed', color: '#135200' }
  }
  if (kind === 'remove') {
    return { backgroundColor: '#fff2f0', color: '#a8071a' }
  }
  return { backgroundColor: 'transparent', color: 'rgba(0,0,0,0.75)' }
}

export function RevisionDiffModal({
  open,
  onClose,
  title,
  beforeLabel,
  afterLabel,
  before,
  after,
  loading = false,
  error = '',
}: {
  open: boolean
  onClose: () => void
  title: string
  beforeLabel: string
  afterLabel: string
  before: RevisionSnapshot | null
  after: RevisionSnapshot | null
  loading?: boolean
  error?: string
}) {
  const [showUnchanged, setShowUnchanged] = useState(false)

  const diff = useMemo(() => {
    if (!before || !after) return null
    return computeSnapshotDiff(before, after)
  }, [before, after])

  const visibleFields = diff
    ? showUnchanged
      ? diff.fields.filter((f) => f.changed || f.before || f.after)
      : diff.fields.filter((f) => f.changed)
    : []

  const visibleFiles = diff
    ? showUnchanged
      ? diff.files
      : diff.files.filter((f) => f.status !== 'unchanged')
    : []

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={880}
      title={title}
      destroyOnHidden
    >
      {loading ? (
        <div style={{ textAlign: 'center', padding: '32px 0' }}>
          <Spin aria-label="正在加载对比内容" />
        </div>
      ) : error ? (
        <Alert type="error" showIcon title="加载对比失败" description={error} />
      ) : !diff ? (
        <Empty description="暂无可对比的内容" />
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: 8,
              padding: '8px 12px',
              background: '#fafafa',
              borderRadius: 6,
              border: '1px solid #f0f0f0',
            }}
          >
            <Space size={8} wrap>
              <Tag color="default">{beforeLabel}</Tag>
              <span>→</span>
              <Tag color="blue">{afterLabel}</Tag>
              <span style={{ fontSize: 12, color: 'rgba(0,0,0,0.65)' }}>
                {diff.changedFieldCount === 0 && diff.changedFileCount === 0
                  ? '两者内容完全一致，无差异'
                  : `共 ${diff.changedFieldCount} 项要素变更，${diff.changedFileCount} 个代码文件变更`}
              </span>
            </Space>
            <Space size={6}>
              <span style={{ fontSize: 12, color: 'rgba(0,0,0,0.65)' }}>显示未变更项</span>
              <Switch size="small" checked={showUnchanged} onChange={setShowUnchanged} />
            </Space>
          </div>

          <section>
            <h4 style={{ margin: '0 0 8px', fontSize: 13 }}>结构化要素与元数据对比</h4>
            {visibleFields.length === 0 ? (
              <div style={{ fontSize: 12, color: 'rgba(0,0,0,0.45)', padding: '6px 0' }}>
                结构化要素无变更
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {visibleFields.map((field) => (
                  <div
                    key={field.key}
                    style={{
                      border: '1px solid #f0f0f0',
                      borderRadius: 6,
                      overflow: 'hidden',
                    }}
                  >
                    <div
                      style={{
                        padding: '4px 10px',
                        background: '#fafafa',
                        borderBottom: '1px solid #f0f0f0',
                        fontSize: 12,
                        fontWeight: 500,
                        display: 'flex',
                        justifyContent: 'space-between',
                      }}
                    >
                      <span>{field.label}</span>
                      {field.changed ? (
                        <Tag color="orange" style={{ marginInlineEnd: 0, fontSize: 11 }}>
                          已修改
                        </Tag>
                      ) : (
                        <Tag style={{ marginInlineEnd: 0, fontSize: 11 }}>未变化</Tag>
                      )}
                    </div>
                    <div
                      style={{
                        display: 'grid',
                        gridTemplateColumns: '1fr 1fr',
                        fontSize: 12,
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word',
                      }}
                    >
                      <div
                        style={{
                          padding: '8px 10px',
                          borderRight: '1px solid #f0f0f0',
                          background: field.changed ? '#fff2f0' : 'transparent',
                        }}
                      >
                        <div style={{ fontSize: 11, color: 'rgba(0,0,0,0.45)', marginBottom: 4 }}>
                          {beforeLabel}
                        </div>
                        {field.before || <span style={{ color: 'rgba(0,0,0,0.35)' }}>（空）</span>}
                      </div>
                      <div
                        style={{
                          padding: '8px 10px',
                          background: field.changed ? '#f6ffed' : 'transparent',
                        }}
                      >
                        <div style={{ fontSize: 11, color: 'rgba(0,0,0,0.45)', marginBottom: 4 }}>
                          {afterLabel}
                        </div>
                        {field.after || <span style={{ color: 'rgba(0,0,0,0.35)' }}>（空）</span>}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section>
            <h4 style={{ margin: '0 0 8px', fontSize: 13 }}>实现代码对比</h4>
            {visibleFiles.length === 0 ? (
              <div style={{ fontSize: 12, color: 'rgba(0,0,0,0.45)', padding: '6px 0' }}>
                实现代码无变更
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {visibleFiles.map((file) => {
                  const meta = fileStatusLabels[file.status]
                  return (
                    <div
                      key={file.path}
                      style={{
                        border: '1px solid #f0f0f0',
                        borderRadius: 6,
                        overflow: 'hidden',
                      }}
                    >
                      <div
                        style={{
                          padding: '6px 10px',
                          background: '#fafafa',
                          borderBottom: '1px solid #f0f0f0',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          fontSize: 12,
                        }}
                      >
                        <code>{file.path}</code>
                        <Tag color={meta.color} style={{ marginInlineEnd: 0, fontSize: 11 }}>
                          {meta.label}
                        </Tag>
                      </div>
                      {file.status === 'unchanged' ? (
                        <div style={{ padding: '8px 10px', fontSize: 12, color: 'rgba(0,0,0,0.45)' }}>
                          文件内容未变化
                        </div>
                      ) : (
                        <div
                          style={{
                            maxHeight: 360,
                            overflow: 'auto',
                            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
                            fontSize: 12,
                            lineHeight: 1.5,
                          }}
                        >
                          {file.lines.map((line, index) => (
                            <div
                              key={`${file.path}-${index}`}
                              style={{
                                display: 'grid',
                                gridTemplateColumns: '42px 42px 18px 1fr',
                                padding: '0 8px',
                                whiteSpace: 'pre',
                                ...lineStyle(line.kind),
                              }}
                            >
                              <span style={{ color: 'rgba(0,0,0,0.35)', userSelect: 'none' }}>
                                {line.oldLine ?? ''}
                              </span>
                              <span style={{ color: 'rgba(0,0,0,0.35)', userSelect: 'none' }}>
                                {line.newLine ?? ''}
                              </span>
                              <span style={{ userSelect: 'none' }}>
                                {line.kind === 'add' ? '+' : line.kind === 'remove' ? '-' : ' '}
                              </span>
                              <span>{line.text}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
          </section>
        </div>
      )}
    </Modal>
  )
}
