import { test, expect, type Page } from '@playwright/test'
import { createHash } from 'node:crypto'
import type { SaveImplementationInput, TestPointRevision } from '../src/features/library/types'

const projectId = 'library-api-check'
const cacheKey = `testflow:backend-draft:${projectId}:point-1:1`

async function mockLibrary(
  page: Page,
  failSave = false,
  options: {
    implementation?: boolean
    taskResults?: boolean
    loggedIn?: boolean
    longName?: boolean
    failRuns?: boolean
    failCreate?: boolean
    creatorId?: string
    failFirstMemberRead?: boolean
  } = {},
) {
  const actorId = options.loggedIn ? 'user-current' : 'web-console'
  const caseName = options.longName
    ? '查询用户列表并验证分页参数及返回字段的完整性这是一个用于检查长名称滚动的接口用例'
    : '查询用户'
  await page.addInitScript(
    ({ id, loggedIn }) => {
      if (localStorage.getItem('stsd.platform.v1')) return
      localStorage.setItem(
        'stsd.platform.v1',
        JSON.stringify({
          schemaVersion: 1,
          activeProjectId: id,
          account: loggedIn
            ? { id: 'user-current', name: '当前用户', email: 'user@example.test' }
            : null,
          notifications: [],
          projects: [
            {
              id,
              name: '接口验证项目',
              webConfig: {},
              baseUrl: '',
              createdAt: '',
              ownerId: loggedIn ? 'user-current' : 'guest',
              members: [],
              versions: [{ id: 'v0.1', createdAt: '', requirements: [], openapi: {} }],
              runs: [],
              library: {
                schemaVersion: 2,
                project: { id, name: '接口验证项目', initial: '接', versions: [] },
                tree: [],
                testPoints: {},
                tasks: [],
              },
            },
          ],
          preferences: {
            navWidth: 184,
            notifyTasks: true,
            notifyAI: true,
            notifyUpdates: true,
            modelName: '',
            modelUrl: '',
            promptTemplates: [],
          },
        }),
      )
    },
    { id: projectId, loggedIn: !!options.loggedIn },
  )
  let files: Record<string, string> = {}
  let saved: SaveImplementationInput | undefined
  let trialCount = 0
  let joined: unknown
  let memberReads = 0
  const actors: string[] = []
  let createdInput: unknown
  const createdPoints: TestPointRevision[] = []
  const revision: TestPointRevision = {
    testpoint_id: 'point-1',
    project_id: projectId,
    revision_ver: 1,
    name: caseName,
    description: '',
    proj_ver: 'v0.1',
    status: 'draft',
    implementation: null,
    testpoint_deleted: false,
    created_at: '2026-12-07T00:00:00Z',
    created_by: options.creatorId ?? 'test',
  }
  if (options.implementation) {
    files = {
      'test_api.py':
        'import os\nfrom urllib.request import urlopen\n\ndef test_health():\n    base_url = os.environ["STSD_BASE_URL"]\n    with urlopen(f"{base_url}/api/health") as response:\n        assert response.status == 200\n',
    }
    revision.implementation = {
      kind: 'pytest',
      requirements: { python_version: '3.14', pip: ['pytest'] },
      runtime_spec: { main_file: 'test_api.py' },
      inputs: ['base_url'],
      source: {
        files: [
          {
            path: 'test_api.py',
            content_hash: `sha256:${createHash('sha256').update(files['test_api.py']).digest('hex')}`,
          },
        ],
      },
    }
  }
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (!path.startsWith('/api/')) return route.continue()
    const json = (data: unknown, status = 200) => route.fulfill({ status, json: data })
    if (request.method() !== 'GET') {
      actors.push(request.headers()['x-actor-id'])
      expect(request.headers()['x-actor-id']).toBe(actorId)
    }
    if (path === '/api/users/user-current/projects')
      return json([
        {
          project_id: projectId,
          name: '接口验证项目',
          web_config: {},
          created_at: revision.created_at,
        },
      ])
    if (path === `/api/projects/${projectId}`)
      return json({
        project_id: projectId,
        name: '接口验证项目',
        web_config: { base_url: 'http://example.test' },
        created_at: revision.created_at,
      })
    if (path.endsWith('/versions')) return json(['v0.1'])
    if (path.endsWith('/members')) {
      memberReads += 1
      if (options.failFirstMemberRead && memberReads === 1)
        return json({ error: { message: '模拟用户名读取失败' } }, 500)
      return json([
        { project_id: projectId, user_id: 'test', name: '原创建者', email: null },
        { project_id: projectId, user_id: 'user-current', name: '当前用户', email: null },
      ])
    }
    if (path.endsWith('/versions/v0.1'))
      return json({
        project_id: projectId,
        proj_ver: 'v0.1',
        docs: [],
        created_at: revision.created_at,
      })
    if (path.endsWith('/library/tree')) {
      if (!url.searchParams.has('section_id'))
        return json([
          {
            node_type: 'section',
            node_id: 'section-1',
            project_id: projectId,
            parent_id: null,
            name: '联调目录',
            created_at: revision.created_at,
          },
        ])
      return json([
        ...['point-1', 'point-2'].map((id, index) => ({
          node_type: 'testpoint',
          node_id: id,
          project_id: projectId,
          parent_id: 'section-1',
          name: index === 0 ? revision.name : '尚无冻结修订',
          created_at: revision.created_at,
          latest_revision_ver: index === 0 ? revision.revision_ver : 1,
          latest_revision_status: index === 0 ? revision.status : 'draft',
          latest_frozen_revision_ver: index === 0 && revision.status === 'frozen' ? 1 : null,
        })),
        ...createdPoints.map((point) => ({
          node_type: 'testpoint',
          node_id: point.testpoint_id,
          project_id: projectId,
          parent_id: 'section-1',
          name: point.name,
          created_at: point.created_at,
          latest_revision_ver: 1,
          latest_revision_status: 'draft',
          latest_frozen_revision_ver: null,
        })),
      ])
    }
    if (path.endsWith('/library/testpoints') && request.method() === 'POST') {
      if (options.failCreate) return json({ error: { message: '模拟后端拒绝创建用例' } }, 422)
      createdInput = request.postDataJSON()
      const input = request.postDataJSON()
      const point = {
        ...revision,
        testpoint_id: `point-created-${createdPoints.length + 1}`,
        revision_ver: 1,
        name: input.name,
        description: input.description,
        proj_ver: input.proj_ver,
        created_by: actorId,
        implementation: null,
        status: 'draft' as const,
      }
      createdPoints.push(point)
      return json(
        {
          node_type: 'testpoint',
          node_id: point.testpoint_id,
          project_id: projectId,
          parent_id: input.section_id,
          name: point.name,
          latest_revision_ver: 1,
          latest_revision_status: 'draft',
          latest_frozen_revision_ver: null,
          created_at: point.created_at,
        },
        201,
      )
    }
    if (path.endsWith('/implementation')) {
      if (failSave)
        return json({ error: { code: 'IMPLEMENTATION_INVALID', message: '模拟后端拒绝保存' } }, 422)
      saved = request.postDataJSON() as SaveImplementationInput
      files = saved.files
      for (const item of saved.implementation.source.files)
        expect(item.content_hash).toBe(
          `sha256:${createHash('sha256').update(files[item.path], 'utf8').digest('hex')}`,
        )
      revision.implementation = saved.implementation
      return json(revision)
    }
    if (path.endsWith('/files')) return json(files)
    if (path.endsWith('/freeze')) {
      revision.status = 'frozen'
      return json(revision)
    }
    if (path.endsWith('/trial')) {
      trialCount += 1
      return json({
        testpoint_id: 'point-1',
        revision_ver: revision.revision_ver,
        status: 'failed',
        output: 'AssertionError: expected 200, got 404',
        duration_ms: 12.5,
      })
    }
    if (path.endsWith('/revisions') && request.method() === 'POST') {
      const input = request.postDataJSON()
      revision.revision_ver += 1
      revision.name = input.name
      revision.description = input.description
      revision.created_by = actorId
      revision.status = 'draft'
      revision.implementation = null
      files = {}
      return json(revision, 201)
    }
    if (/\/revisions\/(latest|\d+)$/.test(path))
      return json(
        createdPoints.find((point) => path.includes(`/${point.testpoint_id}/`)) ??
          (path.includes('/point-2/')
            ? { ...revision, testpoint_id: 'point-2', name: '尚无冻结修订', implementation: null }
            : revision),
      )
    if (path === '/api/results/runs') {
      if (options.failRuns) return json({ error: { message: '模拟结果服务失败' } }, 500)
      return json(
        options.taskResults && url.searchParams.get('task_id') === 'task-locked'
          ? [{ run_id: 'run-1', task_id: 'task-locked', received_at: '2020-01-01T00:00:00Z' }]
          : [],
      )
    }
    if (path === '/api/results/runs/run-1')
      return json({
        run_id: 'run-1',
        task_id: 'task-locked',
        received_at: '2020-01-01T00:00:00Z',
        results: [
          { testpoint_id: 'point-1', revision_ver: 1, status: 'passed' },
          { testpoint_id: 'point-2', revision_ver: 1, status: 'error' },
        ],
      })
    if (path.endsWith('/tasks'))
      return json([
        {
          task_id: 'task-locked',
          project_id: projectId,
          project_version: 'v0.1',
          title: '锁定任务',
          status: 'LOCKED',
          rev: 1,
          item_count: 1,
        },
        {
          task_id: 'task-draft',
          project_id: projectId,
          project_version: 'v0.2',
          title: '联调任务',
          status: 'DRAFT',
          rev: 0,
          item_count: 0,
        },
      ])
    if (path.endsWith('/items')) {
      joined = request.postDataJSON()
      return json({
        task_id: 'task-draft',
        rev: 1,
        added: [{ seq: 1, testpoint_id: 'point-1', revision_ver: 1, name: '查询用户' }],
        rejected: [{ testpoint_id: 'point-2', reason: 'NOT_FOUND' }],
      })
    }
    return json({ error: { code: 'UNEXPECTED_REQUEST', message: path } }, 500)
  })
  return {
    saved: () => saved,
    trialCount: () => trialCount,
    joined: () => joined,
    actors,
    caseName,
    createdInput: () => createdInput,
  }
}

