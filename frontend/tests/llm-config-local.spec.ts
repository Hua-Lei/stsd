import { test, expect, type Page } from '@playwright/test'
import type { LLMConfigView, UpdateLLMConfigInput } from '../src/features/platform/llm'

async function mockConfig(page: Page) {
  const api = {
    config: { protocol: 'openai', model: 'shared-model', base_url: 'https://model.example.test/v1', api_key_set: true, api_key_hint: '1234', max_tokens: 8192, timeout: 30 } as LLMConfigView,
    failGet: false, failPut: false, reads: 0,
    writes: [] as UpdateLLMConfigInput[],
    holdGet: undefined as Promise<void> | undefined,
    holdPut: undefined as Promise<void> | undefined,
  }
  await page.addInitScript(() => {
    if (!localStorage.getItem('stsd.platform.v1')) localStorage.setItem('stsd.platform.v1', JSON.stringify({
      schemaVersion: 2, projects: [], activeProjectId: '', notifications: [],
      account: { id: 'actor-a', name: '接口用户', email: 'actor@example.test' },
      preferences: { navWidth: 184, notifyAI: true, notifyTasks: true, notifyUpdates: true, promptTemplates: [{ id: 'p1', name: '我的提示词', text: '测试提示词' }] },
    }))
  })
  await page.route((url) => url.pathname.startsWith('/api/'), async (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    const json = (data: unknown, status = 200) => route.fulfill({ status, json: data })
    if (path === '/api/llm/config') {
      if (req.method() === 'GET') {
        api.reads++
        await api.holdGet
        return api.failGet ? json({ error: { message: '配置暂时不可读取' } }, 503) : json(api.config)
      }
      if (req.method() === 'PUT') {
        const input = req.postDataJSON() as UpdateLLMConfigInput
        api.writes.push(input)
        await api.holdPut
        if (api.failPut) return json({ error: { message: '服务端保存失败' } }, 500)
        const keyState = input.api_key === undefined ? {} : { api_key_set: !!input.api_key, api_key_hint: input.api_key.slice(-4) || null }
        api.config = { ...api.config, protocol: input.protocol, model: input.model, base_url: input.base_url, max_tokens: input.max_tokens ?? api.config.max_tokens, ...keyState }
        return json(api.config)
      }
    }
    const project = { project_id: 'config-project', name: '配置测试项目', web_config: {}, created_at: '2026-12-08T00:00:00Z' }
    if (/\/users\/[^/]+\/projects$/.test(path)) return json([project])
    if (path === '/api/projects/config-project') return json(project)
    if (path.endsWith('/versions')) return json(['v0.1'])
    if (path.endsWith('/versions/v0.1')) return json({ project_id: project.project_id, proj_ver: 'v0.1', docs: [], created_at: project.created_at })
    if (path.endsWith('/members') || path.endsWith('/library/tree') || path.endsWith('/tasks')) return json([])
    return json({ error: { message: `未模拟的请求 ${path}` } }, 500)
  })
  return api
}

async function openConfig(page: Page) {
  await page.goto('/#settings')
  await page.getByRole('tab', { name: 'AI 配置', exact: true }).click()
}
const model = (page: Page) => page.getByRole('textbox', { name: '模型名称', exact: true })
const key = (page: Page) => page.getByRole('textbox', { name: '模型 API 密钥', exact: true })
const save = (page: Page) => page.getByRole('button', { name: '保存模型配置', exact: true })

