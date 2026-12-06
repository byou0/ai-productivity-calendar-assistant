import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createAuthController } from '../src/auth/controller.js'
import { readAuthConfig } from '../src/auth/config.js'
import { changeWorkspace, workspaceScope } from '../src/auth/workspace.js'
import { bindChatState, readChatState, writeChatState } from '../src/utils/chat.js'
import { operationStorage } from '../src/utils/calendar.js'
import { createRequest } from '../src/api/transport.js'

const storage = () => { const rows = new Map(); return { getItem: (key) => rows.get(key) || null, setItem: (key, value) => rows.set(key, value), removeItem: (key) => rows.delete(key) } }
const session = (id, token = id, expires = Date.now() / 1000 + 3600) => ({ access_token: token, expires_at: expires, user: { id, email: `${id}@example.invalid` } })
function fakeAuth(initial) {
  let current = initial, callback
  const calls = []
  const auth = {
    onAuthStateChange(fn) { callback = fn; return { data: { subscription: { unsubscribe() { callback = null } } } } },
    async getSession() { return { data: { session: current }, error: null } },
    async refreshSession() { calls.push('refresh'); current = session(current.user.id, 'refreshed'); callback?.('TOKEN_REFRESHED', current); return { data: { session: current } } },
    async signInWithPassword(data) { calls.push(['login', data]); current = session(data.email); callback?.('SIGNED_IN', current); return { data: { session: current } } },
    async signUp(data) { calls.push(['register', data]); return { data: { session: null } } },
    async signOut(options) { calls.push(['logout', options]); current = null; callback?.('SIGNED_OUT', null); return { error: null } },
    emit(next, event = 'SIGNED_IN') { current = next; callback?.(event, next) },
  }
  return { auth, calls }
}

test('configuration keeps SQLite optional and rejects missing or secret frontend keys', () => {
  assert.equal(readAuthConfig({}).mode, 'sqlite')
  assert.ok(readAuthConfig({ VITE_AUTH_MODE: 'supabase' }).error)
  assert.ok(readAuthConfig({ VITE_SUPABASE_URL: 'https://project.supabase.co', VITE_SUPABASE_PUBLISHABLE_KEY: 'sb_secret_never-public' }).error)
  assert.equal(readAuthConfig({ VITE_SUPABASE_URL: 'https://project.supabase.co', VITE_SUPABASE_PUBLISHABLE_KEY: 'sb_publishable_synthetic' }).error, '')
})

test('session restoration and token refresh keep one owner without remounting its workspace', async () => {
  const client = fakeAuth(session('owner-a', 'old', 1)); const owners = []
  const controller = createAuthController(() => client, { storage: storage(), onIdentity: (id) => owners.push(id) })
  await Promise.all([controller.start(), controller.start()])
  assert.equal(controller.getSnapshot().user.id, 'owner-a')
  const tokens = await Promise.all([controller.token(), controller.token()])
  assert.deepEqual(tokens, ['refreshed', 'refreshed'])
  assert.equal(client.calls.filter((call) => call === 'refresh').length, 1)
  assert.deepEqual(owners, ['owner-a'])
  controller.dispose()
})

test('registration awaits email confirmation and password login creates the session', async () => {
  const client = fakeAuth(null); const controller = createAuthController(() => client, { storage: storage() })
  await controller.start()
  assert.equal((await controller.authenticate('register', 'synthetic@example.invalid', 'synthetic-password', 'https://frontend.example')).confirmationRequired, true)
  assert.equal(controller.getSnapshot().status, 'signed_out')
  assert.equal(client.calls[0][1].options.emailRedirectTo, 'https://frontend.example')
  await controller.authenticate('login', 'synthetic@example.invalid', 'synthetic-password')
  assert.equal(controller.getSnapshot().status, 'authenticated')
  controller.dispose()
})

test('logout closes the account immediately and account switching changes identity once', async () => {
  const client = fakeAuth(session('a')); const owners = []
  const controller = createAuthController(() => client, { storage: storage(), onIdentity: (id) => owners.push(id) })
  await controller.start(); const closing = controller.logout()
  assert.equal(controller.getSnapshot().user, null)
  await closing; await controller.authenticate('login', 'b', 'synthetic-password')
  assert.deepEqual(owners, ['a', 'anonymous', 'b'])
  assert.deepEqual(client.calls.find((call) => call[0] === 'logout')[1], { scope: 'local' })
  controller.dispose()
})