async function openCase(page: Page) {
  await page.goto('/#library')
  await page.locator('[data-node-id="point-1"]').click()
  await expect(page.getByRole('heading', { name: '查询用户', exact: true })).toBeVisible()
}

test('列表初始占满、详情收起保留勾选与草稿，宽窄窗口布局可用', async ({ page }, testInfo) => {
  await mockLibrary(page)
  await page.goto('/#library')
  const layout = page.locator('.backend-library-page')
  const list = page.getByRole('region', { name: '用例目录', exact: true })
  const details = page.getByRole('region', { name: '用例详情', exact: true })
  await expect(page.locator('[data-node-id="point-1"]')).toBeVisible()
  await expect(details).not.toBeVisible()
  await expect
    .poll(async () => {
      const outer = await layout.boundingBox()
      const panel = await list.boundingBox()
      return Math.abs(outer!.width - panel!.width)
    })
    .toBeLessThan(3)
  await page.screenshot({ path: testInfo.outputPath('library-list.png'), animations: 'disabled' })
  await page
    .locator('.ant-tree-treenode')
    .filter({ has: page.locator('[data-node-id="point-1"]') })
    .locator('.ant-tree-checkbox')
    .click()
  await expect(details).not.toBeVisible()
  await page.locator('[data-node-id="point-1"]').click()
  await expect(page.getByRole('button', { name: '收起用例详情' })).toBeVisible()
  await expect
    .poll(async () => {
      const left = await list.boundingBox()
      const right = await details.boundingBox()
      return Math.abs(left!.width / right!.width - 0.95 / 1.1)
    })
    .toBeLessThan(0.02)
  await expect(page.locator('.backend-library-page')).not.toContainText('接口验证项目')
  await page.getByRole('button', { name: '添加实现', exact: true }).click()
  await page
    .locator('.backend-implementation-editor .cm-content')
    .fill('def test_keep_draft():\n    assert 2 == 2\n')
  await expect(details).not.toContainText('用例详情 · 后端数据')
  await expect(details).not.toContainText('已从后端读取')
  await expect(details).not.toContainText('pytest 实现')
  await expect(details).not.toContainText('编辑 pytest 文件，保存后可试跑')
  await expect(details).not.toContainText('本地执行模式需在后端环境预先安装依赖')
  await page.screenshot({
    path: testInfo.outputPath('library-details.png'),
    animations: 'disabled',
  })
  await page.getByRole('button', { name: '收起用例详情' }).click()
  await expect(details).not.toBeVisible()
  await expect(page.getByRole('button', { name: '加入任务（1）', exact: true })).toBeEnabled()
  await page.locator('[data-node-id="point-1"]').click()
  await expect(page.locator('.backend-implementation-editor')).toContainText('test_keep_draft')
  await page.setViewportSize({ width: 1200, height: 800 })
  await expect
    .poll(async () => {
      const left = await list.boundingBox()
      const right = await details.boundingBox()
      return Math.abs(left!.width / right!.width - 0.9 / 1.1)
    })
    .toBeLessThan(0.02)
  await page.setViewportSize({ width: 390, height: 844 })
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
    .toBe(true)
  await page.screenshot({ path: testInfo.outputPath('library-mobile.png'), animations: 'disabled' })
})

