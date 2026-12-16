import { Button, Descriptions, Divider, Form, Input, Select, Space, Tag, Tooltip } from 'antd'
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import type { DocumentSummaryView } from '../features/access/api'
import type {
  RequirementRef,
  RevisionSource,
  TestCaseCategory,
  TestCaseSpec,
} from '../features/library/types'
import {
  CATEGORY_OPTIONS,
  PRIORITY_OPTIONS,
  categoryColors,
  categoryLabels,
  priorityColors,
  sourceColors,
  sourceLabels,
} from '../features/library/spec'

export function CaseSpecFormFields({
  versionDocs = [],
  disabled = false,
}: {
  versionDocs?: DocumentSummaryView[]
  disabled?: boolean
}) {
  const reqDocOptions = versionDocs
    .filter((doc) => doc.kind === 'requirements')
    .map((doc) => ({
      value: doc.doc_id,
      label: `${doc.name || doc.doc_id} (${doc.doc_id.slice(0, 8)})`,
    }))

  return (
    <>
      <Divider titlePlacement="left" plain style={{ margin: '12px 0 8px' }}>
        需求关联（可选）
      </Divider>
      <Form.List name="requirements">
        {(fields, { add, remove }) => (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 12 }}>
            {fields.map(({ key, name, ...rest }) => (
              <div
                key={key}
                style={{
                  border: '1px solid rgba(0, 0, 0, 0.08)',
                  borderRadius: 8,
                  padding: '8px 10px',
                  background: 'rgba(255, 255, 255, 0.5)',
                }}
              >
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: 8 }}>
                  <Form.Item
                    {...rest}
                    name={[name, 'req_id']}
                    label="需求编号"
                    style={{ marginBottom: 6 }}
                    rules={[{ required: true, whitespace: true, message: '请填写需求编号' }]}
                  >
                    <Input placeholder="如 REQ-01" maxLength={120} disabled={disabled} />
                  </Form.Item>
                  <Form.Item
                    {...rest}
                    name={[name, 'doc_id']}
                    label="关联文档（可选）"
                    style={{ marginBottom: 6 }}
                  >
                    {reqDocOptions.length > 0 ? (
                      <Select
                        allowClear
                        showSearch
                        optionFilterProp="label"
                        placeholder="选择当前版本需求文档"
                        options={reqDocOptions}
                        disabled={disabled}
                      />
                    ) : (
                      <Input placeholder="文档 doc_id（可选）" disabled={disabled} />
                    )}
                  </Form.Item>
                  <Button
                    type="text"
                    danger
                    aria-label="删除需求关联"
                    icon={<DeleteOutlined aria-hidden="true" />}
                    disabled={disabled}
                    style={{ marginTop: 30 }}
                    onClick={() => remove(name)}
                  />
                </div>
                <Form.Item
                  {...rest}
                  name={[name, 'title']}
                  label="需求简述（可选）"
                  style={{ marginBottom: 6 }}
                >
                  <Input placeholder="需求标题或要点" maxLength={200} disabled={disabled} />
                </Form.Item>
                <Form.Item
                  {...rest}
                  name={[name, 'excerpt']}
                  label="原文摘录（可选）"
                  style={{ marginBottom: 0 }}
                >
                  <Input.TextArea
                    rows={2}
                    placeholder="摘录需求文档中的关键约束句子"
                    maxLength={1000}
                    disabled={disabled}
                  />
                </Form.Item>
              </div>
            ))}
            <Button
              type="dashed"
              size="small"
              icon={<PlusOutlined aria-hidden="true" />}
              disabled={disabled}
              onClick={() => add({ req_id: '', doc_id: null, title: '', excerpt: '' })}
            >
              添加需求关联
            </Button>
          </div>
        )}
      </Form.List>

      <Divider titlePlacement="left" plain style={{ margin: '12px 0 8px' }}>
        结构化用例要素（可选）
      </Divider>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
        <Form.Item name={['spec', 'category']} label="场景分类" style={{ marginBottom: 10 }}>
          <Select
            allowClear
            placeholder="选择正常 / 边界 / 权限等"
            options={CATEGORY_OPTIONS}
            disabled={disabled}
          />
        </Form.Item>
        <Form.Item name={['spec', 'priority']} label="优先级" style={{ marginBottom: 10 }}>
          <Select
            allowClear
            placeholder="选择优先级"
            options={PRIORITY_OPTIONS}
            disabled={disabled}
          />
        </Form.Item>
      </div>
      <Form.Item name={['spec', 'endpoint']} label="目标接口" style={{ marginBottom: 10 }}>
        <Input placeholder="如 POST /api/orders" maxLength={200} disabled={disabled} />
      </Form.Item>
      <Form.Item name={['spec', 'preconditions']} label="前置条件" style={{ marginBottom: 10 }}>
        <Input.TextArea
          rows={2}
          placeholder="依赖的初始数据、测试身份或前置状态"
          disabled={disabled}
        />
      </Form.Item>
      <Form.Item name={['spec', 'request_params']} label="请求参数与输入" style={{ marginBottom: 10 }}>
        <Input.TextArea
          rows={2}
          placeholder="路径/查询参数、请求体关键字段与身份说明"
          disabled={disabled}
        />
      </Form.Item>
      <Form.Item name={['spec', 'expected']} label="期望与判据" style={{ marginBottom: 10 }}>
        <Input.TextArea
          rows={2}
          placeholder="预期状态码、响应字段/值或业务约束判据"
          disabled={disabled}
        />
      </Form.Item>
      <Form.Item name={['spec', 'cleanup']} label="清理策略" style={{ marginBottom: 10 }}>
        <Input.TextArea
          rows={2}
          placeholder="执行后如何清理测试数据（只读操作可填“无需清理”）"
          disabled={disabled}
        />
      </Form.Item>
    </>
  )
}

