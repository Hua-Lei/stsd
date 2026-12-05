import { useState } from 'react'
import { Alert, Form, Input, Modal, Radio, Select, Upload } from 'antd'
import { InboxOutlined } from '@ant-design/icons'
import type { CreateKind, ProjectWorkspace } from '../types/platform'
export interface CreationValues {
  name: string
  baseUrl?: string
  version?: string
  parent?: string
  description?: string
  documentType?: 'requirements' | 'api'
  content?: string
}
export default function CreationModal({
  kind,
  project,
  guest,
  projectCount,
  onClose,
  onCreate,
}: {
  kind: CreateKind | null
  project?: ProjectWorkspace
  guest: boolean
  projectCount: number
  onClose: () => void
  onCreate: (values: CreationValues) => void
}) {
  const [form] = Form.useForm<CreationValues>(),
    [fileError, setFileError] = useState(''),
    [reading, setReading] = useState(false)
  const title =
    kind === 'project'
      ? '创建项目'
      : kind === 'task'
        ? '创建任务'
        : kind === 'case'
          ? '创建用例'
          : '添加需求 / 接口文档'
  return (
    <Modal
      open={!!kind}
      title={title}
      okText="完成"
      onCancel={onClose}
      destroyOnHidden
      confirmLoading={reading}
      onOk={() => form.submit()}
    >
      {guest && kind === 'project' && (
        <Alert
          type="info"
          showIcon
          title={`游客可创建 3 个自己的项目，目前已创建 ${projectCount} 个。登录本地演示账户后可保留现有项目。`}
        />
      )}
      {kind !== 'project' && !project ? (
        <Alert type="warning" title="请先选择或创建一个项目。" />
      ) : (
        <Form
          name={`create-${kind}`}
          form={form}
          layout="vertical"
          onFinish={onCreate}
          initialValues={{
            version: project?.versions[0]?.id,
            parent: project?.library.tree[0]?.id,
            documentType: 'requirements',
          }}
        >
          <Form.Item
            name="name"
            label={
              kind === 'document'
                ? '文档名称'
                : kind === 'project'
                  ? '项目名称'
                  : kind === 'task'
                    ? '任务名称'
                    : '用例名称'
            }
            rules={[{ required: true, whitespace: true, message: '请填写名称' }]}
          >
            <Input maxLength={80} />
          </Form.Item>
          {kind === 'project' && (
            <Form.Item
              name="baseUrl"
              label="被测服务地址"
              rules={[
                { required: true, message: '请输入服务地址' },
                { type: 'url', message: '请输入完整的 http 或 https 地址' },
              ]}
            >
              <Input placeholder="https://example.com" />
            </Form.Item>
          )}
          {(kind === 'task' || kind === 'document') && (
            <Form.Item
              name="version"
              label="项目版本"
              rules={[{ required: true, message: '请选择版本' }]}
            >
              <Select options={project?.versions.map((v) => ({ value: v.id, label: v.id }))} />
            </Form.Item>
          )}
          {kind === 'case' && (
            <Form.Item name="description" label="描述">
              <Input.TextArea rows={3} />
            </Form.Item>
          )}
          {kind === 'document' && (
            <>
              <Form.Item name="documentType" label="文档类型">
                <Radio.Group
                  options={[
                    { label: '需求文档', value: 'requirements' },
                    { label: '接口文档', value: 'api' },
                  ]}
                />
              </Form.Item>
              <Upload.Dragger
                maxCount={1}
                accept=".md,.txt,.json"
                beforeUpload={async (file) => {
                  setReading(true)
                  try {
                    if (file.size > 2 * 1024 * 1024) throw new Error('文件大小不能超过 2 MB')
                    const content = await file.text()
                    form.setFieldsValue({ content, name: form.getFieldValue('name') || file.name })
                    setFileError('')
                  } catch (e) {
                    setFileError(e instanceof Error ? e.message : '文件读取失败')
                  } finally {
                    setReading(false)
                  }
                  return false
                }}
                onRemove={() => {
                  form.setFieldsValue({ content: '' })
                }}
              >
                <p>
                  <InboxOutlined aria-hidden="true" />
                </p>
                <p>选择 Markdown、文本或 OpenAPI JSON 文件</p>
              </Upload.Dragger>
              <Form.Item
                name="content"
                label="文档内容"
                rules={[{ required: true, whitespace: true, message: '请上传文件或填写文档内容' }]}
              >
                <Input.TextArea
                  rows={7}
                  placeholder="可以直接粘贴内容。接口文档请使用 OpenAPI JSON。"
                />
              </Form.Item>
              {fileError && <Alert type="error" title={fileError} />}
            </>
          )}
        </Form>
      )}
    </Modal>
  )
}