test('pytest 保存、回读、冻结和真实结果展示；保留原业务 JSON 缓存', async ({ page }) => {
  const api = await mockLibrary(page)
  const oldText = JSON.stringify({ schema_version: '0.1', request: {}, assertions: [] })
  await page.addInitScript(
    ({ key, text }) => {
      if (!localStorage.getItem(key))
        localStorage.setItem(key, JSON.stringify({ baseline: '', text }))
    },
    { key: cacheKey, text: oldText },
  )
  await openCase(page)
  await expect(page.getByText('原本机业务 JSON（保留备份，不会自动转成 Python）')).toBeVisible()
  await page.getByRole('button', { name: '添加实现', exact: true }).click()
  await expect(page.getByRole('button', { name: '试跑' })).toBeDisabled()
  const code = 'def test_api():\n    assert 1 == 2\n'
  await page.locator('.backend-implementation-editor .cm-content').fill(code)
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect(page.getByText('pytest 草稿已保存到后端并回读')).toBeVisible()
  expect(api.saved()?.implementation.inputs).toEqual(['base_url'])
  expect(api.saved()?.files['test_api.py']).toContain('assert 1 == 2')
  await page.evaluate((key) => localStorage.removeItem(`${key}:pytest`), cacheKey)
  await page.reload()
  await page.locator('[data-node-id="point-1"]').click()
  await expect(page.locator('.backend-implementation-editor')).toContainText('assert 1 == 2')
  await page.getByRole('button', { name: '试跑' }).click()
  await expect(page.getByRole('region', { name: '真实试跑结果' })).toContainText('断言失败')
  await expect(page.getByRole('region', { name: '真实试跑结果' })).toContainText(
    'expected 200, got 404',
  )
  expect(api.trialCount()).toBe(1)
  await page.getByRole('button', { name: '冻结', exact: true }).click()
  await page.getByRole('button', { name: '确认冻结', exact: true }).click()
  await expect(page.getByRole('button', { name: '保存草稿' })).toBeDisabled()
  await expect(page.locator('.backend-implementation-editor .cm-content')).toHaveAttribute(
    'contenteditable',
    'false',
  )
  expect(await page.evaluate((key) => JSON.parse(localStorage.getItem(key)!).text, cacheKey)).toBe(
    oldText,
  )
})

