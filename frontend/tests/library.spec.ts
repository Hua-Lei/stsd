import { test, expect } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: '快速开始', exact: true }).click()
  await page.getByRole('button', { name: '使用示例项目', exact: true }).click()
  await page.getByRole('button', { name: '用例库', exact: true }).click()
  await page.locator('.cm-editor').waitFor()
})

test('布局、磨砂效果、查看与勾选独立', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await expect(page.getByRole('heading', { name: '查询用户列表', exact: true })).toBeVisible()
  const glass = await page.locator('.tree-panel').evaluate((element) => {
    const style = getComputedStyle(element)
    return {
      blur: style.backdropFilter,
      radius: style.borderRadius,
      width: element.getBoundingClientRect().width,
    }
  })
  expect(glass.blur).toContain('blur(23px)')
  expect(parseFloat(glass.radius)).toBeGreaterThanOrEqual(20)
  expect(glass.width).toBeGreaterThan(390)
  await page
    .locator('.ant-tree-treenode')
    .filter({ has: page.locator('.case-row-name', { hasText: '新增用户' }) })
    .locator('.ant-tree-checkbox')
    .click()
  await expect(page.getByRole('heading', { name: '查询用户列表', exact: true })).toBeVisible()
  await expect(page.getByText('已选 1 项')).toBeVisible()
  await page.locator('.case-row-name').getByText('新增用户', { exact: true }).click()
  await expect(page.locator('.cm-content')).toHaveAttribute('contenteditable', 'false')
  await page.locator('.case-row-name').getByText('查询用户列表', { exact: true }).click()
  await mkdir(resolve('../../temp/frontend-glass'), { recursive: true })
  await page.screenshot({ path: resolve('../../temp/frontend-glass/desktop.png') })
  expect(errors).toEqual([])
})

test('JSON 保存、错误校验、冻结及历史不可变', async ({ page }) => {
  const editor = page.locator('.cm-content')
  await editor.fill('{ invalid json')
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeDisabled()
  const doc = {
    name: '查询用户列表',
    request: { method: 'GET', path: '/api/users' },
    assertions: [{ field: 'status', equals: 201 }],
  }
  await editor.fill(JSON.stringify(doc, null, 2))
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText('JSON 已保存到本机')).toBeVisible()
  await page.reload()
  await page.locator('.cm-editor').waitFor()
  await expect(page.locator('.cm-content')).toContainText('201')
  await page.getByRole('button', { name: '冻结', exact: true }).click()
  await page.getByRole('button', { name: '确认冻结', exact: true }).click()
  await expect(page.locator('.cm-content')).toHaveAttribute('contenteditable', 'false')
  await page.getByRole('button', { name: '新建修订', exact: true }).click()
  await expect(page.locator('.revision-number')).toHaveText('r5')
  await expect(page.locator('.cm-content')).toHaveAttribute('contenteditable', 'true')
  await page.getByRole('button', { name: /修订历史/ }).click()
  await page
    .locator('.history-item')
    .filter({ has: page.getByText('r4', { exact: true }) })
    .click()
  await expect(page.locator('.cm-content')).toHaveAttribute('contenteditable', 'false')
  await expect(page.locator('.cm-content')).toContainText('201')
})

