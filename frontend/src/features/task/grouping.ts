import type { LocalTask } from '../../types/library'
import type { DemoRun, RunItem } from '../../types/platform'

export const UNVERSIONED_TASK_GROUP_KEY = '__unversioned__'

export const RESULT_STATUS_PRIORITY: readonly RunItem['status'][] = [
  'failed',
  'error',
  'not_run',
  'passed',
]

export interface TaskGroup {
  key: string
  label: string
  items: LocalTask[]
  lockedCount: number
  draftCount: number
}

export interface RunGroup {
  key: string
  taskId: string
  taskName: string
  projectVersion: string
  items: DemoRun[]
  latest: DemoRun
}

export interface RunResultGroup {
  status: RunItem['status']
  items: RunItem[]
}

/** 按项目版本把任务聚合成目录；未标注版本的分组始终放在最后。 */
export function groupTasksByVersion(tasks: LocalTask[]): TaskGroup[] {
  const buckets = new Map<string, TaskGroup>()
  let unversioned: TaskGroup | undefined

  for (const task of tasks) {
    const version = task.projectVersion?.trim() ?? ''
    const isUnversioned = version.length === 0
    const key = isUnversioned ? UNVERSIONED_TASK_GROUP_KEY : version
    const label = isUnversioned ? '未标注版本' : version

    let group = isUnversioned ? unversioned : buckets.get(key)
    if (!group) {
      group = {
        key,
        label,
        items: [],
        lockedCount: 0,
        draftCount: 0,
      }
      if (isUnversioned) {
        unversioned = group
      } else {
        buckets.set(key, group)
      }
    }

    group.items.push(task)
    if (task.status === 'locked') {
      group.lockedCount += 1
    } else {
      group.draftCount += 1
    }
  }

  const groups = Array.from(buckets.values())
  if (unversioned) groups.push(unversioned)
  return groups
}

/** 按所属任务聚合成目录，保留首次出现顺序（最新执行所在任务靠前）。 */
export function groupRunsByTask(
  runs: DemoRun[],
  taskNameById?: Map<string, string>,
): RunGroup[] {
  const buckets = new Map<string, RunGroup>()

  for (const run of runs) {
    const key = run.taskId || run.taskName || run.id
    let group = buckets.get(key)
    if (!group) {
      const taskName =
        run.taskName ||
        (run.taskId ? taskNameById?.get(run.taskId) : undefined) ||
        run.taskId ||
        '未命名任务'
      group = {
        key,
        taskId: run.taskId,
        taskName,
        projectVersion: run.projectVersion?.trim() ?? '',
        items: [],
        latest: run,
      }
      buckets.set(key, group)
    }
    if (!group.projectVersion && run.projectVersion?.trim()) {
      group.projectVersion = run.projectVersion.trim()
    }
    group.items.push(run)
  }

  return Array.from(buckets.values())
}

/** 按失败优先顺序（失败 → 错误 → 未运行 → 通过）分组，省略空组。 */
export function groupRunResultsFailureFirst(results: RunItem[]): RunResultGroup[] {
  const buckets = new Map<RunItem['status'], RunItem[]>()
  for (const status of RESULT_STATUS_PRIORITY) {
    buckets.set(status, [])
  }
  for (const result of results) {
    const list = buckets.get(result.status)
    if (list) list.push(result)
  }
  return RESULT_STATUS_PRIORITY.map((status) => ({
    status,
    items: buckets.get(status) ?? [],
  })).filter((group) => group.items.length > 0)
}

/** 默认展开非通过分组；若全部通过则默认展开“通过”组。 */
export function defaultExpandedResultGroups(groups: RunResultGroup[]): string[] {
  const nonPassed = groups.filter((group) => group.status !== 'passed').map((group) => group.status)
  if (nonPassed.length > 0) return nonPassed
  return groups.some((group) => group.status === 'passed') ? ['passed'] : []
}

/** 按失败优先顺序展平结果，用于默认选中首条异常用例。 */
export function orderRunResultsFailureFirst(results: RunItem[]): RunItem[] {
  return groupRunResultsFailureFirst(results).flatMap((group) => group.items)
}