test('保存失败保留本机修改，不允许冻结或试跑未保存内容', async ({ page }) => {
  const api = await mockLibrary(page, true)
  await openCase(page)
  await page.getByRole('button', { name: '添加实现', exact: true }).click()
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect(page.getByText('模拟后端拒绝保存')).toBeVisible()
  await expect(page.getByRole('button', { name: '冻结', exact: true })).toBeDisabled()
  await expect(page.getByRole('button', { name: '试跑' })).toBeDisabled()
  expect(api.saved()).toBeUndefined()
  expect(
    await page.evaluate((key) => localStorage.getItem(`${key}:pytest`), cacheKey),
  ).not.toBeNull()
})

test('多选加入同项目草稿任务，展示后端实际修订号与部分拒绝回执', async ({ page }) => {
  const api = await mockLibrary(page)
  await openCase(page)
  await page
    .locator('.ant-tree-treenode')
    .filter({ has: page.locator('[data-node-id="point-2"]') })
    .locator('.ant-tree-checkbox')
    .click()
  await page.getByRole('button', { name: '加入任务（2）', exact: true }).click()
  await expect(page.getByRole('combobox', { name: '选择已有任务' })).toBeVisible()
  await expect(page.getByText('联调任务 · v0.2 · 草稿', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '确认加入任务', exact: true }).click()
  await expect(page.getByRole('region', { name: '加入任务回执' })).toContainText(
    '成功 1 项，未加入 1 项',
  )
  await expect(page.getByRole('region', { name: '加入任务回执' })).toContainText(
    '查询用户 · r1：已加入',
  )
  await expect(page.getByRole('region', { name: '加入任务回执' })).toContainText(
    '没有可加入的冻结修订',
  )
  expect(api.joined()).toEqual({ testpoint_ids: ['point-1', 'point-2'] })
})

