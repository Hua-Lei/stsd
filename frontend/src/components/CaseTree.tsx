import { useMemo, useState } from 'react'
import { Button, Dropdown, Empty, Input, Select, Tree, Tooltip } from 'antd'
import type { MenuProps, TreeDataNode } from 'antd'
import {
  ArrowDownOutlined,
  ClearOutlined,
  CopyOutlined,
  DeleteOutlined,
  DownOutlined,
  EditOutlined,
  ExportOutlined,
  FileTextOutlined,
  FolderOpenOutlined,
  FolderOutlined,
  NodeCollapseOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  SearchOutlined,
  SwapOutlined,
} from '@ant-design/icons'
import type { CaseAction, LibraryData, TreeNode } from '../types/library'
import { pointIdsIn } from '../features/library/tree'
import { RevisionBadge, RunBadge } from './StatusMark'

const caseMenu: MenuProps['items'] = [
  { key: 'run', label: '试运行', icon: <PlayCircleOutlined aria-hidden="true" /> },
  { key: 'task', label: '加入任务', icon: <PlusOutlined aria-hidden="true" /> },
  { type: 'divider' },
  { key: 'revise', label: '新建修订', icon: <EditOutlined aria-hidden="true" /> },
  { key: 'edit', label: '编辑信息…', icon: <FileTextOutlined aria-hidden="true" /> },
  { key: 'move', label: '移动至…', icon: <SwapOutlined aria-hidden="true" /> },
  { key: 'duplicate', label: '复制用例', icon: <CopyOutlined aria-hidden="true" /> },
  { key: 'export', label: '导出 JSON', icon: <ExportOutlined aria-hidden="true" /> },
  { type: 'divider' },
  { key: 'delete', label: '删除用例', icon: <DeleteOutlined aria-hidden="true" />, danger: true },
]
interface Props {
  library: LibraryData
  query: string
  onQueryChange: (value: string) => void
  activeId: string
  onActivate: (id: string) => void
  selectedIds: string[]
  onSelected: (ids: string[]) => void
  expandedIds: string[]
  onExpanded: (ids: string[]) => void
  onAction: (action: CaseAction, id: string) => void
  onCreate: (kind: 'case' | 'folder') => void
  onBatchTask: () => void
}
export default function CaseTree({
  library,
  query,
  onQueryChange,
  activeId,
  onActivate,
  selectedIds,
  onSelected,
  expandedIds,
  onExpanded,
  onAction,
  onCreate,
  onBatchTask,
}: Props) {
  const [status, setStatus] = useState('all'),
    [run, setRun] = useState('all'),
    [unreadOnly, setUnreadOnly] = useState(false),
    [sorted, setSorted] = useState(false)
  const count = Object.keys(library.testPoints).length
  const visible = useMemo(() => {
    const filter = (nodes: TreeNode[], ancestorMatches = false): TreeDataNode[] => {
      const output: TreeDataNode[] = []
      for (const node of nodes) {
        const matches =
          ancestorMatches || node.name.toLowerCase().includes(query.trim().toLowerCase())
        if (node.children) {
          const children = filter(node.children, matches)
          if (children.length || (!query && status === 'all' && run === 'all' && !unreadOnly))
            output.push({
              key: node.id,
              title: node.name,
              icon: <FolderOutlined aria-hidden="true" />,
              children,
              selectable: false,
            })
        } else {
          const point = library.testPoints[node.id]
          if (
            point &&
            (matches || point.path.toLowerCase().includes(query.trim().toLowerCase())) &&
            (status === 'all' || status === point.status) &&
            (run === 'all' || run === point.runStatus) &&
            (!unreadOnly || point.unread)
          )
            output.push({
              key: node.id,
              title: node.name,
              icon: <FileTextOutlined aria-hidden="true" />,
              isLeaf: true,
            })
        }
      }
      return sorted
        ? output.sort((a, b) => String(a.title).localeCompare(String(b.title), 'zh-CN'))
        : output
    }
    return filter(library.tree)
  }, [library, query, status, run, unreadOnly, sorted])
  const filteredIds = (nodes: TreeDataNode[]): string[] =>
    nodes.flatMap((node) => (node.children ? filteredIds(node.children) : [String(node.key)]))
  const allVisible = filteredIds(visible)
  const automaticExpand = !!query || status !== 'all' || run !== 'all' || unreadOnly
  const groupKeys = (nodes: TreeDataNode[]): string[] =>
    nodes.flatMap((node) => (node.children ? [String(node.key), ...groupKeys(node.children)] : []))
  const title = (node: TreeDataNode) => {
    const point = library.testPoints[String(node.key)]
    if (!point)
      return (
        <span className="folder-label">
          {String(node.title)}
          <span>{pointIdsIn(findNode(library.tree, String(node.key))?.children ?? []).length}</span>
        </span>
      )
    return (
      <Dropdown
        trigger={['contextMenu']}
        menu={{ items: caseMenu, onClick: ({ key }) => onAction(key as CaseAction, point.id) }}
      >
        <span className="case-row-content">
          <span className="case-row-name" title={point.name}>
            {point.name}
            {point.unread && (
              <Tooltip title="有智能助手写入更新">
                <i className="update-dot" aria-label="有写入更新" />
              </Tooltip>
            )}
          </span>
          <RevisionBadge status={point.status} />
          <RunBadge status={point.runStatus} />
        </span>
      </Dropdown>
    )
  }
  return (
    <section className="glass-card tree-panel" aria-label="用例目录">
      <div className="panel-heading">
        <div>
          <span className="eyebrow">CASE LIBRARY</span>
          <h1>
            用例库 <span className="count-pill">{count}</span>
          </h1>
        </div>
        <div className="panel-heading-actions">
          <Dropdown
            menu={{
              items: [
                { key: 'case', label: '新建用例', icon: <FileTextOutlined aria-hidden="true" /> },
                {
                  key: 'folder',
                  label: '新建目录',
                  icon: <FolderOpenOutlined aria-hidden="true" />,
                },
              ],
              onClick: ({ key }) => onCreate(key as 'case' | 'folder'),
            }}
          >
            <Button icon={<PlusOutlined aria-hidden="true" />}>新建</Button>
          </Dropdown>
          <Button
            size="small"
            type="text"
            icon={<ArrowDownOutlined aria-hidden="true" />}
            onClick={() => setSorted(!sorted)}
            title={sorted ? '恢复原始顺序' : '按名称排序'}
          >
            排序
          </Button>
          <Button
            size="small"
            type="text"
            icon={<NodeCollapseOutlined aria-hidden="true" />}
            onClick={() => onExpanded(expandedIds.length ? [] : groupKeys(visible))}
          >
            {expandedIds.length ? '折叠' : '展开'}
          </Button>
          <Button
            size="small"
            type="text"
            icon={<ClearOutlined aria-hidden="true" />}
            onClick={() => onSelected([])}
          >
            清空选择
          </Button>
        </div>
      </div>
      <div className="tree-tools">
        <Input
          aria-label="搜索用例"
          prefix={<SearchOutlined aria-hidden="true" />}
          allowClear
          value={query}
          onChange={(event) => onQueryChange(event.target.value)}
          placeholder="搜索名称或请求路径"
        />
        <div className="filter-row">
          <Select
            aria-label="筛选修订状态"
            value={status}
            onChange={setStatus}
            options={[
              { value: 'all', label: '所有修订状态' },
              { value: 'draft', label: '修订中' },
              { value: 'frozen', label: '已冻结' },
            ]}
          />
          <Select
            aria-label="筛选运行结果"
            value={run}
            onChange={setRun}
            options={[
              { value: 'all', label: '所有运行结果' },
              { value: 'passed', label: '通过' },
              { value: 'failed', label: '失败' },
              { value: 'idle', label: '未运行' },
            ]}
          />
        </div>
      </div>
      <div className="tree-view-controls">
        <button
          className={!unreadOnly ? 'text-tab active' : 'text-tab'}
          onClick={() => setUnreadOnly(false)}
        >
          全部用例
        </button>
        <button
          className={unreadOnly ? 'text-tab active' : 'text-tab'}
          onClick={() => setUnreadOnly(true)}
        >
          待查看更新 <span>{Object.values(library.testPoints).filter((p) => p.unread).length}</span>
        </button>
        <Tooltip title="展开或折叠所有目录">
          <Button
            type="text"
            size="small"
            aria-label="展开或折叠全部目录"
            icon={<NodeCollapseOutlined aria-hidden="true" />}
            onClick={() => onExpanded(expandedIds.length ? [] : groupKeys(visible))}
          />
        </Tooltip>
      </div>
      <div className="tree-column-labels">
        <span>名称</span>
        <span>修订状态</span>
        <span>最近试跑</span>
      </div>
      <div className="tree-scroll">
        {visible.length ? (
          <Tree
            blockNode
            checkable
            showIcon
            switcherIcon={<DownOutlined aria-hidden="true" />}
            treeData={visible}
            titleRender={title}
            expandedKeys={automaticExpand ? groupKeys(visible) : expandedIds}
            onExpand={(keys) => onExpanded(keys.map(String))}
            selectedKeys={[activeId]}
            onSelect={(keys) => {
              if (keys[0] && library.testPoints[String(keys[0])]) onActivate(String(keys[0]))
            }}
            checkedKeys={selectedIds}
            onCheck={(keys) =>
              onSelected(
                (Array.isArray(keys) ? keys : keys.checked)
                  .map(String)
                  .filter((id) => !!library.testPoints[id]),
              )
            }
          />
        ) : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的用例">
            <Button
              size="small"
              onClick={() => {
                onQueryChange('')
                setStatus('all')
                setRun('all')
                setUnreadOnly(false)
              }}
            >
              清除筛选
            </Button>
          </Empty>
        )}
      </div>
      <footer className="tree-footer">
        <span>
          <i className="update-dot" /> 有写入更新
        </span>
        <Dropdown
          menu={{
            items: [
              { key: 'all', label: '选择可见用例' },
              { key: 'none', label: '取消全部选择' },
              { key: 'task', label: '所选用例加入任务', disabled: !selectedIds.length },
            ],
            onClick: ({ key }) =>
              key === 'task' ? onBatchTask() : onSelected(key === 'all' ? allVisible : []),
          }}
        >
          <Button type="text" size="small">
            已选 {selectedIds.length} 项 <DownOutlined aria-hidden="true" />
          </Button>
        </Dropdown>
      </footer>
    </section>
  )
}
function findNode(nodes: TreeNode[], id: string): TreeNode | undefined {
  for (const node of nodes) {
    if (node.id === id) return node
    const found = node.children && findNode(node.children, id)
    if (found) return found
  }
}
