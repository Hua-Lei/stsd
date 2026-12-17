import { test, expect, type Page } from '@playwright/test'
import { sendMessage } from '../src/features/agent/api'
import type { SessionView } from '../src/features/agent/types'

test.setTimeout(60_000)
const projectId = 'agent-project-a', otherProjectId = 'agent-project-b'
const frame = (event: string, data: unknown) => `event: ${event}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`
function session(id: string, title = '后端历史会话', actorId = 'actor-a'): SessionView {
  return { session_id: id, project_id: projectId, actor_id: actorId, title, status: 'idle',
    created_at: new Date().toISOString(), updated_at: new Date().toISOString(), operations: [],
    messages: [{ message_id: `${id}-user`, role: 'user', content: '后端历史问题', created_at: null, references: [], tool_calls: [] },
      { message_id: `${id}-answer`, role: 'assistant', content: '后端保存的回答', created_at: null, references: [], tool_calls: [] }] }
}
async function mockAgent(page: Page) {
  const api = { sessions: [session('ses_old')], failList: false, failDetail: false,
    mode: 'normal' as 'normal' | 'http' | 'model' | 'interrupted' | 'operation',
    calls: [] as { path: string; method: string; actor: string; body?: { prompt: string; references: unknown[] } }[],
    hold: undefined as Promise<void> | undefined,
    holdDecision: undefined as Promise<void> | undefined,
    decisionMode: 'normal' as 'normal' | 'http' | 'model' | 'interrupted' | 'failed' | 'conflict' | 'unconfirmed',
    operationCount: 1, writes: 0 }
  await page.addInitScript(() => {
    if (!localStorage.getItem('stsd.platform.v1')) localStorage.setItem('stsd.platform.v1', JSON.stringify({
      schemaVersion: 2, projects: [], activeProjectId: '', notifications: [],
      account: { id: 'actor-a', name: '接口用户', email: 'actor@example.test' },
      preferences: { navWidth: 184, notifyAI: true, notifyTasks: true, notifyUpdates: true, promptTemplates: [{ id: 'prompt-1', name: '我的提示词', text: '请说明{name}的测试范围。' }] },
    }))
    localStorage.setItem('stsd.assistant.v1.agent-project-a', JSON.stringify({ schemaVersion: 1, activeId: 'local-fake', conversations: [{ id: 'local-fake', title: '不应读取的本地会话', messages: [{ role: 'assistant', text: '不应读取的假回答' }] }] }))
  })
  await page.route((url) => url.pathname.startsWith('/api/'), async (route) => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname
    const actor = req.headers()['x-actor-id'] ?? ''
    api.calls.push({ path, method: req.method(), actor, body: req.postData() ? req.postDataJSON() : undefined })
    const json = (data: unknown, status = 200) => route.fulfill({ status, json: data })
    if (path === '/api/llm/config' && req.method() === 'GET') return json({ protocol: 'openai', model: 'shared-model', base_url: 'https://model.example.test/v1', api_key_set: true, api_key_hint: '1234', max_tokens: 4096, timeout: 30 })
    const project = (id: string) => ({ project_id: id, name: id === projectId ? 'Agent 项目 A' : 'Agent 项目 B', web_config: {}, created_at: '2026-12-08T00:00:00Z' })
    if (/\/users\/[^/]+\/projects$/.test(path)) return json([project(projectId), project(otherProjectId)])
    if (/\/projects\/[^/]+$/.test(path)) return json(project(path.split('/')[3]))
    if (path.endsWith('/versions')) return json(['v0.1'])
    if (path.endsWith('/versions/v0.1')) return json({ project_id: path.split('/')[3], proj_ver: 'v0.1', docs: [], created_at: '2026-12-08T00:00:00Z' })
    if (path.endsWith('/members')) return json([{ project_id: path.split('/')[3], user_id: 'actor-a', name: '接口用户', email: null }])
    if (path.endsWith('/library/tree') || path.endsWith('/tasks')) return json([])
    if (/\/agent\/operations\/[^/]+\/(approve|discard)$/.test(path)) {
      expect(actor).toBe('actor-a')
      expect(req.postData()).toBeNull()
      const id = path.split('/').at(-2), decision = path.split('/').at(-1)
      const chat = api.sessions.find((s) => s.actor_id === actor && s.operations.some((o) => o.operation_id === id))
      const operation = chat?.operations.find((o) => o.operation_id === id)
      if (!chat || !operation) return json({ error: { code: 'OPERATION_NOT_FOUND', message: '操作不存在' } }, 404)
      if (operation.status !== 'pending') return json({ error: { code: 'OPERATION_NOT_PENDING', message: '操作已被处理' } }, 409)
      if (api.decisionMode === 'http') return json({ error: { code: 'SESSION_BUSY', message: '会话正在处理，请稍后重试' } }, 409)
      operation.status = decision === 'approve' ? 'approved' : 'discarded'
      if (decision === 'approve' && api.decisionMode === 'failed') {
        operation.status = 'discarded'; operation.error_code = 'REVISION_FROZEN'; operation.error_message = '修订已冻结，不能修改'
      } else if (decision === 'approve') { operation.result = { testpoint_id: 'point-real', revision_ver: 1 }; api.writes++ }
      chat.status = chat.operations.some((o) => o.status === 'pending') ? 'awaiting_op' : 'idle'
      if (api.decisionMode === 'conflict') return json({ error: { code: 'OPERATION_NOT_PENDING', message: '操作已被另一入口处理' } }, 409)
      let stream = frame('session_started', { session_id: chat.session_id, project_id: chat.project_id, status: chat.status })
      if (api.decisionMode === 'model') stream += frame('error', { error: { code: 'LLM_PROVIDER_ERROR', message: '后续模型回复失败' } })
      else {
        if (chat.status === 'idle') {
          const answer = operation.error_code ? '写入未成功，请检查修订状态。' : decision === 'approve' ? '操作已写入，继续处理完成。' : '已拒绝该操作，继续处理完成。'
          chat.messages.push({ message_id: `decision-${chat.messages.length}`, role: 'assistant', content: answer, created_at: null, references: [], tool_calls: [] })
          stream += frame('message_delta', { delta: answer })
        }
        if (api.decisionMode !== 'interrupted') stream += frame('done', { session_id: chat.session_id, status: chat.status, pending_operation_ids: chat.operations.filter((o) => o.status === 'pending').map((o) => o.operation_id) })
      }
      if (api.decisionMode === 'unconfirmed') api.failDetail = true
      await api.holdDecision
      return route.fulfill({ contentType: 'text/event-stream; charset=utf-8', body: stream })
    }
    if (path.endsWith('/agent/sessions') && req.method() === 'GET') {
      expect(actor).not.toBe('web-console')
      if (api.failList) return json({ error: { code: 'LIST_FAILED', message: '历史列表读取失败' } }, 500)
      return json(api.sessions.filter((s) => s.actor_id === actor && s.project_id === path.split('/')[3]).map(({ messages: _messages, operations: _ops, actor_id: _actor, ...summary }) => summary))
    }
    if (/\/agent\/sessions\/[^/]+$/.test(path)) {
      if (api.failDetail) return json({ error: { code: 'DETAIL_FAILED', message: '会话详情读取失败' } }, 500)
      const found = api.sessions.find((s) => s.session_id === path.split('/').at(-1) && s.actor_id === actor)
      return found ? json(found) : json({ error: { code: 'SESSION_NOT_FOUND', message: '会话不存在' } }, 404)
    }
    if (req.method() === 'POST' && (path.endsWith('/agent/sessions') || path.endsWith('/chat'))) {
      expect(actor).toBe('actor-a')
      if (api.mode === 'http') return json({ error: { code: 'INVALID_ARGUMENT', message: '后端拒绝了本次提问' } }, 422)
      const body = req.postDataJSON()
      expect(body.references).toEqual([])
      let chat = path.endsWith('/chat') ? api.sessions.find((s) => s.session_id === path.split('/').at(-2)) : undefined
      if (!chat) { chat = { ...session(`ses_created_${api.sessions.length}`, body.prompt), messages: [] }; api.sessions.unshift(chat) }
      chat.messages.push({ message_id: `msg-${chat.messages.length}`, role: 'user', content: body.prompt, created_at: null, references: [], tool_calls: [] })
      let stream = frame('session_started', { session_id: chat.session_id, project_id: projectId, status: 'running' })
      if (api.mode === 'model') stream += frame('error', { error: { code: 'LLM_PROVIDER_ERROR', message: '模型尚未配置' } })
      else {
        const answer = api.mode === 'interrupted' ? '部分回复' : `真实接口回执：${body.prompt}`
        stream += frame('message_delta', { delta: answer })
        chat.messages.push({ message_id: `msg-${chat.messages.length}`, role: 'assistant', content: answer, created_at: null, references: [], tool_calls: [] })
        if (api.mode === 'operation') {
          chat.status = 'awaiting_op'
          for (let i = 0; i < api.operationCount; i++) {
            const operation = { operation_id: `op-real-${api.sessions.length}-${chat.operations.length}`, session_id: chat.session_id, kind: 'set_implementation', status: 'pending' as const, created_at: null, payload: { files: { 'test_api.py': 'def test_real():\n    assert True' } } }
            chat.operations.push(operation); stream += frame('operation_created', operation)
          }
        }
        if (api.mode !== 'interrupted') stream += frame('done', { session_id: chat.session_id, status: chat.status, pending_operation_ids: chat.operations.map((o) => o.operation_id) })
      }
      await api.hold
      return route.fulfill({ contentType: 'text/event-stream; charset=utf-8', body: stream })
    }
    return json({ error: { message: `未模拟的请求 ${path}` } }, 500)
  })
  return api
}

