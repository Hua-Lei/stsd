import test from 'node:test'
import assert from 'node:assert/strict'
import {
  authDefaultHeader,
  authLoginUrlError,
  authProfilesFormValues,
  authRoleError,
  buildAuthProfiles,
  emptyAuthProfileFormItem,
} from '../src/features/access/authProfiles.ts'

const masked = (hint) => ({ value: null, is_set: true, hint })

function rawEnvironment() {
  return {
    admin: {
      kind: 'bearer',
      header_name: 'Authorization',
      header_prefix: 'Bearer ',
      token: masked('****cret'),
      login_url: '',
      method: 'POST',
      headers: {},
      body: {},
      extract_mode: 'json',
      token_path: '',
      cookie_name: '',
      timeout_seconds: 15,
    },
    readonly: {
      kind: 'api_key',
      header_name: 'X-API-Key',
      header_prefix: '',
      token: masked('****-key'),
      login_url: '',
      method: 'POST',
      headers: {},
      body: {},
      extract_mode: 'json',
      token_path: '',
      cookie_name: '',
      timeout_seconds: 15,
    },
    member: {
      kind: 'http_login',
      header_name: 'Authorization',
      header_prefix: 'Bearer ',
      token: { value: null, is_set: false, hint: '' },
      login_url: '/api/auth/login',
      method: 'POST',
      headers: {
        'X-Client-Secret': masked('****cret'),
        'X-Trace': 'trace-1',
      },
      body: {
        username: 'alice',
        password: masked('****word'),
        count: 3,
        nested: { api_key: masked('****key'), plain: 'keep' },
      },
      extract_mode: 'json',
      token_path: 'data.access_token',
      cookie_name: '',
      timeout_seconds: 15,
    },
    cookie_role: {
      kind: 'http_login',
      header_name: 'Cookie',
      header_prefix: '',
      token: { value: null, is_set: false, hint: '' },
      login_url: 'https://login.example.test/session',
      method: 'PUT',
      headers: {},
      body: { username: 'bob' },
      extract_mode: 'cookie',
      token_path: '',
      cookie_name: 'session',
      timeout_seconds: 30,
    },
  }
}

test('authProfilesFormValues masks token, sensitive headers and body fields', () => {
  const items = authProfilesFormValues(rawEnvironment())
  assert.deepEqual(
    items.map((item) => item.role),
    ['admin', 'readonly', 'member', 'cookie_role'],
  )

  const admin = items[0]
  assert.equal(admin.token, '')
  assert.equal(admin.token_masked, true)
  assert.equal(admin.token_hint, '****cret')

  const member = items[2]
  assert.equal(member.kind, 'http_login')
  assert.equal(member.token_masked, false)
  assert.equal(member.token_hint, '')
  assert.equal(member.login_url, '/api/auth/login')
  assert.deepEqual(member.headers, [
    { key: 'X-Client-Secret', value: '', masked: true, hint: '****cret' },
    { key: 'X-Trace', value: 'trace-1', masked: false, format: 'string' },
  ])
  const body = Object.fromEntries(member.body.map((row) => [row.key, row]))
  assert.equal(body.username.value, 'alice')
  assert.equal(body.username.masked, false)
  assert.equal(body.password.value, '')
  assert.equal(body.password.masked, true)
  assert.equal(body.password.hint, '****word')
  assert.equal(body.count.value, '3')
  assert.equal(body.count.format, 'json')
  assert.equal(body.nested.format, 'json')
  assert.match(body.nested.value, /"\*\*\*\*key"/)

  const cookieRole = items[3]
  assert.equal(cookieRole.extract_mode, 'cookie')
  assert.equal(cookieRole.cookie_name, 'session')
  assert.equal(cookieRole.method, 'PUT')
})

test('round-trip submits null markers for masked secrets', () => {
  const built = buildAuthProfiles(authProfilesFormValues(rawEnvironment()))

  assert.deepEqual(built.admin, {
    kind: 'bearer',
    header_name: 'Authorization',
    header_prefix: 'Bearer ',
    token: null,
  })
  assert.deepEqual(built.readonly, {
    kind: 'api_key',
    header_name: 'X-API-Key',
    header_prefix: '',
    token: null,
  })

  assert.equal(built.member.kind, 'http_login')
  assert.equal(built.member.login_url, '/api/auth/login')
  assert.equal(built.member.token_path, 'data.access_token')
  assert.equal(built.member.token, undefined)
  assert.equal(built.member.cookie_name, undefined)
  assert.deepEqual(built.member.headers, {
    'X-Client-Secret': null,
    'X-Trace': 'trace-1',
  })
  assert.deepEqual(built.member.body, {
    username: 'alice',
    password: null,
    count: 3,
    nested: { api_key: masked('****key'), plain: 'keep' },
  })

  assert.deepEqual(built.cookie_role, {
    kind: 'http_login',
    login_url: 'https://login.example.test/session',
    method: 'PUT',
    extract_mode: 'cookie',
    timeout_seconds: 30,
    headers: {},
    body: { username: 'bob' },
    cookie_name: 'session',
  })
  assert.equal(built.cookie_role.header_name, undefined)
  assert.equal(built.cookie_role.token_path, undefined)
  assert.equal(built.cookie_role.token, undefined)
})