export function CaseSpecCard({
  requirements,
  spec,
  compact = false,
}: {
  requirements?: RequirementRef[] | null
  spec?: TestCaseSpec | null
  compact?: boolean
}) {
  const reqs = Array.isArray(requirements) ? requirements : []
  const hasSpec =
    !!spec &&
    Boolean(
      spec.category ||
        spec.priority ||
        spec.endpoint ||
        spec.preconditions ||
        spec.request_params ||
        spec.expected ||
        spec.cleanup,
    )
  if (!reqs.length && !hasSpec) return null

  return (
    <section
      className="case-spec-card"
      aria-label="用例结构化要素与需求关联"
      style={{
        marginBottom: 12,
        padding: compact ? '8px 10px' : '10px 12px',
        borderRadius: 10,
        border: '1px solid rgba(0, 0, 0, 0.08)',
        background: 'rgba(255, 255, 255, 0.6)',
      }}
    >
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          gap: 6,
          marginBottom: hasSpec ? 8 : 0,
        }}
      >
        {spec?.category && (
          <Tag color={categoryColors[spec.category] ?? 'default'}>
            {categoryLabels[spec.category] ?? spec.category}
          </Tag>
        )}
        {spec?.priority && (
          <Tag color={priorityColors[spec.priority] ?? 'default'}>{spec.priority}</Tag>
        )}
        {spec?.endpoint && <Tag color="geekblue">{spec.endpoint}</Tag>}
        {reqs.map((ref) => (
          <Tag key={`${ref.req_id}-${ref.doc_id ?? ''}`} color="cyan">
            需求 {ref.req_id}
            {ref.title ? ` · ${ref.title}` : ''}
          </Tag>
        ))}
      </div>
      {reqs.some((ref) => ref.excerpt) && (
        <div style={{ marginBottom: 8, fontSize: 12, color: 'rgba(0,0,0,0.68)' }}>
          {reqs
            .filter((ref) => ref.excerpt)
            .map((ref) => (
              <div key={`ex-${ref.req_id}-${ref.doc_id ?? ''}`}>
                <strong>{ref.req_id} 原文：</strong>
                {ref.excerpt}
              </div>
            ))}
        </div>
      )}
      {hasSpec &&
        (spec?.preconditions || spec?.request_params || spec?.expected || spec?.cleanup) && (
          <Descriptions
            size="small"
            column={1}
            bordered={false}
            styles={{
              label: { width: 88, color: 'rgba(0,0,0,0.58)', padding: '2px 8px 2px 0' },
              content: { padding: '2px 0', whiteSpace: 'pre-wrap' },
            }}
          >
            {spec.preconditions && (
              <Descriptions.Item label="前置条件">{spec.preconditions}</Descriptions.Item>
            )}
            {spec.request_params && (
              <Descriptions.Item label="请求参数">{spec.request_params}</Descriptions.Item>
            )}
            {spec.expected && (
              <Descriptions.Item label="期望与判据">{spec.expected}</Descriptions.Item>
            )}
            {spec.cleanup && (
              <Descriptions.Item label="清理策略">{spec.cleanup}</Descriptions.Item>
            )}
          </Descriptions>
        )}
    </section>
  )
}

export function RequirementIdTags({
  requirementIds,
  category,
}: {
  requirementIds?: string[]
  category?: TestCaseCategory | null
}) {
  if (!category && !requirementIds?.length) return null
  return (
    <Space size={4} style={{ marginLeft: 4 }}>
      {category && (
        <Tag
          color={categoryColors[category]}
          style={{ marginInlineEnd: 0, fontSize: 11, lineHeight: '16px', padding: '0 4px' }}
        >
          {categoryLabels[category]}
        </Tag>
      )}
      {requirementIds?.slice(0, 2).map((reqId) => (
        <Tag
          key={reqId}
          color="cyan"
          style={{ marginInlineEnd: 0, fontSize: 11, lineHeight: '16px', padding: '0 4px' }}
        >
          {reqId}
        </Tag>
      ))}
      {(requirementIds?.length ?? 0) > 2 && (
        <Tag style={{ marginInlineEnd: 0, fontSize: 11, lineHeight: '16px', padding: '0 4px' }}>
          +{(requirementIds?.length ?? 0) - 2}
        </Tag>
      )}
    </Space>
  )
}

export function SourceBadge({
  source,
  model,
  promptVersion,
  compact = false,
}: {
  source?: RevisionSource | null
  model?: string | null
  promptVersion?: string | null
  compact?: boolean
}) {
  const resolved: RevisionSource = source ?? 'manual'
  const tooltipParts: string[] = [
    resolved === 'ai'
      ? '由模型生成（尚未被人工修改）'
      : resolved === 'ai_edited'
        ? '包含模型生成内容，并经人工审改/补充'
        : '由人工手动编写',
  ]
  if (model) tooltipParts.push(`模型：${model}`)
  if (promptVersion) tooltipParts.push(`提示词版本：${promptVersion}`)
  const tag = (
    <Tag
      color={sourceColors[resolved]}
      style={
        compact
          ? { marginInlineEnd: 0, fontSize: 11, lineHeight: '16px', padding: '0 4px' }
          : { marginInlineEnd: 0 }
      }
    >
      {sourceLabels[resolved]}
    </Tag>
  )
  return <Tooltip title={tooltipParts.join(' · ')}>{tag}</Tooltip>
}