test('真实会话：按操作者查询列表详情，过滤并刷新，忽略本地预置记录', async ({ page }) => {
  const api = await mockAgent(page)
  await page.goto('/#ai')
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('后端历史会话')
  await expect(page.locator('.ai-message-list')).toContainText('后端保存的回答')
  await expect(page.getByText('不应读取的本地会话', { exact: true })).toHaveCount(0)
  expect(api.calls.filter((c) => c.path.includes('/agent/')).every((c) => c.actor === 'actor-a')).toBe(true)
  await page.getByRole('textbox', { name: '搜索会话', exact: true }).fill('不存在')
  await expect(page.getByText('没有匹配的会话', { exact: true })).toBeVisible()
  await page.reload()
  await expect(page.locator('.ai-message-list')).toContainText('后端保存的回答')
  await page.getByRole('combobox', { name: '选择项目', exact: true }).click()
  await page.locator('.ant-select-dropdown:visible').getByText('Agent 项目 B', { exact: true }).click()
  await expect(page.getByText('当前项目暂无会话', { exact: true })).toBeVisible()
  await expect(page.getByText('后端保存的回答', { exact: true })).toHaveCount(0)
})

test('真实会话：首次发送创建、续聊使用原ID，重复点击不重复提交，刷新回读', async ({ page }) => {
  const api = await mockAgent(page)
  await page.goto('/#ai')
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('后端历史会话')
  await page.getByRole('button', { name: '新建对话', exact: true }).click()
  expect(api.calls.filter((c) => c.method === 'POST')).toHaveLength(0)
  let release!: () => void
  api.hold = new Promise<void>((resolve) => { release = resolve })
  await page.getByRole('textbox', { name: 'AI 会话输入', exact: true }).fill('创建真实会话')
  await page.getByRole('button', { name: '发送 AI 消息', exact: true }).click()
  await expect(page.getByRole('textbox', { name: 'AI 会话输入', exact: true })).toBeDisabled()
  await expect.poll(() => api.calls.filter((c) => c.method === 'POST').length).toBe(1)
  release(); api.hold = undefined
  await expect(page.locator('.ai-message-list')).toContainText('真实接口回执：创建真实会话')
  const first = api.calls.find((c) => c.method === 'POST')!
  expect(first.path).toBe(`/api/projects/${projectId}/agent/sessions`)
  const id = api.sessions[0].session_id
  await page.getByRole('textbox', { name: 'AI 会话输入', exact: true }).fill('继续真实提问')
  await page.getByRole('button', { name: '发送 AI 消息', exact: true }).click()
  await expect(page.locator('.ai-message-list')).toContainText('真实接口回执：继续真实提问')
  expect(api.calls.filter((c) => c.method === 'POST').at(-1)!.path).toBe(`/api/agent/sessions/${id}/chat`)
  await page.reload()
  await expect(page.locator('.ai-message-list')).toContainText('真实接口回执：继续真实提问')
  await expect(page.locator('.ai-message-assistant')).toHaveCount(2)
})

