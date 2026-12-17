import { test, expect, type Page } from '@playwright/test'

const key = 'stsd.assistant.v1.demo-project'
async function example(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: '快速开始', exact: true }).click()
  await page.getByRole('button', { name: '使用示例项目', exact: true }).click()
  await expect(page.getByRole('heading', { name: '接口测试示例项目', exact: true })).toBeVisible()
}
async function stored(page: Page) {
  return page.evaluate((key) => JSON.parse(localStorage.getItem(key) ?? 'null'), key)
}
async function seedHistory(page: Page, legacy = false) {
  await page.addInitScript(({ key, legacy }) => {
    const target = legacy ? 'stsd.assistant.v1' : key
    if (localStorage.getItem(target)) return
    localStorage.setItem(target, JSON.stringify({
      schemaVersion: 1, activeId: 'old-chat', conversations: [{
        id: 'old-chat', title: '保留的历史会话', updatedAt: '2026-12-08 10:00:00', status: 'idle',
        messages: [{ id: 'old-message', role: 'user', text: '历史记录正文' }],
      }],
    }))
  }, { key, legacy })
}

test('本机会话：浮窗只显示即时对话，历史与重命名持久保存在 AI 页', async ({ page }) => {
  await seedHistory(page)
  await example(page)
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  const panel = page.getByRole('region', { name: '用例助手', exact: true })
  await expect(panel.locator('.session-title')).toHaveText('新对话')
  await expect(panel.getByText('历史记录正文', { exact: true })).toHaveCount(0)
  await expect(panel.getByRole('button', { name: '会话记录', exact: true })).toHaveCount(0)
  await panel.getByRole('textbox', { name: '输入助手消息', exact: true }).fill('即时问答回归')
  await panel.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await expect(panel.locator('.chat-message')).toHaveCount(2)
  const saved = await stored(page)
  expect(saved.activeId).toBe('old-chat')
  expect(saved.conversations.find((c: { id: string }) => c.id === 'old-chat').messages[0].text).toBe('历史记录正文')
  const fresh = saved.conversations.find((c: { title: string }) => c.title === '即时问答回归')
  expect(fresh.messages).toHaveLength(2)
  await panel.getByRole('button', { name: '最小化助手', exact: true }).click()
  await page.getByRole('button', { name: 'AI工具', exact: true }).click()
  await expect(page.locator('.ai-message-list')).toContainText('历史记录正文')
  await page.locator('.history-entries button').filter({ hasText: '即时问答回归' }).click()
  await expect(page.locator('.ai-message-list')).toContainText('即时问答回归')
  await page.getByRole('button', { name: '重命名会话', exact: true }).click()
  await page.getByRole('textbox', { name: '会话名称', exact: true }).fill('重命名即时会话')
  await page.getByRole('dialog').getByRole('button', { name: '确定', exact: true }).click()
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('重命名即时会话')
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  await panel.getByRole('textbox', { name: '输入助手消息', exact: true }).fill('继续即时问答')
  await panel.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await expect(panel.locator('.chat-message')).toHaveCount(4)
  await panel.getByRole('button', { name: '最小化助手', exact: true }).click()
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('重命名即时会话')
  await page.reload()
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('重命名即时会话')
  await expect(page.locator('.ai-message-list')).toContainText('即时问答回归')
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  await expect(panel.locator('.session-title')).toHaveText('新对话')
  await expect(panel.locator('.chat-message')).toHaveCount(0)
})

test('本机会话：任务分析保持当前页，回复完成后通知并定位对应会话', async ({ page }) => {
  await seedHistory(page)
  await example(page)
  await page.getByRole('button', { name: '任务 & 结果', exact: true }).click()
  await page.getByText('执行记录', { exact: true }).click()
  await page.getByRole('row').filter({ hasText: 'run-105' }).click()
  await page.getByRole('button', { name: 'AI分析', exact: true }).click()
  expect(new URL(page.url()).hash).toBe('#tasks')
  const pending = await stored(page)
  const analysis = pending.conversations.find((c: { title: string }) => c.title === '分析 run-105')
  expect(analysis.messages).toHaveLength(1)
  expect(pending.activeId).toBe('old-chat')
  expect(await page.evaluate((id) => JSON.parse(localStorage.getItem('stsd.platform.v1')!).notifications.filter((n: { targetId?: string }) => n.targetId === id).length, analysis.id)).toBe(0)
  await expect.poll(async () => (await stored(page)).conversations.find((c: { id: string }) => c.id === analysis.id).messages.length).toBe(2)
  expect(new URL(page.url()).hash).toBe('#tasks')
  await page.getByRole('button', { name: '通知中心', exact: true }).click()
  await page.locator('.notification-list button').filter({ hasText: '执行分析示例已完成' }).click()
  await expect(page).toHaveURL(/#ai$/)
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('分析 run-105')
  await expect(page.locator('.ai-message-list')).toContainText('本地分析示例：尚未连接模型服务')
  await expect(page.locator('.ai-message-list')).toContainText('run:run-105')
  await page.reload()
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('分析 run-105')
  await expect(page.locator('.ai-message-assistant')).toHaveCount(1)
})

test('本机会话：旧版缓存合并示例记录，删除会话在刷新后仍生效', async ({ page }) => {
  await seedHistory(page, true)
  await example(page)
  await page.getByRole('button', { name: 'AI工具', exact: true }).click()
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('保留的历史会话')
  expect((await stored(page)).conversations.length).toBeGreaterThan(1)
  await page.getByRole('button', { name: '删除会话', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确定', exact: true }).click()
  await expect(page.locator('.history-entries')).not.toContainText('保留的历史会话')
  await page.reload()
  await expect(page.locator('.history-entries')).not.toContainText('保留的历史会话')
  expect((await stored(page)).conversations.some((c: { id: string }) => c.id === 'old-chat')).toBe(false)
})

test('本机会话：切换 AI 页历史不切换浮窗当前问答，小猫跨页可拖动', async ({ page }) => {
  await seedHistory(page)
  await example(page)
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  const panel = page.getByRole('region', { name: '用例助手', exact: true })
  await panel.getByRole('textbox', { name: '输入助手消息', exact: true }).fill('浮窗独立会话')
  await panel.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await expect(panel.locator('.chat-message')).toHaveCount(2)
  await panel.getByRole('button', { name: '最小化助手', exact: true }).click()
  await page.getByRole('button', { name: 'AI工具', exact: true }).click()
  await page.locator('.history-entries button').filter({ hasText: '保留的历史会话' }).click()
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  await expect(panel.locator('.session-title')).toHaveText('浮窗独立会话')
  await expect(panel.locator('.chat-messages')).not.toContainText('历史记录正文')
  await panel.getByRole('button', { name: '最小化助手', exact: true }).click()
  await page.getByRole('button', { name: '用例库', exact: true }).click()
  const cat = page.getByRole('button', { name: '打开用例助手', exact: true })
  await expect(cat).toBeVisible()
  const before = (await cat.boundingBox())!
  await page.mouse.move(before.x + before.width / 2, before.y + before.height / 2)
  await page.mouse.down()
  await page.mouse.move(before.x - 160, before.y - 160, { steps: 8 })
  await page.mouse.up()
  expect((await cat.boundingBox())!.x).toBeLessThan(before.x - 100)
  await expect(panel).toHaveCount(0)
})
