import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import {
  Alert,
  App,
  Button,
  Collapse,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Spin,
} from 'antd'
import { HistoryOutlined, LockOutlined, PlusOutlined, SaveOutlined } from '@ant-design/icons'
import {
  createRevision,
  freezeRevision,
  getImplementationFiles,
  getLibraryProjectVersions,
  getRevisionHistory,
  getTestPointRevision,
} from '../features/library/api'
import { implementationText } from '../features/library/implementation'
import {
  createCaseJsonTemplate,
  isLegacyImplementationText,
  parseCaseJson,
} from '../features/library/caseTemplate'
import type {
  CreateRevisionInput,
  TestPointRevision,
  TestPointTreeNode,
} from '../features/library/types'
import { RevisionBadge } from './StatusMark'

const JsonEditor = lazy(() => import('./JsonEditor'))
type Load<T> =
  { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; data: T }
type LoadedRevision = { revision: TestPointRevision; baseline: string; format: 'case' | 'legacy' }
const errorText = (error: unknown) =>
  error instanceof Error ? error.message : '请求失败，请重试。'

/** 修订与文件从后端读取；未提交的编辑按项目、用例和修订号暂存在本机。 */
export default function BackendCaseDetails({
  projectName,
  point,
  onChanged,
}: {
  projectName: string
  point: TestPointTreeNode
  onChanged: () => Promise<void>
}) {
  const { message } = App.useApp()
  const [form] = Form.useForm<CreateRevisionInput>()
  const [version, setVersion] = useState(point.latest_revision_ver)
  const [reload, setReload] = useState(0)
  const [loaded, setLoaded] = useState<Load<LoadedRevision>>({ status: 'loading' })
  const [text, setText] = useState('')
  const [editorOpen, setEditorOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [cacheError, setCacheError] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [history, setHistory] = useState<Load<TestPointRevision[]>>({ status: 'loading' })
  const [historyReload, setHistoryReload] = useState(0)
  const [createOpen, setCreateOpen] = useState(false)
  const [versions, setVersions] = useState<Load<string[]>>({ status: 'loading' })
  const [versionReload, setVersionReload] = useState(0)
  const [freezeOpen, setFreezeOpen] = useState(false)
  const writeLock = useRef(false)
  const cacheKey = `testflow:backend-draft:${point.project_id}:${point.node_id}:${version}`
  const revision = loaded.status === 'ready' ? loaded.data.revision : null
  const dirty = loaded.status === 'ready' && text !== loaded.data.baseline
  const readOnly = revision?.status === 'frozen' || revision?.testpoint_deleted === true
  const legacy = loaded.status === 'ready' && loaded.data.format === 'legacy'
  const latestVersion = Math.max(point.latest_revision_ver, version)

  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }
    getTestPointRevision(point.node_id, version, options)
      .then(async (item) => {
        if (
          item.project_id !== point.project_id ||
          item.testpoint_id !== point.node_id ||
          item.revision_ver !== version
        )
          throw new Error('返回的修订与当前用例不一致。')
        const files = item.implementation
          ? await getImplementationFiles(point.node_id, version, options)
          : {}
        if (controller.signal.aborted) return
        const baseline = item.implementation ? implementationText(item.implementation, files) : ''
        let restored = baseline
        if (item.status === 'draft' && !item.testpoint_deleted) {
          try {
            const raw = localStorage.getItem(cacheKey)
            const cached: unknown = raw ? JSON.parse(raw) : null
            if (
              cached &&
              typeof cached === 'object' &&
              'baseline' in cached &&
              cached.baseline === baseline &&
              'text' in cached &&
              typeof cached.text === 'string'
            )
              restored = cached.text
          } catch {
            /* 本机缓存不可用时仍读取后端保存的内容。 */
          }
        }
        if (
          !item.implementation &&
          item.status === 'draft' &&
          !item.testpoint_deleted &&
          isLegacyImplementationText(restored)
        ) {
          const previous = restored
          restored = JSON.stringify(createCaseJsonTemplate(), null, 2)
          try {
            const backupKey = `${cacheKey}:legacy-backup`
            if (!localStorage.getItem(backupKey))
              localStorage.setItem(backupKey, JSON.stringify({ baseline, text: previous }))
            localStorage.setItem(cacheKey, JSON.stringify({ baseline, text: restored }))
          } catch {
            setCacheError(true)
          }
        }
        setText(restored)
        setEditorOpen(item.implementation !== null || restored.length > 0)
        setLoaded({
          status: 'ready',
          data: {
            revision: item,
            baseline,
            format: item.implementation ? 'legacy' : 'case',
          },
        })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setLoaded({ status: 'error', message: errorText(error) })
      })
    return () => controller.abort()
  }, [point.node_id, point.project_id, version, reload, cacheKey])

  useEffect(() => {
    if (!historyOpen) return
    const controller = new AbortController()
    getRevisionHistory(point.node_id, latestVersion, { signal: controller.signal })
      .then((items) => {
        if (!controller.signal.aborted) setHistory({ status: 'ready', data: items })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setHistory({ status: 'error', message: errorText(error) })
      })
    return () => controller.abort()
  }, [historyOpen, point.node_id, latestVersion, historyReload])

  useEffect(() => {
    if (!createOpen) return
    const controller = new AbortController()
    getLibraryProjectVersions(point.project_id, { signal: controller.signal })
      .then((items) => {
        if (!controller.signal.aborted) setVersions({ status: 'ready', data: items })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setVersions({ status: 'error', message: errorText(error) })
      })
    return () => controller.abort()
  }, [createOpen, point.project_id, versionReload])

  function persistText(value: string): boolean {
    if (loaded.status !== 'ready') return false
    try {
      localStorage.setItem(
        cacheKey,
        JSON.stringify({ baseline: loaded.data.baseline, text: value }),
      )
      return true
    } catch {
      setCacheError(true)
      return false
    }
  }

  function updateText(value: string) {
    if (readOnly || legacy) return
    setText(value)
    persistText(value)
  }

  function addImplementation() {
    if (loaded.status !== 'ready' || readOnly || revision?.implementation) return
    const value = JSON.stringify(createCaseJsonTemplate(), null, 2)
    setLoaded({ status: 'ready', data: { ...loaded.data, format: 'case' } })
    setEditorOpen(true)
    setText(value)
    setActionError('')
    persistText(value)
  }

  function clearCache() {
    try {
      localStorage.removeItem(cacheKey)
    } catch {
      setCacheError(true)
    }
  }

  function showRevision(nextVersion: number) {
    setLoaded({ status: 'loading' })
    setActionError('')
    setVersion(nextVersion)
    setReload((value) => value + 1)
    setHistoryOpen(false)
  }

  async function save() {
    if (!revision || readOnly || legacy || !text.trim() || writeLock.current) return
    writeLock.current = true
    setBusy(true)
    setActionError('')
    try {
      parseCaseJson(text)
      if (persistText(text)) void message.success('测试 JSON 草稿已保存到本机，尚未提交后端')
    } catch (error: unknown) {
      setActionError(errorText(error))
    } finally {
      writeLock.current = false
      setBusy(false)
    }
  }

  async function freeze() {
    if (!revision || readOnly || dirty || !revision.implementation || writeLock.current) return
    writeLock.current = true
    setBusy(true)
    setActionError('')
    try {
      const result = await freezeRevision(point.node_id, version, {
        actorId: 'local-library-debug',
      })
      setLoaded((current) =>
        current.status === 'ready'
          ? { status: 'ready', data: { ...current.data, revision: result } }
          : current,
      )
      clearCache()
      setFreezeOpen(false)
      void message.success('修订已冻结')
      await onChanged()
    } catch (error: unknown) {
      setFreezeOpen(false)
      setActionError(errorText(error))
    } finally {
      writeLock.current = false
      setBusy(false)
    }
  }

  function openCreate() {
    if (!revision) return
    form.resetFields()
    form.setFieldsValue({
      name: revision.name,
      description: revision.description,
      proj_ver: revision.proj_ver,
    })
    setVersions({ status: 'loading' })
    setActionError('')
    setCreateOpen(true)
  }

  async function submitRevision(values: CreateRevisionInput) {
    if (writeLock.current || versions.status !== 'ready') return
    writeLock.current = true
    setBusy(true)
    setActionError('')
    try {
      const result = await createRevision(
        point.node_id,
        { ...values, name: values.name.trim(), description: values.description?.trim() ?? '' },
        { actorId: 'local-library-debug' },
      )
      if (result.revision_ver > latestVersion)
        void message.success(`已创建 r${result.revision_ver}，实现为空`)
      else
        void message.info(
          `后端返回已有的 r${result.revision_ver}；名称和描述未变化时不会新建修订。`,
        )
      setCreateOpen(false)
      showRevision(result.revision_ver)
      await onChanged()
    } catch (error: unknown) {
      setActionError(errorText(error))
    } finally {
      writeLock.current = false
      setBusy(false)
    }
  }

  if (loaded.status === 'loading')
    return (
      <div className="backend-library-loading">
        <Spin aria-label="正在读取修订详情" />
      </div>
    )
  if (loaded.status === 'error')
    return (
      <Alert
        type="error"
        showIcon
        title="读取修订失败"
        description={loaded.message}
        action={
          <Button size="small" onClick={() => showRevision(version)}>
            重试
          </Button>
        }
      />
    )
  if (!revision) return null

  return (
    <>
      <div className="case-title-row">
        <h2>{revision.name}</h2>
        <span className="revision-number">r{revision.revision_ver}</span>
      </div>
      <div className="backend-revision-status">
        <RevisionBadge status={revision.status} />
        <span>
          {!legacy && editorOpen
            ? '本机 JSON 草稿，尚未提交后端'
            : dirty
              ? '本机有旧格式草稿'
              : revision.implementation
                ? '已从后端读取'
                : '尚未添加实现'}
        </span>
        <span>项目版本：{revision.proj_ver}</span>
      </div>
      <p className="case-description">{revision.description || '此修订尚未填写描述。'}</p>
      <div className="backend-revision-actions">
        <Button
          aria-label="保存到本机"
          icon={<SaveOutlined aria-hidden="true" />}
          disabled={busy || readOnly || legacy || !editorOpen || !text.trim()}
          loading={busy && !createOpen && !freezeOpen}
          onClick={() => void save()}
        >
          保存到本机
        </Button>
        <Button
          icon={<LockOutlined aria-hidden="true" />}
          disabled={busy || readOnly || dirty || !revision.implementation}
          onClick={() => setFreezeOpen(true)}
        >
          冻结
        </Button>
        <Button
          icon={<PlusOutlined aria-hidden="true" />}
          disabled={busy || revision.testpoint_deleted}
          onClick={openCreate}
        >
          新建修订
        </Button>
        <Button
          icon={<HistoryOutlined aria-hidden="true" />}
          disabled={busy}
          onClick={() => {
            setHistory({ status: 'loading' })
            setHistoryOpen(true)
          }}
        >
          修订历史
        </Button>
      </div>
      {actionError && !createOpen && (
        <Alert
          className="backend-library-form-notice"
          type="error"
          showIcon
          title="操作失败"
          description={actionError}
        />
      )}
      {cacheError && (
        <Alert
          className="backend-library-form-notice"
          type="warning"
          title="本机暂存不可用，请先复制编辑内容，避免丢失。"
        />
      )}
      <Collapse
        size="small"
        items={[
          {
            key: 'metadata',
            label: '修订信息',
            children: (
              <Descriptions
                size="small"
                column={1}
                items={[
                  { key: 'project', label: '项目', children: projectName },
                  { key: 'projectId', label: '项目 ID', children: revision.project_id },
                  { key: 'id', label: '用例 ID', children: revision.testpoint_id },
                  { key: 'author', label: '创建者标识', children: revision.created_by },
                  {
                    key: 'created',
                    label: '创建时间',
                    children: new Date(revision.created_at).toLocaleString('zh-CN'),
                  },
                ]}
              />
            ),
          },
        ]}
      />
      <h3>
        {legacy ? '旧格式实现包' : '测试规则 JSON'}{' '}
        {(readOnly || legacy) && <small>（只读）</small>}
      </h3>
      {editorOpen &&
        (!legacy ? (
          <Alert
            className="backend-library-form-notice"
            type="info"
            title="暂定 JSON 格式，待与后端解析脚本对齐"
            description="当前只保存到本机；解析脚本和实现包装配接入后，才能提交后端并执行。模板中的路径和断言请按实际接口修改。"
          />
        ) : (
          <Alert
            className="backend-library-form-notice"
            type="info"
            title="旧实现包保留只读展示"
            description="已有后端实现保留原内容；新建修订后默认使用测试 JSON。"
          />
        ))}
      {editorOpen ? (
        <>
          <div className="backend-implementation-editor">
            <Suspense fallback={<Spin />}>
              <JsonEditor
                value={text}
                readOnly={readOnly || legacy || busy}
                onChange={updateText}
              />
            </Suspense>
          </div>
        </>
      ) : (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="此修订尚未保存测试实现">
          <Button disabled={readOnly || busy} onClick={addImplementation}>
            添加实现
          </Button>
        </Empty>
      )}
      <Drawer title="修订历史" open={historyOpen} onClose={() => setHistoryOpen(false)} width={420}>
        {history.status === 'loading' ? (
          <Spin aria-label="正在读取修订历史" />
        ) : history.status === 'error' ? (
          <Alert
            type="error"
            showIcon
            title="读取历史失败"
            description={history.message}
            action={
              <Button
                size="small"
                onClick={() => {
                  setHistory({ status: 'loading' })
                  setHistoryReload((value) => value + 1)
                }}
              >
                重试
              </Button>
            }
          />
        ) : (
          <div className="backend-revision-history">
            {history.data.map((item) => (
              <button key={item.revision_ver} onClick={() => showRevision(item.revision_ver)}>
                <strong>
                  r{item.revision_ver} · {item.name}
                </strong>
                <span>
                  {item.proj_ver} <RevisionBadge status={item.status} />
                </span>
                <span>{item.description || '暂无描述'}</span>
              </button>
            ))}
          </div>
        )}
      </Drawer>
      <Modal
        title="冻结修订"
        open={freezeOpen}
        okText="确认冻结"
        cancelText="取消"
        confirmLoading={busy}
        closable={!busy}
        maskClosable={!busy}
        keyboard={!busy}
        cancelButtonProps={{ disabled: busy }}
        onCancel={() => setFreezeOpen(false)}
        onOk={() => void freeze()}
      >
        冻结 r{version} 后，其实现不可修改。后续修改需要新建修订。
      </Modal>
      <Modal
        title="新建修订"
        open={createOpen}
        forceRender
        okText="创建修订"
        cancelText="取消"
        confirmLoading={busy}
        closable={!busy}
        maskClosable={!busy}
        keyboard={!busy}
        cancelButtonProps={{ disabled: busy }}
        okButtonProps={{
          'aria-label': '创建修订',
          disabled: versions.status !== 'ready' || !versions.data.length,
        }}
        onCancel={() => setCreateOpen(false)}
        onOk={() => form.submit()}
      >
        <Form
          name="backend-create-revision"
          form={form}
          layout="vertical"
          disabled={busy}
          onFinish={submitRevision}
        >
          {actionError && (
            <Alert
              className="backend-library-form-notice"
              type="error"
              showIcon
              title="创建失败"
              description={actionError}
            />
          )}
          <Form.Item
            name="proj_ver"
            label="项目版本"
            rules={[{ required: true, message: '请选择项目版本' }]}
          >
            <Select
              aria-label="项目版本"
              loading={versions.status === 'loading'}
              options={
                versions.status === 'ready'
                  ? versions.data.map((item) => ({ value: item, label: item }))
                  : []
              }
            />
          </Form.Item>
          {versions.status === 'error' && (
            <Alert
              className="backend-library-form-notice"
              type="error"
              title="读取项目版本失败"
              description={versions.message}
              action={
                <Button
                  size="small"
                  onClick={() => {
                    setVersions({ status: 'loading' })
                    setVersionReload((value) => value + 1)
                  }}
                >
                  重试
                </Button>
              }
            />
          )}
          {versions.status === 'ready' && !versions.data.length && (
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
    </>
  )
}
