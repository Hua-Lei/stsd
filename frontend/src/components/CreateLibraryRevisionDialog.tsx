import { useEffect, useRef, useState } from 'react'
import { Alert, App, Button, Form, Input, Modal, Select, Spin } from 'antd'
import {
  createRevision,
  getLatestTestPointRevision,
  getLibraryProjectVersions,
} from '../features/library/api'
import type {
  CreateRevisionInput,
  TestPointRevision,
  TestPointTreeNode,
} from '../features/library/types'

export default function CreateLibraryRevisionDialog({
  point,
  actorId,
  onClose,
  onCreated,
}: {
  point: TestPointTreeNode | null
  actorId: string
  onClose: () => void
  onCreated: (revision: TestPointRevision) => Promise<void>
}) {
  const { message } = App.useApp()
  const [form] = Form.useForm<CreateRevisionInput>()
  const [versions, setVersions] = useState<string[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [reload, setReload] = useState(0)
  const lock = useRef(false)
  useEffect(() => {
    if (!point) return
    const controller = new AbortController()
    Promise.all([
      getLatestTestPointRevision(point.node_id, { signal: controller.signal }),
      getLibraryProjectVersions(point.project_id, { signal: controller.signal }),
    ])
      .then(([revision, items]) => {
        if (controller.signal.aborted) return
        form.setFieldsValue({
          name: revision.name,
          description: revision.description,
          proj_ver: revision.proj_ver,
        })
        setVersions(items)
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted)
          setError(reason instanceof Error ? reason.message : '读取修订失败')
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [point, form, reload])
  async function submit(values: CreateRevisionInput) {
    if (!point || lock.current || !versions.includes(values.proj_ver)) return
    lock.current = true
    setSaving(true)
    setError('')
    try {
      const revision = await createRevision(
        point.node_id,
        {
          ...values,
          name: values.name.trim(),
          description: values.description?.trim() ?? '',
        },
        { actorId },
      )
      if (revision.revision_ver > point.latest_revision_ver)
        void message.success(`已创建 r${revision.revision_ver}，实现为空`)
      else void message.info(`名称和描述未变化，后端返回已有的 r${revision.revision_ver}`)
      await onCreated(revision)
      onClose()
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : '创建修订失败')
    } finally {
      lock.current = false
      setSaving(false)
    }
  }
  return (
    <Modal
      title="新建修订"
      open={point !== null}
      forceRender
      okText="创建修订"
      cancelText="取消"
      confirmLoading={saving}
      closable={!saving}
      maskClosable={!saving}
      keyboard={!saving}
      cancelButtonProps={{ disabled: saving }}
      okButtonProps={{ 'aria-label': '创建修订', disabled: loading || !versions.length }}
      onCancel={onClose}
      onOk={() => form.submit()}
    >
      {loading && <Spin aria-label="读取修订和项目版本" />}
      {error && (
        <Alert
          className="backend-library-form-notice"
          type="error"
          title="修订操作失败"
          description={error}
          action={
            <Button
              disabled={saving}
              onClick={() => {
                setLoading(true)
                setError('')
                setVersions([])
                form.resetFields()
                setReload((value) => value + 1)
              }}
            >
              重试读取
            </Button>
          }
        />
      )}
      <Form form={form} layout="vertical" disabled={loading || saving} onFinish={submit}>
        <Form.Item
          name="proj_ver"
          label="项目版本"
          rules={[{ required: true, message: '请选择项目版本' }]}
        >
          <Select
            aria-label="项目版本"
            options={versions.map((item) => ({ value: item, label: item }))}
          />
        </Form.Item>
        {!loading && !error && !versions.length && (
          <Alert type="info" title="当前项目暂无版本，请先创建项目版本。" />
        )}
        <Form.Item
          name="name"
          label="修订名称"
          rules={[{ required: true, whitespace: true, message: '请填写名称' }]}
        >
          <Input maxLength={80} />
        </Form.Item>
        <Form.Item name="description" label="修订描述">
          <Input.TextArea rows={3} />
        </Form.Item>
        <p className="muted">新建修订不复制实现；名称和描述均未变化时，当前后端返回已有修订。</p>
      </Form>
    </Modal>
  )
}