test('真实会话：列表和详情失败可重试，不回退本地数据', async ({ page }) => {
  const api = await mockAgent(page); api.failList = true
  await page.goto('/#ai')
  await expect(page.getByText('读取会话列表失败', { exact: true })).toBeVisible()
  await expect(page.getByText('不应读取的本地会话', { exact: true })).toHaveCount(0)
  api.failList = false; api.failDetail = true
  await page.getByRole('button', { name: '刷新会话列表', exact: true }).click()
  await expect(page.getByText('读取会话详情失败', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '发送 AI 消息', exact: true })).toBeDisabled()
  api.failDetail = false
  await page.getByRole('button', { name: '刷新当前会话', exact: true }).click()
  await expect(page.locator('.ai-message-list')).toContainText('后端保存的回答')
})

test('真实会话：HTTP失败保留输入，模型未配置和断流如实报错', async ({ page }) => {
  const api = await mockAgent(page)
  await page.goto('/#ai')
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('后端历史会话')
  await page.getByRole('button', { name: '新建对话', exact: true }).click()
  api.mode = 'http'
  const input = page.getByRole('textbox', { name: 'AI 会话输入', exact: true })
  await input.fill('不要丢失这条提问')
  await page.getByRole('button', { name: '发送 AI 消息', exact: true }).click()
  await expect(page.getByText(/后端拒绝了本次提问/)).toBeVisible()
  await expect(input).toHaveValue('不要丢失这条提问')
  api.mode = 'model'
  await page.getByRole('button', { name: '发送 AI 消息', exact: true }).click()
  await expect(page.getByText(/模型尚未配置.*LLM_PROVIDER_ERROR/)).toBeVisible()
  await expect(page.locator('.ai-message-assistant')).toHaveCount(0)
  await expect(page.locator('.ai-message-list')).toContainText('不要丢失这条提问')
  api.mode = 'interrupted'
  await input.fill('断流检查')
  await page.getByRole('button', { name: '发送 AI 消息', exact: true }).click()
  await expect(page.getByText(/STREAM_INTERRUPTED/)).toBeVisible()
})

