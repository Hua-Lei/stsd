import { test, expect, type Page } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'
async function example(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: '快速开始', exact: true }).click()
  await page.getByRole('button', { name: '使用示例项目', exact: true }).click()
  await expect(page.getByRole('heading', { name: '接口测试示例项目', exact: true })).toBeVisible()
}
async function select(page: Page, label: string, text: string) {
  await page.getByRole('combobox', { name: label, exact: true }).click()
  await page
    .locator('.ant-select-dropdown:visible .ant-select-item-option')
    .filter({ hasText: text })
    .click()
}
async function shot(page: Page, name: string) {
  await mkdir(resolve('../../temp/frontend-glass'), { recursive: true })
  await page.screenshot({
    path: resolve(`../../temp/frontend-glass/${name}.png`),
    animations: 'disabled',
  })
}
async function add(page: Page, label: string) {
  await page.getByRole('button', { name: '添加', exact: true }).click()
  await page.getByRole('menuitem', { name: label, exact: true }).click()
}
async function confirmSuccess(page: Page) {
  await page
    .locator('.ant-modal-confirm')
    .getByRole('button', { name: '确定', exact: true })
    .click()
}
test('欢迎、项目、任务、AI 和帮助可跳转，保留整体布局', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.goto('/')
  await shot(page, 'welcome-page')
  await page.getByRole('button', { name: '快速开始', exact: true }).click()
  await expect(page.getByRole('heading', { name: '当前还没有项目' })).toBeVisible()
  await expect(page.getByRole('button', { name: '添加', exact: true })).toHaveCount(0)
  await shot(page, 'start-page')
  await page.getByRole('button', { name: '使用示例项目', exact: true }).click()
  await expect(page.getByRole('heading', { name: '项目资产统计' })).toBeVisible()
  await shot(page, 'project-page')
  await page.getByText('/api/users', { exact: true }).first().click()
  await expect(page.getByRole('heading', { name: '响应示例', exact: true }).first()).toBeVisible()
  await page.getByRole('button', { name: '收起概览', exact: true }).click()
  await expect(page.getByRole('heading', { name: '项目资产统计' })).not.toBeVisible()
  await select(page, '需求文档版本', 'v1.1')
  await expect(page.locator('.project-assets .document-body').first()).toContainText('每页返回10条')
  await page.getByRole('button', { name: '任务 & 结果', exact: true }).click()
  await page
    .getByRole('row')
    .filter({ hasText: /用户接口.*回归测试/ })
    .click()
  await expect(page.getByRole('region', { name: '任务详细信息' })).toBeVisible()
  await shot(page, 'task-page')
  await page.getByRole('button', { name: '运行', exact: true }).click()
  await expect(page.getByText('模拟执行完成，可查看结果明细')).toBeVisible()
  await expect(page.getByRole('heading', { name: '结果明细' })).toBeVisible()
  await shot(page, 'run-page')
  await page.getByRole('button', { name: 'AI分析', exact: true }).click()
  await expect(page.getByRole('textbox', { name: 'AI 会话输入' })).toHaveValue(/失败原因/)
  await expect(page.getByRole('button', { name: '打开用例助手' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '发送 AI 消息' })).toBeDisabled()
  await shot(page, 'ai-page')
  await page.getByRole('button', { name: '帮助文档', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'TestFlow 使用指南' })).toBeVisible()
  await page.getByRole('button', { name: '到工作区', exact: true }).click()
  await expect(page.getByRole('heading', { name: '接口测试示例项目', exact: true })).toBeVisible()
  expect(errors).toEqual([])
})
test('添加框创建项目、用例和任务，冻结清单后执行，刷新仍保留快照', async ({ page }) => {
  await example(page)
  await add(page, '项目')
  await page.getByLabel('项目名称', { exact: true }).fill('我的验收项目')
  await page.getByLabel('被测服务地址', { exact: true }).fill('https://my-service.example.test')
  await page.getByRole('dialog').getByRole('button', { name: '完成', exact: true }).click()
  await confirmSuccess(page)
  await expect(page.getByRole('heading', { name: '我的验收项目', exact: true })).toBeVisible()
  await add(page, '用例')
  await page.getByLabel('用例名称', { exact: true }).fill('检查健康状态')
  await page.getByRole('dialog').getByRole('button', { name: '完成', exact: true }).click()
  await confirmSuccess(page)
  await expect(page.getByRole('heading', { name: '检查健康状态', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '冻结', exact: true }).click()
  await page.getByRole('button', { name: '确认冻结', exact: true }).click()
  await add(page, '任务')
  await page.getByLabel('任务名称', { exact: true }).fill('服务冒烟检查')
  await page.getByRole('dialog').getByRole('button', { name: '完成', exact: true }).click()
  await confirmSuccess(page)
  await page.getByRole('button', { name: '添加用例', exact: true }).click()
  await select(page, '添加冻结用例', '检查健康状态')
  await page
    .getByRole('dialog')
    .getByText('添加时固定已有的最近冻结修订，后续编辑用例不会改动此引用。')
    .click()
  await page.getByRole('dialog').getByRole('button', { name: '加入任务', exact: true }).click()
  await page.getByRole('button', { name: '锁定', exact: true }).click()
  await page.getByRole('button', { name: '确认锁定', exact: true }).click()
  await expect(page.getByRole('button', { name: '添加用例', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: '运行', exact: true }).click()
  await expect(page.getByRole('heading', { name: '结果明细' })).toBeVisible()
  await expect(page.getByText('模拟执行完成，可查看结果明细')).toBeVisible()
  await page.getByRole('button', { name: '用例库', exact: true }).click()
  await page.getByRole('button', { name: '新建修订', exact: true }).click()
  await page.locator('.cm-content').fill('{"changed":true}')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await page.getByRole('button', { name: '任务 & 结果', exact: true }).click()
  await page.getByRole('row').filter({ hasText: '服务冒烟检查' }).click()
  await expect(page.getByRole('region', { name: '任务详细信息' })).toContainText('r0')
  await page.reload()
  await page.getByRole('row').filter({ hasText: '服务冒烟检查' }).click()
  const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('stsd.platform.v1')!))
  const project = stored.projects.find((p: { name: string }) => p.name === '我的验收项目')
  expect(project.library.tasks[0].snapshots[0].json.changed).toBeUndefined()
  expect(project.runs[0].results[0].request.changed).toBeUndefined()
  expect(project.library.tasks[0].status).toBe('locked')
})
test('文档上传验证、版本独立与项目数据隔离', async ({ page }) => {
  await example(page)
  await add(page, '需求 / 接口文档')
  await page.getByLabel('文档名称', { exact: true }).fill('附加需求')
  await page
    .getByLabel('文档内容', { exact: true })
    .fill('# 附加需求\n\n## 验收\n新增一个可验证的要求。')
  await page.getByRole('dialog').getByRole('button', { name: '完成', exact: true }).click()
  await confirmSuccess(page)
  await select(page, '选择需求文档', '附加需求')
  await expect(page.locator('.project-assets .document-body').first()).toContainText('可验证的要求')
  await page.getByRole('button', { name: '新建版本', exact: true }).click()
  await page.getByLabel('版本名称', { exact: true }).fill('v1.3')
  await page.getByRole('dialog').getByRole('button', { name: '确定', exact: true }).click()
  await expect(
    page.getByRole('combobox', { name: '项目版本', exact: true }).locator('..'),
  ).toBeVisible()
  await add(page, '需求 / 接口文档')
  await page.getByLabel('文档名称', { exact: true }).fill('错误接口')
  await page.getByRole('radio', { name: '接口文档', exact: true }).check()
  await page.getByLabel('文档内容', { exact: true }).fill('{"unexpected":true}')
  await page.getByRole('dialog').getByRole('button', { name: '完成', exact: true }).click()
  await expect(page.getByText('需要包含 paths 对象的 OpenAPI 文档')).toBeVisible()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page
    .getByLabel('文档内容', { exact: true })
    .fill('{"openapi":"3.0.3","paths":{"/health":{"get":{"summary":"健康检查"}}}}')
  await page.getByRole('dialog').getByRole('button', { name: '完成', exact: true }).click()
  await confirmSuccess(page)
  await expect(page.getByText('/health', { exact: true })).toBeVisible()
  await select(page, '接口文档版本', 'v1.2')
  await expect(page.getByText('/api/users', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('/health', { exact: true })).toHaveCount(0)
})
test('会话审批抽屉、提示词、通知与导航收起恢复', async ({ page }) => {
  await example(page)
  await page.getByRole('button', { name: 'AI工具', exact: true }).click()
  await page.getByRole('button', { name: /查看断言改动/ }).click()
  await expect(page.getByRole('dialog', { name: '补充返回结构断言 · 演示审批' })).toBeVisible()
  await page.getByRole('button', { name: '批准', exact: true }).click()
  await expect(page.getByRole('button', { name: /查看断言改动 · 已批准/ })).toBeVisible()
  await page.getByRole('button', { name: '新建对话', exact: true }).click()
  await expect(page.locator('.ai-empty h1')).toBeVisible()
  await select(page, 'AI 提示词配置', '补充')
  await expect(page.getByRole('textbox', { name: 'AI 会话输入' })).not.toBeEmpty()
  await shot(page, 'ai-empty-page')
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await page.getByRole('tab', { name: 'AI 配置', exact: true }).click()
  await page.getByRole('textbox', { name: '提示词内容', exact: true }).fill('')
  await expect(page.getByRole('button', { name: '保存提示词', exact: true })).toBeDisabled()
  await page
    .getByRole('textbox', { name: '提示词内容', exact: true })
    .fill('请说明请求的行为与预期。')
  await page.getByRole('button', { name: '保存提示词', exact: true }).click()
  await page.getByRole('button', { name: '收起导航', exact: true }).click()
  await page.locator('.navigation-reveal').hover()
  await page.getByRole('button', { name: '展开导航', exact: true }).click()
  await expect(page.getByRole('button', { name: '项目管理', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '通知中心', exact: true }).click()
  await page.getByRole('button', { name: '清空未读', exact: true }).click()
  await expect(page.getByText('所有更新都已查看')).toBeVisible()
})
test('本地注册登录迁移游客项目，窄窗口保持可访问', async ({ page }) => {
  await example(page)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await page.getByText('注册新账号', { exact: true }).click()
  await page.getByLabel('用户名', { exact: true }).fill('测试同学')
  await page.getByLabel('邮箱', { exact: true }).fill('test@example.test')
  await page.getByLabel('密码', { exact: true }).fill('local-demo')
  await page.getByLabel('再次输入密码', { exact: true }).fill('local-demo')
  await page.getByRole('button', { name: '完成注册', exact: true }).click()
  await confirmSuccess(page)
  await page.getByLabel('密码', { exact: true }).fill('local-demo')
  await page.getByRole('button', { name: '登录', exact: true }).last().click()
  await confirmSuccess(page)
  await expect(page.getByRole('button', { name: '账户信息', exact: true })).toBeVisible()
  const migrated = await page.evaluate(() => {
    const state = JSON.parse(localStorage.getItem('stsd.platform.v1')!)
    return {
      ownerId: state.projects[0].ownerId,
      accountId: state.account.id,
    }
  })
  expect(migrated.ownerId).toBe(migrated.accountId)
  for (const size of [
    { width: 1280, height: 720 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(size)
    for (const tab of ['项目管理', '用例库', '任务 & 结果', 'AI工具', '设置']) {
      await page.getByRole('button', { name: tab, exact: true }).click()
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
        .toBe(true)
    }
    await shot(page, `workspace-${size.width}`)
  }
})