test('editing unrelated environment fields keeps existing secrets', () => {
  const items = authProfilesFormValues(rawEnvironment())
  // 模拟只修改环境 base_url 后直接提交：表单中脱敏字段仍为空，应回传 null 交给后端合并旧值。
  const built = buildAuthProfiles(items)
  assert.equal(built.admin.token, null)
  assert.equal(built.member.body.password, null)
  assert.equal(built.member.headers['X-Client-Secret'], null)
})

test('new input overrides masked values and new roles can be added', () => {
  const items = authProfilesFormValues(rawEnvironment())
  items[0].token = 'new-bearer-token'
  const passwordRow = items[2].body.find((row) => row.key === 'password')
  passwordRow.value = 'new-password'
  const secretHeader = items[2].headers.find((row) => row.key === 'X-Client-Secret')
  secretHeader.value = 'new-client-secret'

  const added = emptyAuthProfileFormItem()
  added.role = 'new_role'
  added.kind = 'api_key'
  added.header_name = ''
  added.header_prefix = ''
  added.token = 'new-api-key'
  items.push(added)

  const built = buildAuthProfiles(items)
  assert.equal(built.admin.token, 'new-bearer-token')
  assert.equal(built.member.body.password, 'new-password')
  assert.equal(built.member.headers['X-Client-Secret'], 'new-client-secret')
  assert.deepEqual(built.new_role, {
    kind: 'api_key',
    header_name: 'X-API-Key',
    header_prefix: '',
    token: 'new-api-key',
  })
})

test('clearing all roles submits an empty object and role validation works', () => {
  assert.deepEqual(buildAuthProfiles([]), {})
  assert.deepEqual(buildAuthProfiles(undefined), {})

  const dupA = { ...emptyAuthProfileFormItem(), role: 'admin', token: 'a' }
  const dupB = { ...emptyAuthProfileFormItem(), role: 'admin', token: 'b' }
  assert.throws(() => buildAuthProfiles([dupA, dupB]), /重复/)

  for (const role of ['', 'Admin', '1admin', 'admin-x', 'a'.repeat(33)]) {
    assert.ok(authRoleError(role))
    assert.throws(
      () => buildAuthProfiles([{ ...emptyAuthProfileFormItem(), role, token: 'x' }]),
      Error,
    )
  }
  assert.equal(authRoleError('a'), null)
  assert.equal(authRoleError('admin_2'), null)
})

test('removing a role or a sensitive field drops it from the payload', () => {
  const items = authProfilesFormValues(rawEnvironment())
  const withoutReadonly = items.filter((item) => item.role !== 'readonly')
  const member = withoutReadonly.find((item) => item.role === 'member')
  member.body = member.body.filter((row) => row.key !== 'password')
  member.headers = member.headers.filter((row) => row.key !== 'X-Client-Secret')

  const built = buildAuthProfiles(withoutReadonly)
  assert.equal(built.readonly, undefined)
  assert.ok(built.admin)
  assert.deepEqual(built.member.body, {
    username: 'alice',
    count: 3,
    nested: { api_key: masked('****key'), plain: 'keep' },
  })
  assert.deepEqual(built.member.headers, { 'X-Trace': 'trace-1' })
})

test('http_login validation helpers cover relative and absolute URLs', () => {
  assert.equal(authLoginUrlError('/api/auth/login'), null)
  assert.equal(authLoginUrlError('https://example.test/login'), null)
  assert.equal(authLoginUrlError('http://example.test/login'), null)
  assert.ok(authLoginUrlError(''))
  assert.ok(authLoginUrlError('login'))
  assert.ok(authLoginUrlError('ftp://example.test/login'))
  assert.ok(authLoginUrlError('/api/auth login'))
})

test('invalid nested body JSON is reported and timeout is clamped', () => {
  const item = emptyAuthProfileFormItem()
  item.role = 'admin'
  item.kind = 'http_login'
  item.login_url = '/login'
  item.token_path = 'data.token'
  item.body = [{ key: 'nested', value: '{broken', masked: false, format: 'json' }]
  assert.throws(() => buildAuthProfiles([item]), /请求体字段 nested 不是合法 JSON/)

  const values = authProfilesFormValues({
    slow: {
      ...rawEnvironment().cookie_role,
      timeout_seconds: 999,
    },
    zero: {
      ...rawEnvironment().cookie_role,
      timeout_seconds: 0,
    },
  })
  assert.equal(values[0].timeout_seconds, 60)
  assert.equal(values[1].timeout_seconds, 15)
})

test('switching http_login to a static kind does not pretend a token is saved', () => {
  const items = authProfilesFormValues(rawEnvironment())
  const member = items.find((item) => item.role === 'member')
  member.kind = 'bearer'
  const built = buildAuthProfiles([member])
  assert.equal(built.member.kind, 'bearer')
  assert.equal(built.member.token, '')
  assert.deepEqual(authDefaultHeader('bearer'), {
    header_name: 'Authorization',
    header_prefix: 'Bearer ',
  })
  assert.deepEqual(authDefaultHeader('api_key'), {
    header_name: 'X-API-Key',
    header_prefix: '',
  })
  assert.deepEqual(authDefaultHeader('http_login', 'cookie'), {
    header_name: 'Cookie',
    header_prefix: '',
  })
})