test('真实会话：展示后端操作并批准，回读实际结果及续跑消息', async ({ page }) => {
  const api = await mockAgent(page); api.mode = 'operation'
  await page.goto('/#ai')
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('后端历史会话')
  await page.getByRole('textbox', { name: 'AI 会话输入', exact: true }).fill('生成测试实现')
  await page.getByRole('button', { name: '发送 AI 消息', exact: true }).click()
  await page.getByRole('button', { name: '保存 pytest 实现 · 待审批', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('def test_real')
  await page.getByRole('button', { name: '批准', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('后端已确认操作执行成功')
  await expect(page.getByRole('dialog')).toContainText('point-real')
  await expect(page.getByRole('button', { name: '批准', exact: true })).toBeDisabled()
  await expect(page.getByRole('button', { name: '重命名会话', exact: true })).toBeDisabled()
  expect(api.writes).toBe(1)
  await page.locator('.ant-drawer-close:visible').click()
  await expect(page.locator('.ai-message-list')).toContainText('操作已写入，继续处理完成')
})

test('模型入口：读取平台共用配置，切换项目保留同一表单，未保存的密钥不落浏览器存储', async ({ page }) => {
  const api = await mockAgent(page)
  await page.goto('/#settings')
  await page.getByRole('tab', { name: 'AI 配置', exact: true }).click()
  await expect(page.getByText('所有用户和项目共用此配置', { exact: true })).toBeVisible()
  const name = page.getByRole('textbox', { name: '模型名称', exact: true })
  const key = page.getByRole('textbox', { name: '模型 API 密钥', exact: true })
  await expect(name).toHaveValue('shared-model')
  await expect(key).toHaveValue('')
  await name.fill('shared-model-edited'); await key.fill('test-only-secret')
  await expect(page.getByRole('button', { name: '保存模型配置', exact: true })).toBeEnabled()
  await page.getByRole('combobox', { name: '选择项目', exact: true }).click()
  await page.locator('.ant-select-dropdown:visible').getByText('Agent 项目 B', { exact: true }).click()
  await expect(name).toHaveValue('shared-model-edited'); await expect(key).toHaveValue('test-only-secret')
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain('test-only-secret')
  expect(api.calls.filter((c) => c.method !== 'GET')).toHaveLength(0)
})

test('SSE：跨字节分块与CRLF读取，只有done才能完成，异常HTTP与错误事件抛出', async () => {
  const originalFetch = globalThis.fetch
  const payload = frame('session_started', { session_id: 'ses_unit', project_id: projectId, status: 'running' }) + frame('message_delta', { delta: '中文回复🐈' }) + frame('done', { session_id: 'ses_unit', status: 'idle', pending_operation_ids: [] })
  const bytes = new TextEncoder().encode(payload)
  globalThis.fetch = async () => new Response(new ReadableStream({ start(controller) { for (let i = 0; i < bytes.length; i += 3) controller.enqueue(bytes.slice(i, i + 3)); controller.close() } }), { headers: { 'Content-Type': 'text/event-stream' } })
  const received: string[] = []
  const request = { projectId, actorId: 'actor-a', prompt: 'hello', signal: new AbortController().signal, onEvent: (e: { event: string; data: unknown }) => received.push(JSON.stringify(e)) }
  try {
    await sendMessage(request)
    expect(received.join('')).toContain('中文回复🐈')
    globalThis.fetch = async () => new Response(frame('session_started', { session_id: 'ses_unit', project_id: projectId, status: 'running' }), { headers: { 'Content-Type': 'text/event-stream' } })
    await expect(sendMessage(request)).rejects.toMatchObject({ code: 'STREAM_INTERRUPTED' })
    globalThis.fetch = async () => new Response(frame('error', { error: { code: 'LLM_PROVIDER_ERROR', message: '未配置' } }), { headers: { 'Content-Type': 'text/event-stream' } })
    await expect(sendMessage(request)).rejects.toMatchObject({ code: 'LLM_PROVIDER_ERROR' })
    globalThis.fetch = async () => new Response(JSON.stringify({ error: { code: 'SESSION_BUSY', message: '处理中' } }), { status: 409 })
    await expect(sendMessage(request)).rejects.toMatchObject({ code: 'SESSION_BUSY', status: 409 })
  } finally { globalThis.fetch = originalFetch }
})

test('真实会话：切换操作者后只查询新操作者，错误归属的详情拒绝展示', async ({ page }) => {
  const api = await mockAgent(page)
  api.sessions.push(session('ses_other', '另一操作者的会话', 'actor-b'))
  await page.goto('/#ai')
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('后端历史会话')
  await page.evaluate(() => {
    const state = JSON.parse(localStorage.getItem('stsd.platform.v1')!)
    state.account = { id: 'actor-b', name: '另一用户', email: 'other@example.test' }
    localStorage.setItem('stsd.platform.v1', JSON.stringify(state))
  })
  await page.reload()
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('另一操作者的会话')
  await expect(page.locator('.history-entries')).not.toContainText('后端历史会话')
  expect(api.calls.filter((c) => c.path.endsWith('/agent/sessions')).at(-1)!.actor).toBe('actor-b')
  await page.route('**/api/agent/sessions/ses_other', route => route.fulfill({ json: session('ses_other', '不该展示的错误会话', 'actor-a') }))
  await page.getByRole('button', { name: '刷新当前会话', exact: true }).click()
  await expect(page.getByText(/SESSION_MISMATCH/)).toBeVisible()
  await expect(page.getByRole('button', { name: '发送 AI 消息', exact: true })).toBeDisabled()
  await expect(page.getByText('不该展示的错误会话', { exact: true })).toHaveCount(0)
})

test('真实会话：running状态禁止并发续聊，刷新后读取真实新状态', async ({ page }) => {
  const api = await mockAgent(page)
  api.sessions[0].status = 'running'
  await page.goto('/#ai')
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('后端历史会话')
  await expect(page.locator('.ai-chat-heading')).toContainText('处理中')
  await page.getByRole('textbox', { name: 'AI 会话输入', exact: true }).fill('等待完成再提问')
  await expect(page.getByRole('button', { name: '发送 AI 消息', exact: true })).toBeDisabled()
  api.sessions[0].status = 'idle'
  await page.getByRole('button', { name: '刷新会话列表', exact: true }).click()
  await expect(page.locator('.ai-chat-heading')).toContainText('已就绪')
  await expect(page.getByRole('button', { name: '发送 AI 消息', exact: true })).toBeEnabled()
})

async function openFloat(page: Page) {
  await page.goto('/#project')
  await expect(page.getByRole('heading', { name: 'Agent 项目 A', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  return page.getByRole('region', { name: '用例助手', exact: true })
}
async function pendingInAi(page: Page, api: Awaited<ReturnType<typeof mockAgent>>) {
  api.mode = 'operation'
  await page.goto('/#ai')
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('后端历史会话')
  await page.getByRole('textbox', { name: 'AI 会话输入', exact: true }).fill('请准备待审批实现')
  await page.getByRole('button', { name: '发送 AI 消息', exact: true }).click()
  await page.locator('.ai-message-list').getByRole('button', { name: '保存 pytest 实现 · 待审批', exact: true }).first().click()
  await expect(page.getByRole('button', { name: '批准', exact: true })).toBeEnabled()
}

test('浮窗：不读取历史，真实创建续聊与新建，AI页选择不改变即时对话', async ({ page }) => {
  const api = await mockAgent(page)
  const panel = await openFloat(page)
  await expect(panel.locator('.session-title')).toHaveText('新对话')
  expect(api.calls.filter((c) => c.path.includes('/agent/'))).toHaveLength(0)
  await panel.getByRole('textbox', { name: '输入助手消息', exact: true }).fill('浮窗真实会话')
  await panel.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await expect(panel).toContainText('真实接口回执：浮窗真实会话')
  const id = api.sessions[0].session_id
  expect(api.calls.filter((c) => c.path.endsWith('/agent/sessions') && c.method === 'GET')).toHaveLength(0)
  await panel.getByRole('textbox', { name: '输入助手消息', exact: true }).fill('浮窗继续提问')
  await panel.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await expect(panel).toContainText('真实接口回执：浮窗继续提问')
  expect(api.calls.filter((c) => c.method === 'POST').at(-1)!.path).toBe(`/api/agent/sessions/${id}/chat`)
  await panel.getByRole('button', { name: '最小化助手', exact: true }).click()
  await page.getByRole('button', { name: 'AI工具', exact: true }).click()
  await expect(page.locator('.history-entries')).toContainText('浮窗真实会话')
  await page.locator('.history-entries button').filter({ hasText: '后端历史会话' }).click()
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  await expect(panel.locator('.session-title')).toHaveText('浮窗真实会话')
  await expect(panel).not.toContainText('后端历史问题')
  await panel.getByRole('button', { name: '新建对话', exact: true }).click()
  await expect(panel.locator('.session-title')).toHaveText('新对话')
  await expect(panel.locator('.chat-message')).toHaveCount(0)
  await panel.getByRole('button', { name: '最小化助手', exact: true }).click()
  await page.reload()
  await expect(page.locator('.history-entries')).toContainText('浮窗真实会话')
  const before = api.calls.length
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  await expect(panel.locator('.session-title')).toHaveText('新对话')
  expect(api.calls.slice(before).filter((c) => c.path.includes('/agent/'))).toHaveLength(0)
})

test('浮窗：真实批准后回读写入与续跑结果，最小化和拖动保留', async ({ page }) => {
  const api = await mockAgent(page); api.mode = 'operation'
  const panel = await openFloat(page)
  await panel.getByRole('textbox', { name: '输入助手消息', exact: true }).fill('浮窗生成实现')
  await panel.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await panel.getByRole('button', { name: '保存 pytest 实现 · 待审批', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('def test_real')
  await page.getByRole('button', { name: '批准', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('后端已确认操作执行成功')
  expect(api.writes).toBe(1)
  await expect(page.getByRole('button', { name: '拒绝', exact: true })).toBeDisabled()
  await page.locator('.ant-drawer-close:visible').click()
  await expect(panel).toContainText('操作已写入，继续处理完成')
  await panel.getByRole('button', { name: '最小化助手', exact: true }).click()
  const cat = page.getByRole('button', { name: '打开用例助手', exact: true }), box = (await cat.boundingBox())!
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2); await page.mouse.down()
  await page.mouse.move(box.x - 130, box.y - 100, { steps: 8 }); await page.mouse.up()
  expect((await cat.boundingBox())!.x).toBeLessThan(box.x - 90)
  await expect(panel).toHaveCount(0)
  await page.getByRole('button', { name: 'AI工具', exact: true }).click()
  await expect(page.locator('.ai-message-list')).toContainText('保存 pytest 实现 · 已执行')
})

test('审批：拒绝不写入，继续接收真实回复，不新增用户消息', async ({ page }) => {
  const api = await mockAgent(page)
  await pendingInAi(page, api)
  const count = api.sessions[0].messages.filter((m) => m.role === 'user').length
  await page.getByRole('button', { name: '拒绝', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('后端已确认拒绝此操作')
  expect(api.writes).toBe(0)
  expect(api.sessions[0].messages.filter((m) => m.role === 'user')).toHaveLength(count)
  await expect(page.getByRole('button', { name: '批准', exact: true })).toBeDisabled()
  await page.locator('.ant-drawer-close:visible').click()
  await expect(page.locator('.ai-message-list')).toContainText('已拒绝该操作，继续处理完成')
})

test('审批：同批多个操作逐条决议，尚有pending时保持待审批', async ({ page }) => {
  const api = await mockAgent(page); api.operationCount = 2
  await pendingInAi(page, api)
  await page.getByRole('button', { name: '批准', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('后端已确认操作执行成功')
  await page.locator('.ant-drawer-close:visible').click()
  await expect(page.locator('.ai-chat-heading')).toContainText('待审批')
  await page.locator('.ai-message-list').getByRole('button', { name: '保存 pytest 实现 · 待审批', exact: true }).click()
  await page.getByRole('button', { name: '拒绝', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('后端已确认拒绝此操作')
  await page.locator('.ant-drawer-close:visible').click()
  await expect(page.locator('.ai-chat-heading')).toContainText('已就绪')
  expect(api.writes).toBe(1)
})

test('审批：写入业务失败显示错误回执，不显示成功', async ({ page }) => {
  const api = await mockAgent(page); api.decisionMode = 'failed'
  await pendingInAi(page, api)
  await page.getByRole('button', { name: '批准', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('操作执行失败')
  await expect(page.getByRole('dialog')).toContainText('REVISION_FROZEN')
  await expect(page.getByRole('dialog')).not.toContainText('后端已确认操作执行成功')
  await expect(page.getByRole('button', { name: '批准', exact: true })).toBeDisabled()
  expect(api.writes).toBe(0)
})

for (const mode of ['model', 'interrupted'] as const) {
  test(`审批：写入成功后${mode}异常仍回读已执行，禁止重复执行`, async ({ page }) => {
    const api = await mockAgent(page); api.decisionMode = mode
    await pendingInAi(page, api)
    await page.getByRole('button', { name: '批准', exact: true }).click()
    await expect(page.getByRole('dialog')).toContainText('后端已确认操作执行成功')
    await expect(page.getByRole('dialog')).toContainText(mode === 'model' ? 'LLM_PROVIDER_ERROR' : 'STREAM_INTERRUPTED')
    await expect(page.getByRole('button', { name: '批准', exact: true })).toBeDisabled()
    expect(api.writes).toBe(1)
  })
}

test('审批：HTTP冲突回读真实状态，不将未处理操作改成已执行', async ({ page }) => {
  const api = await mockAgent(page); api.decisionMode = 'http'
  await pendingInAi(page, api)
  await page.getByRole('button', { name: '批准', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('SESSION_BUSY')
  await expect(page.getByRole('button', { name: '批准', exact: true })).toBeEnabled()
  expect(api.writes).toBe(0)
  api.decisionMode = 'conflict'
  await page.getByRole('button', { name: '批准', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('OPERATION_NOT_PENDING')
  await expect(page.getByRole('dialog')).toContainText('后端已确认操作执行成功')
  await expect(page.getByRole('button', { name: '批准', exact: true })).toBeDisabled()
  expect(api.writes).toBe(1)
})

test('审批：回读失败不宣告成功，刷新后显示实际结果', async ({ page }) => {
  const api = await mockAgent(page); api.decisionMode = 'unconfirmed'
  await pendingInAi(page, api)
  await page.getByRole('button', { name: '批准', exact: true }).click()
  await expect(page.getByText(/结果尚未回读确认/)).toBeVisible()
  await expect(page.getByText('后端已确认操作执行成功。', { exact: true })).toHaveCount(0)
  api.failDetail = false
  await page.getByRole('button', { name: '刷新当前会话', exact: true }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(page.getByRole('dialog')).toContainText('后端已确认操作执行成功')
  expect(api.writes).toBe(1)
})

test('审批：重复点击只提交一次，处理中不能重复批准或拒绝', async ({ page }) => {
  const api = await mockAgent(page)
  await pendingInAi(page, api)
  let release!: () => void
  api.holdDecision = new Promise<void>((resolve) => { release = resolve })
  await page.getByRole('button', { name: '批准', exact: true }).evaluate((button) => { (button as HTMLButtonElement).click(); (button as HTMLButtonElement).click() })
  await expect(page.getByRole('button', { name: '批准', exact: true })).toBeDisabled()
  await expect(page.getByRole('button', { name: '拒绝', exact: true })).toBeDisabled()
  await expect.poll(() => api.calls.filter((c) => c.path.includes('/operations/')).length).toBe(1)
  release()
  await expect(page.getByRole('dialog')).toContainText('后端已确认操作执行成功')
  expect(api.writes).toBe(1)
})

test('同步：AI页拒绝后浮窗刷新同一操作，不恢复其它历史对话', async ({ page }) => {
  const api = await mockAgent(page); api.mode = 'operation'
  await page.goto('/#ai')
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('后端历史会话')
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  const panel = page.getByRole('region', { name: '用例助手', exact: true })
  await panel.getByRole('textbox', { name: '输入助手消息', exact: true }).fill('需要同步的浮窗会话')
  await panel.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await panel.getByRole('button', { name: '保存 pytest 实现 · 待审批', exact: true }).waitFor()
  await expect(page.locator('.history-entries')).toContainText('需要同步的浮窗会话')
  await panel.getByRole('button', { name: '最小化助手', exact: true }).click()
  await page.locator('.history-entries button').filter({ hasText: '需要同步的浮窗会话' }).click()
  await page.getByRole('button', { name: '打开用例助手', exact: true }).click()
  await page.locator('.ai-message-list').getByRole('button', { name: '保存 pytest 实现 · 待审批', exact: true }).click()
  await page.getByRole('button', { name: '拒绝', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('后端已确认拒绝此操作')
  await page.locator('.ant-drawer-close:visible').click()
  await expect(panel.getByRole('button', { name: '保存 pytest 实现 · 已拒绝', exact: true })).toBeVisible()
  await expect(panel.locator('.session-title')).toHaveText('需要同步的浮窗会话')
  expect(api.writes).toBe(0)
})

test('浮窗：跨页最小化后继续接收，真实完成通知定位正确会话', async ({ page }) => {
  const api = await mockAgent(page)
  const panel = await openFloat(page)
  let release!: () => void
  api.hold = new Promise<void>((resolve) => { release = resolve })
  await panel.getByRole('textbox', { name: '输入助手消息', exact: true }).fill('后台回复与通知')
  await panel.getByRole('button', { name: '发送助手消息', exact: true }).click()
  await expect(panel.getByRole('textbox', { name: '输入助手消息', exact: true })).toBeDisabled()
  await panel.getByRole('button', { name: '最小化助手', exact: true }).click()
  await page.getByRole('button', { name: '用例库', exact: true }).click()
  await expect(page).toHaveURL(/#library$/)
  release()
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('stsd.platform.v1')!).notifications.length)).toBe(1)
  await expect(page).toHaveURL(/#library$/)
  api.sessions.unshift(session('ses_decoy', '不应该打开的其它会话'))
  await page.getByRole('button', { name: '通知中心', exact: true }).click()
  await page.locator('.notification-list button').filter({ hasText: 'AI 助手有新回复' }).click()
  await expect(page.locator('.ai-chat-heading h2')).toHaveText('后台回复与通知')
  await expect(page.locator('.ai-message-list')).toContainText('真实接口回执：后台回复与通知')
})
