import { useEffect, useMemo, useRef, useState } from 'react'
import { Alert, App, Button, Empty, Modal, Select, Spin } from 'antd'
import { addTaskItems, listTasks } from '../features/task/api'
import type { AddItemsResult, TaskSummary } from '../features/task/types'
import type { TestPointTreeNode } from '../features/library/types'
import RevisionPinPicker from './RevisionPinPicker'

export default function AddLibraryCasesToTask({
  projectId,
  selection,
  actorId,
  onClose,
}: {
  projectId: string
  selection: TestPointTreeNode[] | null
  actorId: string
  onClose: () => void
}) {
  const { message } = App.useApp()
  const [tasks, setTasks] = useState<TaskSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [reload, setReload] = useState(0)
  const [taskId, setTaskId] = useState<string>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [result, setResult] = useState<AddItemsResult | null>(null)
  const [pins, setPins] = useState<Record<string, number>>({})
  const pinTargets = useMemo(
    () =>
      (selection ?? []).map((point) => ({
        id: point.node_id,
        name: point.name,
      })),
    [selection],
  )
  const lock = useRef(false)
  const open = selection !== null
  useEffect(() => {
    if (!open) return
    beginRead()
    const controller = new AbortController()
    listTasks(projectId, { signal: controller.signal })
      .then((items) => {
        if (controller.signal.aborted) return
        const sameProject = items.filter((task) => task.project_id === projectId)
        setTasks(sameProject)
        setTaskId(sameProject.find((task) => task.status === 'DRAFT')?.task_id)
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted)
          setError(reason instanceof Error ? reason.message : '读取任务失败')
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [open, selection, projectId, reload])
  function beginRead() {
    setLoading(true)
    setTasks([])
    setError('')
    setTaskId(undefined)
    setResult(null)
  }
  async function submit() {
    if (
      !selection?.length ||
      !taskId ||
      lock.current ||
      !tasks.some((task) => task.task_id === taskId && task.status === 'DRAFT')
    )
      return
    lock.current = true
    setSaving(true)
    setError('')
    try {
      const receipt = await addTaskItems(
        projectId,
        taskId,
        selection.map((point) => point.node_id),
        pins,
        { actorId },
      )
      if (receipt.task_id !== taskId) throw new Error('任务回执与所选任务不一致。')
      setResult(receipt)
      void message.info(`已加入 ${receipt.added.length} 项，${receipt.rejected.length} 项未加入`)
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : '加入任务失败')
    } finally {
      lock.current = false
      setSaving(false)
    }
  }
  return (
    <>
      <Modal
        title="将所选用例加入已有任务"
        open={open}
        width={720}
        okText="确认加入任务"
        cancelText="关闭"
        confirmLoading={saving}
        okButtonProps={{
          disabled: loading || !taskId || result !== null,
        }}
        cancelButtonProps={{ disabled: saving }}
        closable={!saving}
        maskClosable={!saving}
        keyboard={!saving}
        onCancel={onClose}
        onOk={() => void submit()}
      >
        <p>所选 {selection?.length ?? 0} 条用例；只加入勾选的用例，不包含目录中的其他用例。</p>
        <Alert
          type="info"
          showIcon
          title="可以为每条用例指定要加入的修订"
          description="默认选择该用例当前最新的已冻结修订；草稿修订不能加入任务。没有已冻结修订的用例会被后端拒绝。"
        />
        {loading ? (
          <Spin aria-label="读取已有任务" />
        ) : (
          <Select
            aria-label="选择已有任务"
            className="backend-task-select"
            value={taskId}
            disabled={saving}
            placeholder="选择当前项目的草稿任务"
            options={tasks.map((task) => ({
              value: task.task_id,
              disabled: task.status !== 'DRAFT',
              label: `${task.title || task.task_id} · ${task.project_version} · ${task.status === 'DRAFT' ? '草稿' : '已锁定'}`,
            }))}
            onChange={(id) => {
              setTaskId(id)
              setResult(null)
              setError('')
            }}
          />
        )}
        {!loading && !error && !tasks.some((task) => task.status === 'DRAFT') && (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="当前项目没有可加入的草稿任务，请先通过任务模块或接口创建。"
          />
        )}
        {!loading && (
          <RevisionPinPicker
            testpoints={pinTargets}
            value={pins}
            onChange={setPins}
            disabled={saving}
          />
        )}
        {error && (
          <Alert
            type="error"
            showIcon
            title="任务操作失败"
            description={error}
            action={
              <Button
                disabled={saving}
                onClick={() => {
                  beginRead()
                  setReload((n) => n + 1)
                }}
              >
                重新读取任务
              </Button>
            }
          />
        )}
        {result && (
          <section aria-label="加入任务回执">
            <p>
              后端回执：成功 {result.added.length} 项，未加入 {result.rejected.length}{' '}
              项；任务清单版本 {result.rev}。
            </p>
            <ul>
              {result.added.map((item) => (
                <li key={item.testpoint_id}>
                  {item.name || item.testpoint_id} · r{item.revision_ver}：已加入
                </li>
              ))}
              {result.rejected.map((item, index) => (
                <li key={`${item.testpoint_id}:${index}`}>
                  {selection?.find((point) => point.node_id === item.testpoint_id)?.name ||
                    item.testpoint_id}
                  ：
                  {item.reason === 'DUPLICATE'
                    ? '任务中已存在或请求重复'
                    : item.reason === 'NOT_FOUND'
                      ? '没有可加入的冻结修订（可能不存在、已删除或不属于该项目）'
                      : item.reason === 'REVISION_NOT_FOUND'
                        ? '指定的修订不存在、未冻结或不属于该项目'
                        : item.reason}
                </li>
              ))}
            </ul>
          </section>
        )}
      </Modal>
    </>
  )
}