test('真实任务结果筛选、请求路径搜索、长名称和固定状态列', async ({ page }, testInfo) => {
  const api = await mockLibrary(page, false, {
    implementation: true,
    taskResults: true,
    longName: true,
  })
  await page.goto('/#library')
  const first = page.locator('[data-node-id="point-1"]')
  const second = page.locator('[data-node-id="point-2"]')
  await expect(first.locator('[data-run-status="passed"]')).toBeVisible()
  await expect(second.locator('[data-run-status="error"]')).toBeVisible()
  await page.screenshot({
    path: testInfo.outputPath('library-columns-full.png'),
    animations: 'disabled',
  })
  await page.getByRole('combobox', { name: '运行结果筛选' }).click()
  await page.locator('.ant-select-dropdown:visible').getByText('通过', { exact: true }).click()
  await expect(first).toBeVisible()
  await expect(second).not.toBeVisible()
  await page.getByRole('combobox', { name: '运行结果筛选' }).click()
  await page
    .locator('.ant-select-dropdown:visible')
    .getByText('全部运行结果', { exact: true })
    .click()
  await expect(second).toBeVisible()
  await page.getByRole('textbox', { name: '搜索名称或请求路径' }).fill('/api/health')
  await expect(first).toBeVisible()
  await expect(second).not.toBeVisible()
  await page.getByRole('textbox', { name: '搜索名称或请求路径' }).fill('')
  await first.click()
  await expect(page.getByRole('heading', { name: api.caseName, exact: true })).toBeVisible()
  await page.setViewportSize({ width: 1200, height: 850 })
  await expect
    .poll(async () => {
      const row = await first.boundingBox()
      const badge = await first.locator('[data-run-status]').boundingBox()
      return badge!.x + badge!.width <= row!.x + row!.width + 1
    })
    .toBe(true)
  await expect(first.locator('.revision-draft')).toBeVisible()
  await first.locator('.backend-library-name').hover()
  await expect(first.locator('.backend-library-name')).toHaveAttribute('data-overflow', 'true')
  await page.screenshot({
    path: testInfo.outputPath('library-columns-detail.png'),
    animations: 'disabled',
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
    .toBe(true)
  await expect(first.locator('[data-run-status="passed"]')).toBeVisible()
  await page.screenshot({
    path: testInfo.outputPath('library-columns-mobile.png'),
    animations: 'disabled',
  })
})

test('右键操作按需展开详情、详情加入任务、复制高亮代码及登录操作者', async ({ page }, testInfo) => {
  const api = await mockLibrary(page, false, { implementation: true, loggedIn: true })
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', {
      value: {
        writeText: async (text: string) => {
          ;(window as unknown as { copiedCode: string }).copiedCode = text
        },
      },
    })
  })
  await page.goto('/#library')
  const first = page.locator('[data-node-id="point-1"]')
  const details = page.getByRole('region', { name: '用例详情', exact: true })
  await first.click({ button: 'right' })
  await page.getByRole('menuitem', { name: '加入任务', exact: true }).click()
  await expect(page.getByRole('combobox', { name: '选择已有任务' })).toBeVisible()
  await expect(details).not.toBeVisible()
  await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).last().click()
  await first.click({ button: 'right' })
  await page.getByRole('menuitem', { name: '试跑', exact: true }).click()
  await expect(details).toBeVisible()
  await expect(page.getByRole('region', { name: '真实试跑结果' })).toContainText('断言失败')
  await expect(page.getByRole('region', { name: '真实试跑结果' })).toBeInViewport()
  await expect(first.locator('[data-run-status="failed"]')).toBeVisible()
  expect(api.trialCount()).toBe(1)
  await details.getByRole('button', { name: '复制代码' }).click()
  expect(
    await page.evaluate(() => (window as unknown as { copiedCode: string }).copiedCode),
  ).toContain('/api/health')
  await expect(page.locator('.backend-implementation-editor .cm-content span')).not.toHaveCount(0)
  await details.getByRole('button', { name: '修订信息', exact: true }).click()
  await expect(page.locator('.ant-popover')).toContainText('创建者标识')
  await expect(page.locator('.ant-popover')).toContainText('test')
  await details.getByRole('heading', { name: '查询用户', exact: true }).click()
  await page.screenshot({ path: testInfo.outputPath('library-editor.png'), animations: 'disabled' })
  await details.getByRole('button', { name: '加入任务', exact: true }).click()
  await expect(page.getByRole('combobox', { name: '选择已有任务' })).toBeVisible()
  await page.getByRole('dialog').getByRole('button', { name: '确认加入任务' }).click()
  await expect(page.getByRole('region', { name: '加入任务回执' })).toContainText('成功 1 项')
  await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).last().click()
  await details.getByRole('button', { name: '收起用例详情' }).click()
  await first.click({ button: 'right' })
  await page.getByRole('menuitem', { name: '新建修订', exact: true }).click()
  await expect(page.getByRole('textbox', { name: '修订名称' })).toHaveValue('查询用户')
  await expect(details).not.toBeVisible()
  await page.getByRole('textbox', { name: '修订名称' }).fill('查询用户修订')
  await page.getByRole('button', { name: '创建修订', exact: true }).click()
  await expect(first).toContainText('查询用户修订')
  await expect(details).not.toBeVisible()
  expect(api.actors.length).toBeGreaterThanOrEqual(3)
  expect(api.actors.every((actor) => actor === 'user-current')).toBe(true)
  await first.click()
  await details.getByRole('button', { name: '修订信息', exact: true }).click()
  await expect(page.locator('.ant-popover')).toContainText('user-current')
  await page.reload()
  await expect(first.locator('[data-run-status="failed"]')).toBeVisible()
})