test('右键编辑、新建与批量加入任务', async ({ page }) => {
  await page
    .locator('.case-row-name')
    .getByText('新增用户', { exact: true })
    .click({ button: 'right' })
  await page.getByRole('menuitem', { name: '编辑信息…' }).click()
  await page.getByLabel('名称', { exact: true }).fill('新增用户 · 已调整')
  await page.getByRole('dialog').getByRole('button', { name: '保存', exact: true }).click()
  await expect(
    page.locator('.case-row-name').getByText('新增用户 · 已调整', { exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: '新建', exact: true }).click()
  await page.getByRole('menuitem', { name: '新建用例', exact: true }).click()
  await page.getByLabel('名称', { exact: true }).fill('新增本地用例')
  await page.getByRole('dialog').getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByRole('heading', { name: '新增本地用例', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '冻结', exact: true }).click()
  await page.getByRole('button', { name: '确认冻结', exact: true }).click()
  await page.getByRole('button', { name: '加入任务', exact: true }).click()
  await page.getByRole('combobox', { name: '选择本地任务' }).click()
  await page
    .locator('.ant-select-dropdown:visible .ant-select-item-option')
    .filter({ hasText: '冒烟测试' })
    .click()
  await page.getByRole('dialog').getByRole('button', { name: '加入任务', exact: true }).click()
  await page.getByRole('button', { name: '任务 & 结果', exact: true }).click()
  await page.getByRole('row').filter({ hasText: '冒烟测试' }).click()
  await expect(page.getByRole('button', { name: '新增本地用例', exact: true })).toBeVisible()
})

test('小猫会话、提示词、写入差异与刷新恢复', async ({ page }) => {
  await page.getByRole('button', { name: '小猫新建对话', exact: true }).click()
  await expect(page.getByRole('region', { name: '用例助手', exact: true })).toBeVisible()
  await page.getByRole('button', { name: /补充当前用例的断言/ }).click()
  await page.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await page.getByRole('button', { name: '写入当前用例', exact: true }).click()
  await page.getByRole('button', { name: '查看写入更新', exact: true }).click()
  await expect(page.locator('.diff-after')).toContainText('data.total')
  await page.getByRole('button', { name: '标记为已读', exact: true }).click()
  await page.reload()
  await page.locator('.cm-editor').waitFor()
  await expect(page.locator('.cm-content')).toContainText('data.total')
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  await expect(page.getByRole('button', { name: '查看写入更新', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '停靠右侧栏', exact: true }).click()
  await expect(page.locator('.assistant-docked')).toBeVisible()
  await page.getByRole('button', { name: '恢复浮窗', exact: true }).click()
  const before = await page.locator('.assistant-floating').boundingBox()
  expect(before).not.toBeNull()
  await page.mouse.move(before!.x + before!.width - 3, before!.y + before!.height - 3)
  await page.mouse.down()
  await page.mouse.move(before!.x + before!.width - 60, before!.y + before!.height - 35, {
    steps: 10,
  })
  await page.mouse.up()
  const after = await page.locator('.assistant-floating').boundingBox()
  expect(after!.width).toBeLessThan(before!.width)
  await page.screenshot({ path: resolve('../../temp/frontend-glass/assistant.png') })
})

test('过期助手建议不能覆盖手动修改', async ({ page }) => {
  await page.getByRole('button', { name: '小猫新建对话', exact: true }).click()
  await page.getByRole('textbox', { name: '输入助手消息', exact: true }).fill('补充一个断言')
  await page.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await expect(page.getByRole('button', { name: '写入当前用例', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '最小化助手', exact: true }).click()
  await page.locator('.cm-content').fill('{"manual":true}')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  await page.getByRole('button', { name: '写入当前用例', exact: true }).click()
  await expect(page.getByText('用例已变化，请重新生成建议')).toBeVisible()
  await expect(page.locator('.cm-content')).toContainText('manual')
})

test('常用桌面与窄屏无横向溢出', async ({ page }) => {
  for (const size of [
    { width: 1920, height: 1080 },
    { width: 1280, height: 720 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(size)
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
      .toBe(true)
    await page.screenshot({
      path: resolve('../../temp/frontend-glass/' + size.width + '.png'),
      fullPage: true,
    })
  }
})

test('损坏的本地数据恢复为可用的演示页面', async ({ page }) => {
  await page.evaluate(() => {
    localStorage.setItem('stsd.glass-library.v2', '{broken')
    localStorage.setItem('stsd.assistant.v1.demo-project', 'null')
  })
  await page.reload()
  await expect(page.getByRole('heading', { name: '查询用户列表', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  await expect(
    page.getByText('我先对照接口文档读取当前用例，再检查请求参数和已有断言。'),
  ).toBeVisible()
})

test('搜索、状态筛选与模拟试运行', async ({ page }) => {
  await page.getByRole('textbox', { name: '搜索用例', exact: true }).fill('过期令牌')
  await expect(page.locator('.case-row-name')).toHaveCount(1)
  await page.getByRole('textbox', { name: '搜索用例', exact: true }).fill('')
  await page.getByRole('combobox', { name: '筛选修订状态', exact: true }).click()
  await page
    .locator('.ant-select-dropdown:visible .ant-select-item-option')
    .filter({ hasText: '已冻结' })
    .click()
  await expect(page.locator('.tree-panel .revision-draft')).toHaveCount(0)
  await page.getByRole('combobox', { name: '筛选修订状态', exact: true }).click()
  await page
    .locator('.ant-select-dropdown:visible .ant-select-item-option')
    .filter({ hasText: '所有修订状态' })
    .click()
  await page.locator('.case-row-name').getByText('修改用户资料', { exact: true }).click()
  await page.getByRole('button', { name: '试运行', exact: true }).click()
  await expect(page.getByRole('dialog', { name: '本地模拟试运行', exact: true })).toBeVisible()
  await expect(page.getByText('模拟检查失败', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '完成', exact: true }).click()
})

test('助手为冻结用例新建修订，旧修订保持原样', async ({ page }) => {
  await page.locator('.case-row-name').getByText('新增用户', { exact: true }).click()
  await page.getByRole('button', { name: '小猫新建对话', exact: true }).click()
  await page.getByRole('textbox', { name: '输入助手消息', exact: true }).fill('补充断言')
  await page.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await page.getByRole('button', { name: '新建修订并写入', exact: true }).click()
  await page
    .getByRole('dialog')
    .getByRole('button', { name: '新建修订并写入', exact: true })
    .click()
  await expect(page.locator('.revision-number')).toHaveText('r3')
  await page.getByRole('button', { name: '最小化助手', exact: true }).click()
  await page.getByRole('button', { name: /修订历史/ }).click()
  await page
    .locator('.history-item')
    .filter({ has: page.getByText('r2', { exact: true }) })
    .click()
  await expect(page.locator('.cm-content')).not.toContainText('data.total')
  await expect(page.locator('.cm-content')).toHaveAttribute('contenteditable', 'false')
})

test('会话重命名、切换与删除，浮窗可拖动', async ({ page }) => {
  await page.getByRole('button', { name: '小猫新建对话', exact: true }).click()
  await page.getByRole('button', { name: '会话记录', exact: true }).click()
  await page
    .locator('.conversation-item.active')
    .getByRole('button', { name: '重命名会话 新对话', exact: true })
    .click()
  await page.getByRole('textbox', { name: '会话名称', exact: true }).fill('回归讨论')
  await page.getByRole('dialog').getByRole('button', { name: '确定', exact: true }).click()
  await expect(page.locator('.session-title')).toHaveText('回归讨论')
  await page.locator('.assistant-heading').hover()
  const panel = page.locator('.assistant-floating'),
    before = await panel.boundingBox()
  await page.mouse.move(before!.x + 95, before!.y + 30)
  await page.mouse.down()
  await page.mouse.move(before!.x + 15, before!.y - 15, { steps: 8 })
  await page.mouse.up()
  const after = await panel.boundingBox()
  expect(after!.x).toBeLessThan(before!.x)
  await page.getByRole('button', { name: '新建对话', exact: true }).click()
  await page.getByRole('button', { name: '会话记录', exact: true }).click()
  await page.locator('.conversation-select').filter({ hasText: '回归讨论' }).click()
  await expect(page.locator('.session-title')).toHaveText('回归讨论')
  await page.getByRole('button', { name: '会话记录', exact: true }).click()
  await page.getByRole('button', { name: '删除会话 回归讨论', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确定', exact: true }).click()
  await page.getByRole('button', { name: '会话记录', exact: true }).click()
  await expect(page.locator('.conversation-select').filter({ hasText: '回归讨论' })).toHaveCount(0)
})