test('failed logout remains locally closed after refresh and does not restore the old account', async () => {
  const saved = storage(); const client = fakeAuth(session('a'))
  client.auth.signOut = async () => ({ error: Error('Offline') })
  const first = createAuthController(() => client, { storage: saved }); await first.start(); await first.logout(); first.dispose()
  const restored = createAuthController(() => client, { storage: saved }); await restored.start()
  assert.equal(restored.getSnapshot().status, 'signed_out')
  client.auth.emit(session('a'))
  assert.equal(restored.getSnapshot().status, 'signed_out')
  await restored.authenticate('login', 'b', 'synthetic-password')
  assert.equal(restored.getSnapshot().user.id, 'b'); restored.dispose()
})

test('refresh failure closes the gate without dispatching a workspace request', async () => {
  const client = fakeAuth(session('a', 'old', 1)); client.auth.refreshSession = async () => ({ data: { session: null }, error: Error('Expired') })
  const controller = createAuthController(() => client, { storage: storage() }); await controller.start()
  await assert.rejects(controller.token(), (error) => error.status === 401)
  assert.equal(controller.getSnapshot().user, null); controller.dispose()
})

test('shared request attaches a current bearer once and preserves mutation keys', async () => {
  const original = globalThis.fetch; const calls = []
  globalThis.fetch = async (url, options) => { calls.push({ url, ...options }); return new Response('{"id":1}', { status: 201 }) }
  try {
    const request = createRequest('/api', { token: async () => 'synthetic-access-token' })
    await request('/items', { method: 'POST', body: { title: 'Synthetic' }, headers: { 'Idempotency-Key': 'stable-key' } })
    assert.equal(calls.length, 1); assert.equal(calls[0].headers.Authorization, 'Bearer synthetic-access-token'); assert.equal(calls[0].headers['Idempotency-Key'], 'stable-key')
    const form = new FormData(); form.set('file', 'synthetic')
    await request('/upload', { method: 'POST', body: form })
    assert.equal(calls[1].body, form); assert.equal(calls[1].headers['Content-Type'], undefined)
  } finally { globalThis.fetch = original }
})

test('401 never replays a mutation; Google 401 and 403 do not log out the app', async () => {
  const original = globalThis.fetch; let count = 0, invalid = 0
  const request = createRequest('/api', { token: async () => 'token', unauthorized: () => invalid++ })
  try {
    globalThis.fetch = async () => { count++; return new Response('{"detail":"Invalid token"}', { status: 401 }) }
    await assert.rejects(request('/items', { method: 'POST', body: { title: 'One' } }), (error) => error.status === 401)
    assert.equal(count, 1); assert.equal(invalid, 1)
    globalThis.fetch = async () => new Response('{"detail":{"code":"google_authorization_expired","message":"Reconnect Calendar"}}', { status: 401 })
    await assert.rejects(request('/calendar/status'), /Reconnect Calendar/)
    globalThis.fetch = async () => new Response('{"detail":"Forbidden"}', { status: 403 })
    await assert.rejects(request('/items/foreign'), (error) => error.status === 403)
    assert.equal(invalid, 1)
    globalThis.fetch = async () => new Response('{"detail":{"code":"repository_not_migrated","message":"Unavailable"}}', { status: 503 })
    await assert.rejects(request('/screenshot-import'), (error) => error.code === 'repository_not_migrated' && !error.retryable)
  } finally { globalThis.fetch = original }
})

test('an old response cannot update the new account even when fetch ignores abort', async () => {
  const original = globalThis.fetch; let finish
  try {
    changeWorkspace('old-owner')
    const request = createRequest('/api', { token: async () => 'old-token' })
    globalThis.fetch = () => new Promise((resolve) => { finish = resolve })
    const pending = request('/items')
    await Promise.resolve(); await Promise.resolve()
    changeWorkspace('new-owner')
    finish(new Response('[{"title":"Old private task"}]'))
    await assert.rejects(pending, (error) => error.name === 'AbortError')
  } finally { globalThis.fetch = original; changeWorkspace('sqlite') }
})