test('配置读取完成前禁止保存，失败后可重试，提示词设置仍可操作', async ({ page }) => {
  const api = await mockConfig(page)
  let release!: () => void
  api.holdGet = new Promise<void>((resolve) => { release = resolve })
  api.failGet = true
  await openConfig(page)
  await expect(model(page)).toBeDisabled()
  await expect(save(page)).toBeDisabled()
  await expect(page.getByText('当前未配置模型', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('textbox', { name: '提示词名称', exact: true })).toBeEnabled()
  release()
  await expect(page.getByText('模型配置读取失败', { exact: true })).toBeVisible()
  await expect(page.getByText('配置暂时不可读取', { exact: true })).toBeVisible()
  await expect(save(page)).toBeDisabled()
  expect(api.writes).toHaveLength(0)
  api.failGet = false
  await page.getByRole('button', { name: '重试读取', exact: true }).click()
  await expect(model(page)).toHaveValue('shared-model')
  await expect(save(page)).toBeEnabled()
})

test('密钥留空保留，显式清除才传空字符串，OpenAI 不覆盖 Anthropic 参数', async ({ page }) => {
  const api = await mockConfig(page)
  await openConfig(page)
  await expect(model(page)).toHaveValue('shared-model')
  await expect(key(page)).toHaveValue('')
  await expect(key(page)).toHaveAttribute('placeholder', /1234.*留空保持不变/)
  await model(page).fill('  updated-model  ')
  await page.getByRole('textbox', { name: '模型服务地址', exact: true }).fill('  https://new.example.test/v1  ')
  await save(page).click()
  await expect(page.getByText('平台共用模型配置已保存', { exact: true })).toBeVisible()
  expect(api.writes[0]).toEqual({ protocol: 'openai', model: 'updated-model', base_url: 'https://new.example.test/v1' })
  await expect(model(page)).toHaveValue('updated-model')
  expect(api.config.api_key_set).toBe(true)
  expect(api.config.max_tokens).toBe(8192)
  await page.getByRole('checkbox', { name: '清除已保存的密钥', exact: true }).check()
  await expect(key(page)).toBeDisabled()
  await save(page).click()
  await expect.poll(() => api.writes.length).toBe(2)
  await expect(page.getByRole('checkbox', { name: '清除已保存的密钥', exact: true })).not.toBeChecked()
  await expect(page.getByRole('checkbox', { name: '清除已保存的密钥', exact: true })).toBeDisabled()
  expect(api.writes[1].api_key).toBe('')
  expect(api.config.api_key_set).toBe(false)
  await page.reload()
  await page.getByRole('tab', { name: 'AI 配置', exact: true }).click()
  await expect(model(page)).toHaveValue('updated-model')
  await expect(key(page)).toHaveAttribute('placeholder', '未配置')
})

test('Anthropic 保存合法 tokens 和新密钥，重复点击只保存一次，密钥不落浏览器存储', async ({ page }) => {
  const api = await mockConfig(page)
  await openConfig(page)
  await expect(model(page)).toHaveValue('shared-model')
  await page.getByRole('combobox', { name: '接口协议', exact: true }).click()
  await page.locator('.ant-select-dropdown:visible').getByText('Anthropic 兼容（Messages）', { exact: true }).click()
  const tokens = page.getByRole('spinbutton', { name: '最大输出 tokens', exact: true })
  await tokens.fill('')
  await expect(save(page)).toBeDisabled()
  await tokens.fill('2048')
  await model(page).fill('claude-test')
  await key(page).fill('  test-only-secret-5678  ')
  let release!: () => void
  api.holdPut = new Promise<void>((resolve) => { release = resolve })
  await save(page).evaluate((button: HTMLButtonElement) => { button.click(); button.click() })
  await expect.poll(() => api.writes.length).toBe(1)
  await expect(model(page)).toBeDisabled()
  await expect(key(page)).toBeDisabled()
  expect(api.writes[0]).toEqual({ protocol: 'anthropic', model: 'claude-test', base_url: 'https://model.example.test/v1', api_key: 'test-only-secret-5678', max_tokens: 2048 })
  release()
  await expect(key(page)).toHaveValue('')
  await expect(key(page)).toHaveAttribute('placeholder', /5678/)
  await expect(save(page)).toBeEnabled()
  expect(await page.evaluate(() => JSON.stringify({ local: localStorage, session: sessionStorage }))).not.toContain('test-only-secret')
})

test('保存失败保留表单和密钥，可重试；模型名留空表示取消配置', async ({ page }) => {
  const api = await mockConfig(page)
  api.failPut = true
  await openConfig(page)
  await expect(model(page)).toHaveValue('shared-model')
  await model(page).fill('')
  await page.getByRole('textbox', { name: '模型服务地址', exact: true }).fill('')
  await key(page).fill('test-only-secret-fail')
  await save(page).click()
  await expect(page.getByText('模型配置保存失败', { exact: true })).toBeVisible()
  await expect(page.getByText('服务端保存失败', { exact: true })).toBeVisible()
  await expect(model(page)).toHaveValue('')
  await expect(key(page)).toHaveValue('test-only-secret-fail')
  await expect(page.getByText('平台共用模型配置已保存', { exact: true })).toHaveCount(0)
  expect(api.config.model).toBe('shared-model')
  api.failPut = false
  await save(page).click()
  await expect(page.getByText('当前未配置模型', { exact: true })).toBeVisible()
  await expect(page.getByText('模型配置保存失败', { exact: true })).toHaveCount(0)
  await expect(key(page)).toHaveValue('')
  expect(api.writes[1]).toEqual({ protocol: 'openai', model: '', base_url: null, api_key: 'test-only-secret-fail' })
})
