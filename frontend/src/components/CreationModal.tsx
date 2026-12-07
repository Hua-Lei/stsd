import { Alert, Form, Input, Modal, Select } from 'antd'
import type { CreateKind, ProjectWorkspace } from '../types/platform'
export interface CreationValues {
  name: string
  baseUrl?: string
  version?: string
  parent?: string
  description?: string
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
  const [form] = Form.useForm<CreationValues>()
  const title =
    kind === 'project'
      ? '创建项目'
      : kind === 'task'
        ? '创建任务'
        : '创建用例'
  return (
    <Modal
      open={!!kind}
      title={title}
      okText="完成"
      onCancel={onClose}
      destroyOnHidden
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
          }}
        >
          <Form.Item
            name="name"
            label={
              kind === 'project'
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
          {kind === 'task' && (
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
        </Form>
      )}
    </Modal>
  )
}
