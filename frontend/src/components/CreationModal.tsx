import { useEffect, useState } from 'react'
import { Alert, Form, Input, Modal, Select } from 'antd'
import { isBackendProject } from '../types/platform'
import type { CreateKind, ProjectWorkspace } from '../types/platform'
import { listProjectEnvironments } from '../features/access/api'
export interface CreationValues {
  name: string
  baseUrl?: string
  version?: string
  envId?: string
  parent?: string
  description?: string
}
export default function CreationModal({
  kind,
  project,
  onClose,
  onCreate,
}: {
  kind: CreateKind | null
  project?: ProjectWorkspace
  onClose: () => void
  onCreate: (values: CreationValues) => void
}) {
  const [form] = Form.useForm<CreationValues>()
  const [environments, setEnvironments] = useState<
    { id: string; name: string; target_version: string; allow_trial: boolean }[]
  >([])
  const [envError, setEnvError] = useState('')
  useEffect(() => {
    if (kind !== 'task' || !project || !isBackendProject(project)) {
      // oxlint-disable-next-line react/set-state-in-effect
      setEnvironments([])
      setEnvError('')
      return
    }
    let cancelled = false
    void listProjectEnvironments(project.id)
      .then((view) => {
        if (cancelled) return
        setEnvironments(view.environments)
        setEnvError('')
        form.setFieldValue(
          'envId',
          view.default_env_id || view.environments[0]?.id || undefined,
        )
      })
      .catch((error: unknown) => {
        if (!cancelled)
          setEnvError(error instanceof Error ? error.message : '环境配置读取失败')
      })
    return () => {
      cancelled = true
    }
  }, [kind, project, form])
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
          {kind === 'task' && project && isBackendProject(project) && (
            <>
              {envError && <Alert type="warning" showIcon title={envError} />}
              <Form.Item
                name="envId"
                label="执行环境"
                extra="锁定任务时会固化所选环境的完整快照，之后修改或删除环境不会影响该任务。"
              >
                <Select
                  allowClear
                  placeholder="默认环境"
                  options={environments.map((env) => ({
                    value: env.id,
                    label: `${env.name || env.id}${env.target_version ? ` · ${env.target_version}` : ''}`,
                  }))}
                />
              </Form.Item>
            </>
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
