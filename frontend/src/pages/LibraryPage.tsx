import { useEffect, useRef, useState } from 'react'
import { Alert, App, Button, Form, Input, Modal, Select } from 'antd'
import type { CaseAction, LibraryData, LibrarySetter, TestPoint } from '../types/library'
import CaseTree from '../components/CaseTree'
import CaseDetails from '../components/CaseDetails'
import {
  createPoint,
  downloadJson,
  newRevision,
  now,
  parseDocument,
  savePoint,
  setPointStatus,
} from '../features/library/workspace'
import { insertNode, removeNode, renameNode, sectionsIn } from '../features/library/tree'
import { frozenSnapshot } from '../features/platform/store'

interface Props {
  library: LibraryData
  onChange: LibrarySetter
  query: string
  onQueryChange: (value: string) => void
  activeId: string
  onActivate: (id: string) => void
  onUpdate: (id: string) => void
}
type Dialog = { kind: 'case' | 'folder' | 'edit' | 'move'; id?: string } | null
export default function LibraryPage({
  library,
  onChange,
  query,
  onQueryChange,
  activeId,
  onActivate,
  onUpdate,
}: Props) {
  const { message, modal } = App.useApp()
  const [selectedIds, setSelectedIds] = useState<string[]>([]),
    [expandedIds, setExpandedIds] = useState(['api-cases', 'users', 'auth'])
  const [dialog, setDialog] = useState<Dialog>(null),
    [taskIds, setTaskIds] = useState<string[]>([]),
    [taskId, setTaskId] = useState('regression')
  const [runResult, setRunResult] = useState<{ name: string; passed: boolean } | null>(null)
  const [form] = Form.useForm<{ name: string; description: string; parent: string }>()
  const timers = useRef<ReturnType<typeof setTimeout>[]>([])
  useEffect(() => () => timers.current.forEach(clearTimeout), [])
  function openTask(ids: string[]) {
    setTaskId(
      library.tasks.find((task) => task.id === taskId && task.status !== 'locked')?.id ??
        library.tasks.find((task) => task.status !== 'locked')?.id ??
        '',
    )
    setTaskIds(ids)
  }
  function updatePoint(id: string, transform: (point: TestPoint) => TestPoint) {
    onChange((current) =>
      current.testPoints[id]
        ? {
            ...current,
            testPoints: { ...current.testPoints, [id]: transform(current.testPoints[id]) },
          }
        : current,
    )
  }
  function openDialog(kind: NonNullable<Dialog>['kind'], id?: string) {
    form.resetFields()
    form.setFieldsValue({
      name: id ? library.testPoints[id]?.name : '',
      description: id ? library.testPoints[id]?.description : '',
      parent: sectionsIn(library.tree)[0]?.value ?? '',
    })
    setDialog({ kind, id })
  }
  function save(id: string, text: string) {
    try {
      const doc = parseDocument(text)
      if (library.testPoints[id]?.status === 'frozen')
        throw new Error('冻结版本只读，请先新建修订。')
      updatePoint(id, (point) => savePoint(point, doc))
      void message.success('JSON 已保存到本机')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : '保存失败')
    }
  }
  function run(point: TestPoint) {
    if (point.runStatus === 'running') return
    const revision = point.revision
    updatePoint(point.id, (p) => ({ ...p, runStatus: 'running' }))
    timers.current.push(
      setTimeout(() => {
        onChange((current) => {
          const latest = current.testPoints[point.id]
          if (
            !latest ||
            latest.revision !== revision ||
            JSON.stringify(latest.json) !== JSON.stringify(point.json)
          )
            return current
          return {
            ...current,
            testPoints: {
              ...current.testPoints,
              [point.id]: { ...latest, runStatus: point.mockOutcome, updatedAt: now() },
            },
          }
        })
        setRunResult({ name: point.name, passed: point.mockOutcome === 'passed' })
      }, 850),
    )
  }
  function action(action: CaseAction, id: string) {
    const point = library.testPoints[id]
    if (!point) return
    if (['run', 'freeze', 'revise'].includes(action)) {
      try {
        const drafts = JSON.parse(localStorage.getItem('stsd.editor-drafts.v2') ?? '{}')
        const draft = drafts[`${point.id}:${point.revision}`]
        if (typeof draft === 'string' && draft !== JSON.stringify(point.json, null, 2)) {
          void message.warning('请先保存当前 JSON，再执行此操作。')
          return
        }
      } catch {
        /* 损坏的草稿存储由编辑器恢复。 */
      }
    }
    if (action === 'run') return run(point)
    if (action === 'task') return openTask([id])
    if (action === 'edit' || action === 'move') return openDialog(action, id)
    if (action === 'export') return downloadJson(point.name, point.json)
    if (action === 'freeze') {
      if (point.status === 'frozen') return
      modal.confirm({
        title: `冻结「${point.name}」的 r${point.revision}？`,
        content: '冻结后此修订只读。后续修改需新建修订，历史内容会保留。',
        okText: '确认冻结',
        onOk: () => {
          updatePoint(id, (p) => setPointStatus(p, 'frozen'))
          void message.success('当前修订已冻结')
        },
      })
      return
    }
    if (action === 'revise') {
      updatePoint(id, newRevision)
      onActivate(id)
      void message.success(`已新建 r${point.revision + 1} 草稿修订`)
      return
    }
    if (action === 'duplicate') {
      const copy = createPoint(`${point.name}（副本）`, point.description)
      copy.json = structuredClone(point.json)
      copy.method = point.method
      copy.path = point.path
      copy.revisions[0].json = structuredClone(copy.json)
      onChange((current) => ({
        ...current,
        tree: insertNode(current.tree, '', { id: copy.id, name: copy.name }),
        testPoints: { ...current.testPoints, [copy.id]: copy },
      }))
      onActivate(copy.id)
      void message.success('已创建独立副本')
      return
    }
    modal.confirm({
      title: `删除「${point.name}」？`,
      content: '删除本地用例及其修订。已冻结任务和已有执行记录仍保留原快照。',
      okText: '删除用例',
      okButtonProps: { danger: true },
      onOk: () => {
        onChange((current) => {
          const points = { ...current.testPoints }
          delete points[id]
          return {
            ...current,
            tree: removeNode(current.tree, id),
            testPoints: points,
            tasks: current.tasks.map((task) =>
              task.status === 'locked'
                ? task
                : {
                    ...task,
                    pointIds: task.pointIds.filter((item) => item !== id),
                  },
            ),
          }
        })
        setSelectedIds((ids) => ids.filter((item) => item !== id))
        if (activeId === id)
          onActivate(Object.keys(library.testPoints).find((item) => item !== id) ?? '')
        void message.success('用例已删除')
      },
    })
  }
  async function submit() {
    const fields = await form.validateFields()
    if (!dialog) return
    if (dialog.kind === 'move' && dialog.id) {
      const point = library.testPoints[dialog.id]
      onChange((current) => ({
        ...current,
        tree: insertNode(removeNode(current.tree, point.id), fields.parent, {
          id: point.id,
          name: point.name,
        }),
      }))
      setExpandedIds((ids) => [...new Set([...ids, fields.parent])])
      void message.success('用例已移动')
    } else if (dialog.kind === 'edit' && dialog.id) {
      const id = dialog.id
      onChange((current) => ({
        ...current,
        tree: renameNode(current.tree, id, fields.name.trim()),
        testPoints: {
          ...current.testPoints,
          [id]: {
            ...current.testPoints[id],
            name: fields.name.trim(),
            description: fields.description,
            updatedAt: now(),
          },
        },
      }))
      void message.success('用例信息已更新')
    } else if (dialog.kind === 'folder') {
      const id = crypto.randomUUID()
      onChange((current) => ({
        ...current,
        tree: insertNode(current.tree, fields.parent, {
          id,
          name: fields.name.trim(),
          children: [],
        }),
      }))
      setExpandedIds((ids) => [...ids, fields.parent, id])
      void message.success('目录已创建')
    } else {
      const point = createPoint(fields.name.trim(), fields.description)
      onChange((current) => ({
        ...current,
        tree: insertNode(current.tree, fields.parent, { id: point.id, name: point.name }),
        testPoints: { ...current.testPoints, [point.id]: point },
      }))
      setExpandedIds((ids) => [...new Set([...ids, fields.parent])])
      onActivate(point.id)
      void message.success('用例已创建')
    }
    setDialog(null)
  }
  const point = library.testPoints[activeId]
  return (
    <>
      <CaseTree
        library={library}
        query={query}
        onQueryChange={onQueryChange}
        activeId={activeId}
        onActivate={onActivate}
        selectedIds={selectedIds}
        onSelected={setSelectedIds}
        expandedIds={expandedIds}
        onExpanded={setExpandedIds}
        onAction={action}
        onCreate={(kind) => openDialog(kind)}
        onBatchTask={() => openTask(selectedIds.filter((id) => !!library.testPoints[id]))}
      />
      <CaseDetails
        key={activeId}
        point={point}
        onSave={save}
        onAction={action}
        onUpdate={onUpdate}
      />
      <Modal
        open={!!dialog}
        forceRender
        title={
          dialog?.kind === 'move'
            ? '移动用例'
            : dialog?.kind === 'edit'
              ? '编辑用例信息'
              : dialog?.kind === 'folder'
                ? '新建目录'
                : '新建用例'
        }
        okText="保存"
        cancelText="取消"
        onCancel={() => setDialog(null)}
        onOk={() => void submit().catch(() => {})}
      >
        <Form
          name="library-case"
          form={form}
          layout="vertical"
          className="dialog-form"
          onFinish={() => void submit()}
        >
          {dialog?.kind !== 'move' && (
            <>
              <Form.Item
                name="name"
                label="名称"
                rules={[
                  { required: true, whitespace: true, message: '请输入名称' },
                  { max: 60, message: '名称最多 60 个字符' },
                ]}
              >
                <Input maxLength={60} placeholder="例如：查询用户列表" />
              </Form.Item>
              {dialog?.kind !== 'folder' && (
                <Form.Item name="description" label="描述">
                  <Input.TextArea
                    rows={3}
                    maxLength={500}
                    placeholder="描述需要验证的行为与预期结果"
                  />
                </Form.Item>
              )}
            </>
          )}
          {dialog?.kind !== 'edit' && (
            <Form.Item
              name="parent"
              label="所属目录"
              rules={[
                {
                  validator: (_, value) =>
                    typeof value === 'string'
                      ? Promise.resolve()
                      : Promise.reject(new Error('请选择目录')),
                },
              ]}
            >
              <Select
                options={[{ value: '', label: '用例库根目录' }, ...sectionsIn(library.tree)]}
              />
            </Form.Item>
          )}
        </Form>
      </Modal>
      <Modal
        open={taskIds.length > 0}
        title="加入本地任务"
        okText="加入任务"
        onCancel={() => setTaskIds([])}
        onOk={() => {
          const chosen = library.tasks.find((task) => task.id === taskId)
          if (!chosen) {
            void message.error('请选择任务')
            return
          }
          if (chosen.status === 'locked') {
            void message.warning('已冻结的任务不能修改，请选择可编辑任务')
            return
          }
          if (taskIds.some((id) => !frozenSnapshot(library, id))) {
            void message.warning('所选用例需要先有一个已冻结的修订')
            return
          }
          onChange((current) => ({
            ...current,
            tasks: current.tasks.map((task) =>
              task.id === taskId
                ? {
                    ...task,
                    pointIds: [
                      ...new Set([
                        ...task.pointIds,
                        ...taskIds.filter((id) => !!current.testPoints[id]),
                      ]),
                    ],
                  }
                : task,
            ),
          }))
          setTaskIds([])
          void message.success(`已将 ${taskIds.length} 个用例加入「${chosen.name}」`)
        }}
      >
        <p className="muted">
          已选择 {taskIds.length}{' '}
          个用例，将固定已有的最近冻结修订。任务仅保存在本机，不会启动真实执行。
        </p>
        {!library.tasks.some((task) => task.status !== 'locked') && (
          <Alert
            type="info"
            title="暂无可编辑任务"
            description={
              <Button
                type="link"
                onClick={() => {
                  setTaskIds([])
                  location.hash = 'tasks'
                }}
              >
                前往任务页创建任务
              </Button>
            }
          />
        )}
        <Select
          aria-label="选择本地任务"
          style={{ width: '100%' }}
          value={taskId}
          onChange={setTaskId}
          options={library.tasks.map((task) => ({
            value: task.id,
            disabled: task.status === 'locked',
            label: `${task.name}（${task.pointIds.length} 个用例）`,
          }))}
        />
      </Modal>
      <Modal
        open={!!runResult}
        title="本地模拟试运行"
        footer={
          <Button type="primary" onClick={() => setRunResult(null)}>
            完成
          </Button>
        }
        onCancel={() => setRunResult(null)}
      >
        <Alert
          type={runResult?.passed ? 'success' : 'error'}
          showIcon
          title={runResult?.passed ? '模拟检查通过' : '模拟检查失败'}
          description={
            runResult?.passed
              ? `${runResult.name}：请求结构与示例断言匹配。`
              : `${runResult?.name}：示例断言预期值与模拟响应不一致。`
          }
        />
        <p className="muted">此处使用假数据演示等待、成功与失败状态，没有发送网络请求。</p>
      </Modal>
    </>
  )
}