test('结果查询失败时显示未知，不冒充未运行或通过', async ({ page }) => {
  await mockLibrary(page, false, { failRuns: true })
  await page.goto('/#library')
  await expect(page.locator('[data-node-id="point-1"] [data-run-status="unknown"]')).toBeVisible()
  await expect(page.getByRole('status')).toContainText('部分运行结果读取失败')
})

test('全局添加恢复、移除数据来源提示，真实项目创建用例记录当前账号', async ({ page }) => {
  const api = await mockLibrary(page, false, { loggedIn: true })
  await page.goto('/#library')
  const add = page.getByRole('button', { name: '添加', exact: true })
  await expect(add).toBeVisible()
  await expect(page.getByRole('banner')).not.toContainText('本机后端')
  await expect(page.getByRole('banner')).not.toContainText('本地演示')
  await add.click()
  await page.getByRole('menuitem', { name: '用例', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '新建用例', exact: true })
  await expect(dialog).toBeVisible()
  await dialog.getByRole('textbox', { name: '用例名称' }).fill('全局入口后端用例')
  await dialog.getByRole('combobox', { name: '所属目录' }).click()
  await page.locator('.ant-select-dropdown:visible').getByText('联调目录', { exact: true }).click()
  await dialog.getByRole('button', { name: '创建', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  const created = page.locator('[data-node-id="point-created-1"]')
  await expect(created).toContainText('全局入口后端用例')
  await expect(page.getByRole('heading', { name: '全局入口后端用例', exact: true })).toBeVisible()
  expect(api.createdInput()).toEqual({
    section_id: 'section-1',
    name: '全局入口后端用例',
    description: '',
    proj_ver: 'v0.1',
  })
  await page.getByRole('button', { name: '修订信息', exact: true }).click()
  await expect(page.locator('.ant-popover:visible')).toContainText('user-current')
  await expect(page.locator('.ant-popover:visible')).toContainText('创建者用户名')
  await expect(page.locator('.ant-popover:visible')).toContainText('当前用户')
  await page.getByRole('heading', { name: '全局入口后端用例', exact: true }).click()
  await page.getByRole('button', { name: '项目管理', exact: true }).click()
  await add.click()
  await page.getByRole('menuitem', { name: '用例', exact: true }).click()
  await expect(page).toHaveURL(/#library$/)
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('textbox', { name: '用例名称' })).toHaveValue('')
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  expect(
    await page.evaluate(() =>
      Object.keys(
        JSON.parse(localStorage.getItem('stsd.platform.v1')!).projects[0].library.testPoints,
      ),
    ),
  ).toEqual([])
})

test('全局添加后端创建失败时保留表单，不创建本地替代条目', async ({ page }) => {
  const api = await mockLibrary(page, false, { loggedIn: true, failCreate: true })
  await page.goto('/#library')
  await page.getByRole('button', { name: '添加', exact: true }).click()
  await page.getByRole('menuitem', { name: '用例', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '新建用例', exact: true })
  await dialog.getByRole('textbox', { name: '用例名称' }).fill('创建失败保留内容')
  await dialog.getByRole('combobox', { name: '所属目录' }).click()
  await page.locator('.ant-select-dropdown:visible').getByText('联调目录', { exact: true }).click()
  await dialog.getByRole('button', { name: '创建', exact: true }).click()
  await expect(dialog).toContainText('模拟后端拒绝创建用例')
  await expect(dialog.getByRole('textbox', { name: '用例名称' })).toHaveValue('创建失败保留内容')
  expect(api.createdInput()).toBeUndefined()
  await expect(page.locator('[data-node-id="point-created-1"]')).toHaveCount(0)
})

test('修订信息按实际创建者读取用户名，保留用户ID，不套用当前账号', async ({ page }) => {
  await mockLibrary(page, false, { loggedIn: true })
  await openCase(page)
  await page.getByRole('button', { name: '修订信息', exact: true }).click()
  const info = page.locator('.ant-popover:visible')
  await expect(info).toContainText('创建者用户名')
  await expect(info).toContainText('原创建者')
  await expect(info).toContainText('创建者标识')
  await expect(info).toContainText('test')
  await expect(info).not.toContainText('当前用户')
})

test('用户名读取失败可以重试，不影响修订详情', async ({ page }) => {
  await mockLibrary(page, false, { loggedIn: true, failFirstMemberRead: true })
  await openCase(page)
  await page.getByRole('button', { name: '修订信息', exact: true }).click()
  const info = page.locator('.ant-popover:visible')
  await expect(info).toContainText('用户名读取失败')
  await info.getByRole('button', { name: '重试', exact: true }).click()
  await expect(info).toContainText('原创建者')
  await expect(page.getByRole('heading', { name: '查询用户', exact: true })).toBeVisible()
})

test('历史联调标识没有对应用户名时不显示为当前用户', async ({ page }) => {
  await mockLibrary(page, false, { loggedIn: true, creatorId: 'local-library-debug' })
  await openCase(page)
  await page.getByRole('button', { name: '修订信息', exact: true }).click()
  const info = page.locator('.ant-popover:visible')
  await expect(info).toContainText('历史联调标识（无对应用户）')
  await expect(info).toContainText('local-library-debug')
  await expect(info).not.toContainText('当前用户')
})

test('项目测试点统计读取后端用例，创建后返回概览更新数量', async ({ page }) => {
  await mockLibrary(page, false, { loggedIn: true })
  await page.goto('/#project')
  const count = page.locator('.project-testpoint-stat strong')
  await expect(count).toHaveText(/2\s*个/)
  expect(
    await page.evaluate(() =>
      Object.keys(
        JSON.parse(localStorage.getItem('stsd.platform.v1')!).projects[0].library.testPoints,
      ),
    ),
  ).toEqual([])
  await page.getByRole('button', { name: '用例库', exact: true }).click()
  await page.getByRole('button', { name: '添加', exact: true }).click()
  await page.getByRole('menuitem', { name: '用例', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '新建用例', exact: true })
  await dialog.getByRole('textbox', { name: '用例名称' }).fill('统计新增用例')
  await dialog.getByRole('combobox', { name: '所属目录' }).click()
  await page.locator('.ant-select-dropdown:visible').getByText('联调目录', { exact: true }).click()
  await dialog.getByRole('button', { name: '创建', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await page.getByRole('button', { name: '项目管理', exact: true }).click()
  await expect(count).toHaveText(/3\s*个/)
})

test('子目录读取失败不显示假零，重试成功后显示完整用例数量', async ({ page }) => {
  await mockLibrary(page, false, { loggedIn: true })
  let fail = true
  await page.route('**/library/tree?section_id=section-1', (route) =>
    fail
      ? route.fulfill({ status: 500, json: { error: { message: '模拟子目录读取失败' } } })
      : route.fallback(),
  )
  await page.goto('/#project')
  const stat = page.locator('.project-testpoint-stat')
  await expect(stat.locator('strong')).toHaveText(/—\s*个/)
  await expect(stat.getByRole('button', { name: '读取失败，重试' })).toHaveAttribute(
    'title',
    '模拟子目录读取失败',
  )
  fail = false
  await stat.getByRole('button', { name: '读取失败，重试' }).click()
  await expect(stat.locator('strong')).toHaveText(/2\s*个/)
})

test('小猫在所有页面显示，AI 页面与浮窗共用会话且刷新保留', async ({ page, browser }) => {
  await mockLibrary(page, false, { loggedIn: true })
  await page.goto('/#library')
  for (const route of [
    'library',
    'project',
    'tasks',
    'ai',
    'settings',
    'help',
    'welcome',
    'start',
    'auth',
  ]) {
    await page.evaluate((route) => {
      location.hash = route
    }, route)
    await expect(page.locator(`.platform.page-${route}`)).toBeVisible()
    await expect(page.locator('.cat-launcher')).toBeVisible()
  }
  await page.evaluate(() => {
    location.hash = 'ai'
  })
  const history = page.locator('.history-entries .history-group > button')
  const savedCount = () =>
    page.evaluate(
      () =>
        JSON.parse(localStorage.getItem('stsd.assistant.v1.library-api-check')!).conversations
          .length,
    )
  const initial = await savedCount()
  await page.locator('.ai-history').getByRole('button', { name: '新建对话', exact: true }).click()
  await expect.poll(savedCount).toBe(initial + 1)
  await page.getByRole('button', { name: '小猫新建对话', exact: true }).click()
  await expect.poll(savedCount).toBe(initial + 2)
  await expect(history).toHaveCount(initial + 2)
  await page
    .getByRole('region', { name: '用例助手', exact: true })
    .getByRole('button', { name: '新建对话', exact: true })
    .click()
  await expect.poll(savedCount).toBe(initial + 3)
  await expect(history).toHaveCount(initial + 3)
  await page.reload()
  await expect(history).toHaveCount(initial + 3)
  const guest = await browser.newPage()
  try {
    await guest.route(
      (url) => url.pathname.startsWith('/api/'),
      (route) => route.abort(),
    )
    await guest.goto(new URL('/#welcome', page.url()).href)
    for (const route of ['welcome', 'start', 'auth', 'help']) {
      await guest.evaluate((route) => {
        location.hash = route
      }, route)
      await expect(guest.locator(`.platform.page-${route}`)).toBeVisible()
      await expect(guest.locator('.cat-launcher')).toBeVisible()
    }
  } finally {
    await guest.close()
  }
})
