import type { TestPointStatus } from '../features/library/types'

interface StatusMarkProps {
  status: TestPointStatus | null
}

/** 根据测试点的修订状态显示颜色标记和状态说明。 */
export default function StatusMark({ status }: StatusMarkProps) {
  if (!status) return <span className="status-space" />
  const text = status === 'frozen' ? 'Frozen' : 'In revision'
  return <span className={`status-mark status-mark--${status}`} role="img" aria-label={text} title={text} />
}
