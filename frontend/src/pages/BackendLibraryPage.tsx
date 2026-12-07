import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Alert,
  App,
  Button,
  Dropdown,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Spin,
  Tooltip,
  Tree,
} from 'antd'
import type { MenuProps, TreeDataNode } from 'antd'
import {
  DeleteOutlined,
  DownOutlined,
  EditOutlined,
  FileTextOutlined,
  FolderOutlined,
  ReloadOutlined,
  ScissorOutlined,
} from '@ant-design/icons'
import {
  createSection,
  createTestPoint,
  deleteLibraryNode,
  getFullLibraryTree,
  getLibraryProject,
  getLibraryProjectVersions,
} from '../features/library/api'
import type {
  FullLibraryTreeNode,
  LibraryProject,
  TestPointStatus,
} from '../features/library/types'
import { RevisionBadge } from '../components/StatusMark'
import BackendCaseDetails from '../components/BackendCaseDetails'

type Load<T> =
  { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; data: T }
type LibrarySnapshot = { project: LibraryProject; tree: FullLibraryTreeNode[] }
type CreateKind = 'section' | 'testpoint'
interface CreateValues {
  name: string
  sectionId: string
  projectVersion?: string
  description?: string
}

interface DeletePlan {
  targets: FullLibraryTreeNode[]
  affected: FullLibraryTreeNode[]
}

function makeDeletePlan(tree: FullLibraryTreeNode[], ids: string[]): DeletePlan {
  const selected = new Set(ids)
  const plan: DeletePlan = { targets: [], affected: [] }
  function visit(nodes: FullLibraryTreeNode[], ancestorSelected = false) {
    for (const node of nodes) {
      const included = ancestorSelected || selected.has(node.node_id)
      if (!ancestorSelected && selected.has(node.node_id)) plan.targets.push(node)
      if (included) plan.affected.push(node)
      if (node.node_type === 'section') visit(node.children, included)
    }
  }
  visit(tree)
  return plan
}

function sectionOptions(
  tree: FullLibraryTreeNode[],
  parentPath = '',
): { value: string; label: string }[] {
  return tree.flatMap((node) => {
    if (node.node_type !== 'section') return []
    const path = parentPath ? `${parentPath} / ${node.name}` : node.name
    return [{ value: node.node_id, label: path }, ...sectionOptions(node.children, path)]
  })
}

function flatten(nodes: FullLibraryTreeNode[]): FullLibraryTreeNode[] {
  return nodes.flatMap((node) =>
    node.node_type === 'section' ? [node, ...flatten(node.children)] : [node],
  )
}

function visibleCaseIds(nodes: TreeDataNode[]): string[] {
  return nodes.flatMap((node) =>
    node.children ? visibleCaseIds(node.children) : node.isLeaf ? [String(node.key)] : [],
  )
}

function visibleNodeIds(nodes: TreeDataNode[]): string[] {
  return nodes.flatMap((node) => [String(node.key), ...visibleNodeIds(node.children ?? [])])
}