test('drafts, outboxes and calendar operations are scoped; stale writers cannot touch the next account', () => {
  const previous = globalThis.localStorage; globalThis.localStorage = storage()
  try {
    changeWorkspace('sqlite'); writeChatState('manual.text', 'Legacy draft')
    changeWorkspace('a'); const old = bindChatState(); old.write('manual.text', 'A private draft'); old.write('outbox.one', { text: 'A pending request' })
    const pendingStore = operationStorage('a', storage())
    const signal = workspaceScope().signal
    changeWorkspace('b'); assert.equal(signal.aborted, true)
    assert.equal(readChatState('manual.text'), null); assert.equal(readChatState('outbox.one'), null)
    writeChatState('manual.text', 'B private draft'); old.write('manual.text', 'Stale A response')
    assert.equal(readChatState('manual.text'), 'B private draft')
    pendingStore.save({ kind: 'create', key: 'old' }); assert.equal(pendingStore.load(), null)
    changeWorkspace('a'); assert.equal(readChatState('manual.text'), 'A private draft')
    changeWorkspace('sqlite'); assert.equal(readChatState('manual.text'), 'Legacy draft')
  } finally { globalThis.localStorage = previous; changeWorkspace('sqlite') }
})

test('a late initial session restore cannot replace a newer signed-in account', async () => {
  const client = fakeAuth(null); let resolveInitial
  client.auth.getSession = () => new Promise((resolve) => { resolveInitial = resolve })
  const controller = createAuthController(() => client, { storage: storage() })
  const pending = controller.start(); await Promise.resolve()
  client.auth.emit(session('new-owner'))
  resolveInitial({ data: { session: session('old-owner') } }); await pending
  assert.equal(controller.getSnapshot().user.id, 'new-owner'); controller.dispose()
})

test('invalid login leaves the gate closed and a rejected old token cannot log out a refreshed session', async () => {
  const client = fakeAuth(null)
  client.auth.signInWithPassword = async () => ({ data: {}, error: Error('Invalid login credentials') })
  const controller = createAuthController(() => client, { storage: storage() }); await controller.start()
  await assert.rejects(controller.authenticate('login', 'synthetic@example.invalid', 'wrong'), /Invalid login/)
  assert.equal(controller.getSnapshot().status, 'signed_out')
  client.auth.emit(session('a', 'new-token')); controller.rejectToken('old-token')
  assert.equal(controller.getSnapshot().status, 'authenticated')
  controller.rejectToken('new-token'); assert.equal(controller.getSnapshot().user, null)
  await Promise.resolve(); controller.dispose()
})

test('no request is sent without a session or after identity changes while loading its token', async () => {
  const original = globalThis.fetch; let calls = 0, finish
  globalThis.fetch = async () => { calls++; return new Response('{}') }
  try {
    const closed = createRequest('/api', { token: async () => { throw Object.assign(Error('Sign in'), { status: 401 }) } })
    await assert.rejects(closed('/items'), (error) => error.status === 401)
    changeWorkspace('before-token')
    const waiting = createRequest('/api', { token: () => new Promise((resolve) => { finish = resolve }) })
    const response = waiting('/items', { method: 'POST', body: { title: 'Old intent' } })
    changeWorkspace('after-token'); finish('old-token')
    await assert.rejects(response, (error) => error.name === 'AbortError'); assert.equal(calls, 0)
  } finally { globalThis.fetch = original; changeWorkspace('sqlite') }
})

test('response JSON finishing after logout cannot expose the previous account', async () => {
  const original = globalThis.fetch; let finish
  changeWorkspace('json-owner')
  globalThis.fetch = async () => ({ ok: true, status: 200, json: () => new Promise((resolve) => { finish = resolve }) })
  try {
    const pending = createRequest('/api')('/items'); await Promise.resolve(); await Promise.resolve()
    changeWorkspace('anonymous'); finish([{ title: 'Old private item' }])
    await assert.rejects(pending, (error) => error.name === 'AbortError')
  } finally { globalThis.fetch = original; changeWorkspace('sqlite') }
})

test('session restoration errors offer a password-login recovery path', async () => {
  const client = fakeAuth(null); client.auth.getSession = async () => { throw Error('Unavailable') }
  const controller = createAuthController(() => client, { storage: storage() }); await controller.start()
  assert.equal(controller.getSnapshot().status, 'error')
  controller.showLogin(); assert.equal(controller.getSnapshot().status, 'signed_out')
  await controller.authenticate('login', 'a', 'synthetic-password')
  assert.equal(controller.getSnapshot().user.id, 'a'); controller.dispose()
})
