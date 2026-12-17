import { test, expect, type Page } from '@playwright/test'
import type { RunSummary, TaskSummary } from '../src/features/task/types'

test.setTimeout(60_000)
const projectId = 'project-stats-a'
const otherProjectId = 'project-stats-b'
const task = (id: string, owner = projectId): TaskSummary => ({
  task_id: id, project_id: owner, project_version: 'v0.1', title: id,
  status: 'DRAFT', rev: 0, item_count: 0, created_at: '2026-12-08T00:00:00Z', updated_at: null,
})
const run = (id: string, taskId: string, receivedAt: string): RunSummary => ({
  run_id: id, task_id: taskId, task_name: taskId, project_version: 'v0.1', received_at: receivedAt,
  counts: { total: 3, passed: 2, failed: 1, error: 0, not_run: 0 },
})
async function mockStats(page: Page, twoProjects = false) {
  const ids = twoProjects ? [projectId, otherProjectId] : [projectId]
  const state = {
    tasks: [task('task-a')],
    runs: [run('run-latest', 'task-a', '2026-12-08T09:00:00Z'), run('run-old', 'task-a', '2026-12-07T09:00:00Z')],
    failTasks: false,
    failRuns: false,
    waitTasks: undefined as ((id: string) => Promise<void>) | undefined,
    reads: [] as string[],
  }
  await page.addInitScript(() => {
    if (localStorage.getItem('stsd.platform.v1')) return
    localStorage.setItem('stsd.platform.v1', JSON.stringify({
      schemaVersion: 2, activeProjectId: '', projects: [], notifications: [],
      account: { id: 'stats-user', name: '统计测试', email: 'stats@example.test' },
      preferences: { navWidth: 184, notifyAI: true, notifyTasks: true, notifyUpdates: true,
        modelName: '', modelUrl: '', promptTemplates: [] },
    }))
  })
  const project = (id: string) => ({
    project_id: id, name: id === projectId ? '统计项目 A' : '统计项目 B',
    web_config: {}, created_at: '2026-12-08T00:00:00Z',
  })
  await page.route((url) => url.pathname.startsWith('/api/'), async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname
    expect(route.request().method()).toBe('GET')
    state.reads.push(path)
    const json = (data: unknown, status = 200) => route.fulfill({ status, json: data })
    if (path === '/api/users/stats-user/projects') return json(ids.map(project))
    if (path === '/api/results/runs') {
      if (state.failRuns) return json({ error: { message: '模拟执行记录读取失败' } }, 500)
      return json(state.runs.filter((r) => r.task_id === url.searchParams.get('task_id')))
    }
    const parts = path.split('/').filter(Boolean)
    if (parts[1] === 'projects' && ids.includes(parts[2])) {
      const id = parts[2]
      if (parts.length === 3) return json(project(id))
      if (parts[3] === 'versions') return json(parts.length === 4 ? ['v0.1'] : {
        project_id: id, proj_ver: 'v0.1', docs: [], created_at: '2026-12-08T00:00:00Z',
      })
      if (parts[3] === 'members') return json([{ project_id: id, user_id: 'stats-user', name: '统计测试', email: null }])
      if (parts[3] === 'library' && parts[4] === 'tree') return json([])
      if (parts[3] === 'tasks') {
        if (parts.length === 4) {
          await state.waitTasks?.(id)
          if (state.failTasks) return json({ error: { message: '模拟任务列表读取失败' } }, 500)
          return json(state.tasks.filter((t) => t.project_id === id))
        }
        return json({ ...state.tasks.find((t) => t.task_id === parts[4]), items: [] })
      }
    }
    return json({ error: { message: `未模拟的请求 ${path}` } }, 500)
  })
  return state
}

test('项目统计：直接进入与刷新可读取任务和最新结果，加载时不显示假零', async ({ page }) => {
  const api = await mockStats(page)
  let release!: () => void
  const gate = new Promise<void>((resolve) => { release = resolve })
  api.waitTasks = () => gate
  await page.goto('/#project')
  const count = page.locator('.project-task-stat strong')
  await expect(count).toHaveAttribute('aria-busy', 'true')
  await expect(count).toHaveText(/—\s*个/)
  await expect(page.locator('.project-run-stat h3')).toContainText('正在读取')
  api.waitTasks = undefined
  release()
  await expect(count).toHaveText(/1\s*个/)
  await expect(page.locator('.project-run-stat h3')).toContainText('RUN-LATEST')
  await expect(page.locator('.project-run-stat')).toContainText('67%')
  await expect(page.locator('.project-run-stat')).toContainText('共 3 条用例')
  expect(api.reads.some((path) => /\/tasks\/[^/]+$/.test(path))).toBe(false)
  await page.reload()
  await expect(count).toHaveText(/1\s*个/)
  await expect(page.locator('.project-run-stat h3')).toContainText('RUN-LATEST')
})

