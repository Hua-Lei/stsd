import { CheckOutlined, CloseOutlined, LoadingOutlined, MinusOutlined } from '@ant-design/icons'
import type { RevisionStatus, RunStatus } from '../types/library'

export function RevisionBadge({ status }: { status: RevisionStatus }) {
  return (
    <span className={`state-badge revision-${status}`}>
      <i />
      {status === 'frozen' ? '已冻结' : '修订中'}
    </span>
  )
}
export function RunBadge({ status }: { status: RunStatus }) {
  const labels = { idle: '未运行', passed: '通过', failed: '失败', running: '运行中' }
  const icons = {
    idle: <MinusOutlined aria-hidden="true" />,
    passed: <CheckOutlined aria-hidden="true" />,
    failed: <CloseOutlined aria-hidden="true" />,
    running: <LoadingOutlined aria-hidden="true" />,
  }
  return (
    <span className={`state-badge run-${status}`}>
      {icons[status]}
      {labels[status]}
    </span>
  )
}
