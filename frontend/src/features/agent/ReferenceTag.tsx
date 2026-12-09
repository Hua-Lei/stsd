import { useEffect, useState } from 'react'
import { Tag } from 'antd'
import { LinkOutlined } from '@ant-design/icons'
import { getFullLibraryTree } from '../library/api'
import { getRun } from '../task/api'
import type { FullLibraryTreeNode } from '../library/types'
import { referenceKindNames } from './references'
import type { ContextReference } from './types'

interface Entry {
  name: string
  detail: string
}

const treeCache = new Map<string, Promise<Map<string, Entry>>>()
const runCache = new Map<string, Promise<string>>()

function flatten(
  nodes: FullLibraryTreeNode[],
  parentPath = '',
  entries = new Map<string, Entry>(),
) {
  for (const node of nodes) {
    const path = parentPath ? `${parentPath} / ${node.name}` : node.name
    entries.set(node.node_id, { name: node.name, detail: path })
    if (node.node_type === 'section') flatten(node.children, path, entries)
  }
  return entries
}

function loadTree(projectId: string) {
  let pending = treeCache.get(projectId)
  if (!pending) {
    pending = getFullLibraryTree(projectId)
      .then((tree) => flatten(tree))
      .catch((error) => {
        treeCache.delete(projectId)
        throw error
      })
    treeCache.set(projectId, pending)
  }
  return pending
}

function loadRunName(runId: string) {
  let pending = runCache.get(runId)
  if (!pending) {
    pending = getRun(runId)
      .then((run) => run.task_name || run.run_id)
      .catch((error) => {
        runCache.delete(runId)
        throw error
      })
    runCache.set(runId, pending)
  }
  return pending
}

/** 把后端保存的引用 ID 解析成项目、目录、用例或执行记录名称。 */
export default function ReferenceTag({
  projectId,
  reference,
  onClick,
}: {
  projectId: string
  reference: ContextReference
  onClick?: () => void
}) {
  const [resolved, setResolved] = useState<Entry | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!projectId || reference.kind === 'project_version') return
    let active = true
    const load =
      reference.kind === 'task_run'
        ? loadRunName(reference.target_id).then((name) => ({ name, detail: reference.target_id }))
        : loadTree(projectId).then((tree) => tree.get(reference.target_id))
    load
      .then((entry) => {
        if (!active) return
        if (entry) setResolved(entry)
        else setFailed(true)
      })
      .catch(() => {
        if (active) setFailed(true)
      })
    return () => {
      active = false
    }
  }, [projectId, reference.kind, reference.target_id])

  const name =
    reference.kind === 'project_version'
      ? reference.target_id
      : (resolved?.name ?? (failed || !projectId ? reference.target_id : '读取中…'))

  return (
    <Tag
      icon={<LinkOutlined aria-hidden="true" />}
      onClick={onClick}
      title={failed || !projectId ? '无法读取该引用对象的名称' : resolved?.detail}
    >
      {referenceKindNames[reference.kind]} · {name}
      {reference.revision_ver ? ` · r${reference.revision_ver}` : ''}
    </Tag>
  )
}
