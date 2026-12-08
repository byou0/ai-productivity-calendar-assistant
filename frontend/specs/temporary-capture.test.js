import assert from 'node:assert/strict'
import { test } from 'node:test'
import { captureHasEnded, captureExpiryDelay, beginQuickCapture, initialConversation, readChatState, resetQuickCapture, writeChatState } from '../src/utils/chat.js'
import { changeWorkspace } from '../src/auth/workspace.js'
import { api } from '../src/api/client.js'

test('only authoritative expiration or missing-session responses clear captures', () => {
  assert.equal(captureHasEnded({ code: 'conversation_expired', status: 409 }), true)
  assert.equal(captureHasEnded({ status: 404 }), true)
  for (const error of [{ status: 503 }, { status: 403 }, { status: 401 }, { status: 409, code: 'conversation_busy' }, new Error('Offline')]) {
    assert.equal(captureHasEnded(error), false)
  }
})

test('expiry scheduling uses meaningful activity, not worker updated_at, and only hints a server check', () => {
  const now = Date.parse('2026-12-08T15:00:00Z')
  const conversation = { is_temporary: true, created_at: '2026-12-01T12:00:00Z',
    last_user_activity_at: '2026-12-07T15:01:00Z', updated_at: '2026-12-08T15:00:00Z' }
  assert.equal(captureExpiryDelay(conversation, now), 60000)
  assert.equal(captureExpiryDelay({ ...conversation, last_user_activity_at: '2026-12-08T14:00:00Z' }, now), 23 * 3600000)
  assert.equal(captureExpiryDelay({ ...conversation, is_temporary: false }, now), null)
  assert.equal(captureExpiryDelay({ is_temporary: true }, now), null)
  assert.equal(captureExpiryDelay({ is_temporary: true, created_at: 'invalid' }, now), null)
  // A server-confirmed live capture past the local deadline must not cause a hot loop.
  assert.equal(captureExpiryDelay({ ...conversation, last_user_activity_at: '2026-12-06T15:00:00Z' }, now), 60000)
  assert.equal(captureExpiryDelay({ is_temporary: true, created_at: '2026-12-08T14:59:59Z' }, now), 24 * 3600000 - 1000)
})

test('retirement uses the existing transport and temporary-only server endpoint', async () => {
  const fetchBefore = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options })
    return { ok: true, status: 204 }
  }
  try {
    await api.retireConversation('11111111-1111-4111-8111-111111111111')
    assert.equal(calls.length, 1)
    assert.equal(calls[0].options.method, 'POST')
    assert.match(calls[0].url, /\/chat\/conversations\/11111111-1111-4111-8111-111111111111\/retire$/)
  } finally { globalThis.fetch = fetchBefore }
})

test('ending one account capture leaves other account and permanent selections intact', () => {
  changeWorkspace('synthetic-lifecycle-a')
  writeChatState('selected', 'permanent-a')
  beginQuickCapture('Unsent draft', 'temporary-a')
  changeWorkspace('synthetic-lifecycle-b')
  beginQuickCapture('Another draft', 'temporary-b')
  resetQuickCapture()
  assert.equal(initialConversation(true), null)
  changeWorkspace('synthetic-lifecycle-a')
  assert.equal(initialConversation(true), 'temporary-a')
  assert.equal(readChatState('selected'), 'permanent-a')
  assert.equal(readChatState('draft.temporary-a'), 'Unsent draft')
  resetQuickCapture()
  changeWorkspace('sqlite')
})