/** 真实用例库界面；创建和删除成功后重新读取后端树。 */
export default function BackendLibraryPage({
  projectId,
  onProjectLoaded,
}: {
  projectId: string
  onProjectLoaded: (project: LibraryProject) => void
}) {
  const { message } = App.useApp()
  const [form] = Form.useForm<CreateValues>()
  const [library, setLibrary] = useState<Load<LibrarySnapshot>>({ status: 'loading' })
  const [reload, setReload] = useState(0)
  const [activeId, setActiveId] = useState('')
  const [checkedIds, setCheckedIds] = useState<string[]>([])
  const [expandedIds, setExpandedIds] = useState<string[]>([])
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<TestPointStatus | 'all'>('all')
  const [sorted, setSorted] = useState(false)
  const [createKind, setCreateKind] = useState<CreateKind | null>(null)
  const [saving, setSaving] = useState(false)
  const [createError, setCreateError] = useState('')
  const [versions, setVersions] = useState<Load<string[]>>({ status: 'loading' })
  const [versionReload, setVersionReload] = useState(0)
  const [deletePlan, setDeletePlan] = useState<DeletePlan | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const deleteLock = useRef(false)

  useEffect(() => {
    if (createKind !== 'testpoint') return
    const controller = new AbortController()
    getLibraryProjectVersions(projectId, { signal: controller.signal })
      .then((items) => {
        if (controller.signal.aborted) return
        setVersions({ status: 'ready', data: items })
        form.setFieldValue('projectVersion', items[0])
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          setVersions({
            status: 'error',
            message: error instanceof Error ? error.message : '读取项目版本失败',
          })
      })
    return () => controller.abort()
  }, [createKind, projectId, versionReload, form])

  // 进入页面或手动刷新时重新读取；离开页面后停止未完成的请求。
  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }
    Promise.all([getLibraryProject(projectId, options), getFullLibraryTree(projectId, options)])
      .then(([project, tree]) => {
        if (controller.signal.aborted) return
        const nodes = flatten(tree)
        const nodeIds = new Set(nodes.map((n) => n.node_id))
        setLibrary({ status: 'ready', data: { project, tree } })
        setExpandedIds(nodes.filter((n) => n.node_type === 'section').map((n) => n.node_id))
        setCheckedIds((ids) => ids.filter((id) => nodeIds.has(id)))
        setActiveId((id) => (nodeIds.has(id) ? id : ''))
        onProjectLoaded(project)
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          setLibrary({
            status: 'error',
            message: error instanceof Error ? error.message : '读取用例库失败',
          })
      })
    return () => controller.abort()
  }, [projectId, reload, onProjectLoaded])

  const nodes = useMemo(
    () => flatten(library.status === 'ready' ? library.data.tree : []),
    [library],
  )
  const points = nodes.filter((node) => node.node_type === 'testpoint')
  const active = points.find((node) => node.node_id === activeId)
  const checkedNodes = nodes.filter((node) => checkedIds.includes(node.node_id))
  const selectedFolders = checkedNodes.filter((node) => node.node_type === 'section').length
  const selectedCases = checkedNodes.length - selectedFolders

  const visible = useMemo(() => {
    const term = query.trim().toLowerCase()
    function filter(tree: FullLibraryTreeNode[], ancestorMatches = false): TreeDataNode[] {
      const result: TreeDataNode[] = []
      for (const node of tree) {
        const matches = ancestorMatches || node.name.toLowerCase().includes(term)
        if (node.node_type === 'section') {
          const children = filter(node.children, matches)
          if (children.length || (matches && status === 'all'))
            result.push({
              key: node.node_id,
              title: node.name,
              children,
              icon: <FolderOutlined aria-hidden="true" />,
            })
        } else if (matches && (status === 'all' || node.latest_revision_status === status)) {
          result.push({
            key: node.node_id,
            isLeaf: true,
            icon: <FileTextOutlined aria-hidden="true" />,
            title: node.name,
          })
        }
      }
      return sorted
        ? result.sort((a, b) => String(a.title).localeCompare(String(b.title), 'zh-CN'))
        : result
    }
    return filter(library.status === 'ready' ? library.data.tree : [])
  }, [library, query, status, sorted])
  const visibleIds = visibleCaseIds(visible)
  const visibleIdsWithFolders = visibleNodeIds(visible)
  const filtering = !!query.trim() || status !== 'all'
  const folders = useMemo(
    () => sectionOptions(library.status === 'ready' ? library.data.tree : []),
    [library],
  )

  function deleteDisabledReason(ids: string[]): string {
    if (library.status !== 'ready' || saving || deleting) return '请等待当前操作完成'
    if (!ids.length) return '请选择目录或用例'
    const targets = nodes.filter((node) => ids.includes(node.node_id))
    if (targets.length !== ids.length) return '选择已失效，请刷新用例树'
    return ''
  }

  function selectOnly(id: string) {
    if (deleting) return
    setActiveId(id)
    setCheckedIds([id])
  }

  function openDelete(ids: string[]) {
    const reason = deleteDisabledReason(ids)
    if (reason || library.status !== 'ready') {
      if (reason) void message.info(reason)
      return
    }
    setDeleteError('')
    setDeletePlan(makeDeletePlan(library.data.tree, ids))
  }

  async function confirmDelete() {
    if (!deletePlan || deleteLock.current) return
    deleteLock.current = true
    setDeleting(true)
    let completed = 0
    try {
      // 后端没有批量接口，逐项提交；父目录已覆盖的后代不重复提交。
      for (const node of deletePlan.targets) {
        await deleteLibraryNode(node.node_id, { actorId: 'local-library-debug' })
        completed += 1
      }
      void message.success('所选内容已删除')
    } catch (error: unknown) {
      const detail = error instanceof Error ? error.message : '删除请求失败'
      setDeleteError(
        `删除未全部完成：已确认 ${completed}/${deletePlan.targets.length} 个删除请求成功。${detail}。请核对刷新后的目录，再操作剩余条目。`,
      )
    } finally {
      deleteLock.current = false
      setDeleting(false)
      setDeletePlan(null)
      refresh()
    }
  }

  function operationMenu(ids: string[]): MenuProps['items'] {
    const reason = deleteDisabledReason(ids)
    return [
      {
        key: 'delete',
        label: '删除',
        icon: <DeleteOutlined aria-hidden="true" />,
        danger: true,
        disabled: !!reason,
        title: reason || undefined,
      },
      {
        key: 'move',
        label: '移动（接口未接入）',
        icon: <ScissorOutlined aria-hidden="true" />,
        disabled: true,
      },
      {
        key: 'rename',
        label: '重命名（接口未接入）',
        icon: <EditOutlined aria-hidden="true" />,
        disabled: true,
      },
    ]
  }

  function openCreate(kind: CreateKind) {
    form.resetFields()
    form.setFieldsValue({
      sectionId: kind === 'section' ? '' : (active?.parent_id ?? folders[0]?.value),
    })
    setCreateError('')
    setVersions({ status: 'loading' })
    setCreateKind(kind)
  }

  async function submitCreate(values: CreateValues) {
    if (!createKind || saving || library.status !== 'ready') return
    setSaving(true)
    setCreateError('')
    try {
      // 本机联调的操作标识，仅用于当前后端的操作记录。
      const options = { actorId: 'local-library-debug' }
      if (createKind === 'section') {
        await createSection(projectId, values.name.trim(), values.sectionId || null, options)
      } else {
        if (!folders.some((folder) => folder.value === values.sectionId))
          throw new Error('请选择当前项目中的目录。')
        if (
          versions.status !== 'ready' ||
          !values.projectVersion ||
          !versions.data.includes(values.projectVersion)
        )
          throw new Error('请选择当前项目中的有效版本。')
        await createTestPoint(
          projectId,
          {
            section_id: values.sectionId,
            name: values.name.trim(),
            proj_ver: values.projectVersion,
            description: values.description?.trim() ?? '',
          },
          options,
        )
      }
      void message.success(createKind === 'section' ? '目录已创建' : '用例已创建')
      setCreateKind(null)
      setQuery('')
      setStatus('all')
      refresh()
    } catch (error: unknown) {
      setCreateError(error instanceof Error ? error.message : '创建失败，请重试。')
    } finally {
      setSaving(false)
    }
  }

  function refresh() {
    setLibrary({ status: 'loading' })
    setReload((value) => value + 1)
  }

  async function refreshAfterRevisionWrite() {
    try {
      const tree = await getFullLibraryTree(projectId)
      setLibrary((current) =>
        current.status === 'ready' ? { status: 'ready', data: { ...current.data, tree } } : current,
      )
    } catch (error: unknown) {
      void message.warning(
        `修订操作已完成，用例树刷新失败：${error instanceof Error ? error.message : '请手动刷新'}`,
      )
    }
  }

  return (
    <>
      <section className="glass-card tree-panel" aria-label="用例目录">
        <div className="panel-heading">
          <div>
            <span className="eyebrow">CASE LIBRARY</span>
            <h1>
              用例库{' '}
              <span className="count-pill">{library.status === 'ready' ? points.length : '—'}</span>
            </h1>
          </div>
          <div className="panel-heading-actions">
            <Button onClick={() => setSorted(!sorted)}>{sorted ? '原序' : '排序'}</Button>
            <Button
              icon={<ReloadOutlined aria-hidden="true" />}
              onClick={refresh}
              loading={library.status === 'loading'}
              disabled={deleting}
            >
              刷新
            </Button>
          </div>
        </div>
        <div className="backend-library-project">
          <span>
            {library.status === 'ready'
              ? library.data.project.name
              : library.status === 'error'
                ? '本机后端项目读取失败'
                : '正在连接本机后端'}
          </span>
          <div className="backend-library-node-actions" aria-label="目录和用例操作">
            <Tooltip title={deleteDisabledReason(checkedIds) || '删除所选目录或用例'}>
              <span>
                <Button
                  size="small"
                  type="text"
                  danger
                  aria-label="删除所选目录或用例"
                  icon={<DeleteOutlined aria-hidden="true" />}
                  disabled={!!deleteDisabledReason(checkedIds)}
                  onClick={() => openDelete(checkedIds)}
                />
              </span>
            </Tooltip>
            <Tooltip title="移动接口尚未接入">
              <span>
                <Button
                  size="small"
                  type="text"
                  aria-label="移动所选目录或用例"
                  icon={<ScissorOutlined aria-hidden="true" />}
                  disabled
                />
              </span>
            </Tooltip>
            <Tooltip
              title={
                checkedIds.length > 1
                  ? '多选时不能重命名；重命名接口尚未接入'
                  : '重命名接口尚未接入'
              }
            >
              <span>
                <Button
                  size="small"
                  type="text"
                  aria-label="重命名所选目录"
                  icon={<EditOutlined aria-hidden="true" />}
                  disabled
                />
              </span>
            </Tooltip>
            <Dropdown
              trigger={['click']}
              disabled={library.status !== 'ready' || deleting}
              menu={{
                items: [
                  { key: 'testpoint', label: '新建用例' },
                  { key: 'section', label: '新建目录' },
                ],
                onClick: ({ key }) => openCreate(key as CreateKind),
              }}
            >
              <Button disabled={library.status !== 'ready' || deleting}>
                新建 <DownOutlined aria-hidden="true" />
              </Button>
            </Dropdown>
          </div>
        </div>
        {deleteError && (
          <Alert
            className="backend-library-form-notice"
            type="error"
            showIcon
            title="删除未全部完成"
            description={deleteError}
            closable
            onClose={() => setDeleteError('')}
          />
        )}
        <div className="tree-tools">
          <Input
            aria-label="搜索目录或用例名称"
            placeholder="搜索目录或用例名称"
            allowClear
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <div className="filter-row">
            <Select
              aria-label="修订状态筛选"
              value={status}
              onChange={setStatus}
              options={[
                { value: 'all', label: '全部修订状态' },
                { value: 'draft', label: '修订中' },
                { value: 'frozen', label: '已冻结' },
              ]}
            />
            <Select aria-label="运行结果筛选" disabled placeholder="运行结果 · 未接入" />
          </div>
        </div>
        <div className="tree-view-controls">
          <span className="text-tab active">全部用例</span>
          <button className="text-tab" disabled title="后端尚未提供未读更新数据">
            待查看更新
          </button>
          <Button
            size="small"
            disabled={filtering}
            onClick={() =>
              setExpandedIds(
                expandedIds.length
                  ? []
                  : nodes.filter((n) => n.node_type === 'section').map((n) => n.node_id),
              )
            }
          >
            {expandedIds.length ? '全部折叠' : '全部展开'}
          </Button>
        </div>
        <div className="tree-scroll">
          {library.status === 'loading' ? (
            <div className="backend-library-loading">
              <Spin aria-label="正在读取用例树" />
            </div>
          ) : library.status === 'error' ? (
            <Alert type="error" showIcon title="读取用例库失败" description={library.message} />
          ) : visible.length ? (
            <Tree
              blockNode
              checkable
              checkStrictly
              disabled={deleting}
              showIcon
              treeData={visible}
              titleRender={(treeNode) => {
                const id = String(treeNode.key)
                const node = nodes.find((item) => item.node_id === id)
                if (!node) return String(treeNode.title)
                const ids = checkedIds.includes(id) ? checkedIds : [id]
                return (
                  <Dropdown
                    trigger={['contextMenu']}
                    disabled={deleting}
                    onOpenChange={(open) => {
                      if (open && !checkedIds.includes(id)) selectOnly(id)
                    }}
                    menu={{
                      items: operationMenu(ids),
                      onClick: ({ key, domEvent }) => {
                        domEvent.stopPropagation()
                        if (key === 'delete') openDelete(ids)
                      },
                    }}
                  >
                    <span className="backend-library-row" data-node-id={id}>
                      <span>{node.name}</span>
                      {node.node_type === 'testpoint' && (
                        <RevisionBadge status={node.latest_revision_status} />
                      )}
                    </span>
                  </Dropdown>
                )
              }}
              switcherIcon={<DownOutlined aria-hidden="true" />}
              expandedKeys={
                filtering
                  ? nodes.filter((n) => n.node_type === 'section').map((n) => n.node_id)
                  : expandedIds
              }
              onExpand={(keys) => setExpandedIds(keys.map(String))}
              selectedKeys={activeId ? [activeId] : []}
              onSelect={(_, { node }) => selectOnly(String(node.key))}
              checkedKeys={checkedIds}
              onCheck={(keys) => {
                const checked = (Array.isArray(keys) ? keys : keys.checked)
                  .map(String)
                  .filter((id) => visibleIdsWithFolders.includes(id))
                setCheckedIds((previous) => [
                  ...previous.filter((id) => !visibleIdsWithFolders.includes(id)),
                  ...checked,
                ])
              }}
            />
          ) : (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={filtering ? '没有匹配的用例' : '当前项目尚无用例目录和用例'}
            />
          )}
        </div>
        <footer className="tree-footer">
          <span>
            已选 {checkedNodes.length} 项（{selectedFolders} 目录，{selectedCases} 用例）
          </span>
          <Button
            size="small"
            type="text"
            disabled={!visibleIds.length || deleting}
            onClick={() => setCheckedIds((ids) => [...new Set([...ids, ...visibleIds])])}
          >
            选择可见用例
          </Button>
          <Button
            size="small"
            type="text"
            disabled={!checkedIds.length || deleting}
            onClick={() => {
              setCheckedIds([])
              setActiveId('')
            }}
          >
            清空选择
          </Button>
        </footer>
      </section>
      <section className="glass-card editor-panel" aria-label="用例详情">
        <div className="editor-heading">
          <span className="breadcrumb">用例详情 · 后端数据</span>
        </div>
        <div className="backend-library-detail-body">
          {library.status !== 'ready' || !active ? (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="从左侧选择一个用例查看修订" />
          ) : (
            <BackendCaseDetails
              key={active.node_id}
              projectName={library.data.project.name}
              point={active}
              onChanged={refreshAfterRevisionWrite}
            />
          )}
        </div>
      </section>
      <Modal
        open={deletePlan !== null}
        title="确认删除"
        okText="确认删除"
        cancelText="取消"
        confirmLoading={deleting}
        okButtonProps={{ danger: true }}
        cancelButtonProps={{ disabled: deleting }}
        closable={!deleting}
        maskClosable={!deleting}
        keyboard={!deleting}
        onCancel={() => {
          if (!deleting) setDeletePlan(null)
        }}
        onOk={() => void confirmDelete()}
      >
        {deletePlan && (
          <>
            <Alert
              type="warning"
              showIcon
              title="目录内的全部内容也会删除"
              description="按当前后端逻辑，删除目录会同时删除其全部子目录和用例，包括筛选隐藏的内容；用例不会上移到上级目录。"
            />
            <p>
              共影响 {deletePlan.affected.filter((node) => node.node_type === 'section').length}{' '}
              个目录、{deletePlan.affected.filter((node) => node.node_type === 'testpoint').length}{' '}
              个用例。
            </p>
            <ul className="backend-library-delete-list">
              {deletePlan.targets.map((node) => (
                <li key={node.node_id}>
                  {node.node_type === 'section' ? '目录' : '用例'}：{node.name}
                </li>
              ))}
            </ul>
          </>
        )}
      </Modal>
      <Modal
        open={createKind !== null}
        title={createKind === 'section' ? '新建目录' : '新建用例'}
        forceRender
        okText="创建"
        cancelText="取消"
        confirmLoading={saving}
        closable={!saving}
        maskClosable={!saving}
        keyboard={!saving}
        cancelButtonProps={{ disabled: saving }}
        okButtonProps={{
          disabled:
            library.status !== 'ready' ||
            (createKind === 'testpoint' &&
              (!folders.length || versions.status !== 'ready' || !versions.data.length)),
        }}
        onCancel={() => {
          if (!saving) setCreateKind(null)
        }}
        onOk={() => form.submit()}
      >
        <Form
          name="backend-create-node"
          form={form}
          layout="vertical"
          disabled={saving}
          onFinish={submitCreate}
        >
          {createError && (
            <Alert
              type="error"
              showIcon
              title="创建失败"
              description={createError}
              className="backend-library-form-notice"
            />
          )}
          <Form.Item
            name="name"
            label={createKind === 'section' ? '目录名称' : '用例名称'}
            rules={[{ required: true, whitespace: true, message: '请填写名称' }]}
          >
            <Input maxLength={80} />
          </Form.Item>
          <Form.Item
            name="sectionId"
            label={createKind === 'section' ? '上级目录' : '所属目录'}
            rules={[{ required: createKind === 'testpoint', message: '请选择所属目录' }]}
          >
            <Select
              showSearch
              optionFilterProp="label"
              placeholder="选择目录"
              options={
                createKind === 'section'
                  ? [{ value: '', label: '项目根目录' }, ...folders]
                  : folders
              }
            />
          </Form.Item>
          {createKind === 'testpoint' && (
            <>
              {!folders.length && (
                <Alert
                  className="backend-library-form-notice"
                  type="info"
                  title="请先新建一个目录，再创建用例。"
                />
              )}
              <Form.Item
                name="projectVersion"
                label="项目版本"
                rules={[{ required: true, message: '请选择项目版本' }]}
              >
                <Select
                  placeholder="选择项目版本"
                  loading={versions.status === 'loading'}
                  disabled={saving || versions.status !== 'ready'}
                  options={
                    versions.status === 'ready'
                      ? versions.data.map((version) => ({ value: version, label: version }))
                      : []
                  }
                />
              </Form.Item>
              {versions.status === 'error' && (
                <Alert
                  className="backend-library-form-notice"
                  type="error"
                  showIcon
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
                <Alert
                  className="backend-library-form-notice"
                  type="info"
                  title="当前项目暂无版本，请先创建项目版本。"
                />
              )}
              <Form.Item name="description" label="用例描述">
                <Input.TextArea rows={3} />
              </Form.Item>
            </>
          )}
        </Form>
      </Modal>
    </>
  )
}