test('项目统计：任务读取失败显示未知，可重试，后端空列表才显示零', async ({ page }) => {
  const api = await mockStats(page)
  api.failTasks = true
  await page.goto('/#project')
  const count = page.locator('.project-task-stat strong')
  await expect(count).toHaveText(/—\s*个/)
  await expect(page.getByRole('button', { name: '重试任务统计', exact: true })).toHaveAttribute('title', '模拟任务列表读取失败')
  await expect(page.locator('.project-run-stat')).toContainText('最新测试结果读取失败')
  api.failTasks = false
  await page.getByRole('button', { name: '重试任务统计', exact: true }).click()
  await expect(count).toHaveText(/1\s*个/)
  api.tasks = []
  await page.getByRole('button', { name: '用例库', exact: true }).click()
  await page.getByRole('button', { name: '项目管理', exact: true }).click()
  await expect(count).toHaveText(/0\s*个/)
  await expect(page.locator('.project-run-stat h3')).toContainText('暂无执行')
})

test('项目统计：结果读取失败不影响任务总数，结果可以重试', async ({ page }) => {
  const api = await mockStats(page)
  api.failRuns = true
  await page.goto('/#project')
  await expect(page.locator('.project-task-stat strong')).toHaveText(/1\s*个/)
  await expect(page.locator('.project-run-stat')).toContainText('模拟执行记录读取失败')
  await expect(page.locator('.project-run-stat .ratio-ring')).toHaveCount(0)
  api.failRuns = false
  await page.getByRole('button', { name: '重试最新测试结果', exact: true }).click()
  await expect(page.locator('.project-run-stat h3')).toContainText('RUN-LATEST')
  await expect(page.locator('.project-task-stat strong')).toHaveText(/1\s*个/)
})

test('项目统计：访问任务页后返回仍正确，从其他页面返回会读取最新任务数量', async ({ page }) => {
  const api = await mockStats(page)
  await page.goto('/#project')
  await expect(page.locator('.project-task-stat strong')).toHaveText(/1\s*个/)
  await page.getByRole('button', { name: '任务 & 结果', exact: true }).click()
  await expect(page.getByRole('row').filter({ hasText: 'task-a' })).toBeVisible()
  await page.getByRole('button', { name: '项目管理', exact: true }).click()
  await expect(page.locator('.project-task-stat strong')).toHaveText(/1\s*个/)
  await page.getByRole('button', { name: '用例库', exact: true }).click()
  api.tasks.push(task('task-new'))
  api.runs.push(run('run-newest', 'task-new', '2026-12-08T10:00:00Z'))
  await page.getByRole('button', { name: '项目管理', exact: true }).click()
  await expect(page.locator('.project-task-stat strong')).toHaveText(/2\s*个/)
  await expect(page.locator('.project-run-stat h3')).toContainText('RUN-NEWEST')
})

test('项目统计：切换项目后旧请求不会覆盖新项目的统计', async ({ page }) => {
  const api = await mockStats(page, true)
  api.tasks.push(task('task-b-1', otherProjectId), task('task-b-2', otherProjectId))
  let release!: () => void
  const gate = new Promise<void>((resolve) => { release = resolve })
  api.waitTasks = (id) => id === projectId ? gate : Promise.resolve()
  await page.goto('/#project')
  await expect(page.locator('.project-task-stat strong')).toHaveAttribute('aria-busy', 'true')
  await page.getByRole('combobox', { name: '选择项目', exact: true }).click()
  await page.locator('.ant-select-dropdown:visible').getByText('统计项目 B', { exact: true }).click()
  await expect(page.getByRole('heading', { name: '统计项目 B', exact: true })).toBeVisible()
  await expect(page.locator('.project-task-stat strong')).toHaveText(/2\s*个/)
  release()
  await expect(page.locator('.project-task-stat strong')).toHaveText(/2\s*个/)
  await expect(page.locator('.project-run-stat h3')).toContainText('暂无执行')
})
