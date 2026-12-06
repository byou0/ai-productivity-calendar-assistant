import assert from 'node:assert/strict'
import { test } from 'node:test'
import { changeWorkspace } from '../src/auth/workspace.js'
import { bindChatState } from '../src/utils/chat.js'
import { notificationDevice, showBrowserNotification } from '../src/utils/notifications.js'
import { features } from '../src/auth/config.js'
import { createRequest } from '../src/api/transport.js'

test('notification preferences and browser device receipts follow the signed-in workspace', () => {
  changeWorkspace('notifications-a')
  const a = bindChatState()
  a.write('notifications.alerts', true)
  const deviceA = notificationDevice(a)
  changeWorkspace('notifications-b')
  const b = bindChatState()
  assert.equal(b.read('notifications.alerts', false), false)
  const deviceB = notificationDevice(b)
  assert.notEqual(deviceA, deviceB)
  a.write('notifications.alerts', true)
  assert.equal(b.read('notifications.alerts', false), false)
  assert.equal(notificationDevice(b), deviceB)
  changeWorkspace('notifications-a')
  assert.equal(notificationDevice(), deviceA)
  assert.equal(bindChatState().read('notifications.alerts'), true)
  changeWorkspace('sqlite')
  assert.equal(features.notifications, true)
})

test('dismiss uses the central authenticated transport without replaying a mutation', async () => {
  const previous = globalThis.fetch
  let calls = 0
  globalThis.fetch = async (url, options) => {
    calls++
    assert.equal(url, 'http://test.invalid/notifications/record-id')
    assert.equal(options.method, 'DELETE')
    assert.equal(options.headers.Authorization, 'Bearer synthetic-token')
    return new Response(null, { status: 204 })
  }
  try {
    const request = createRequest('http://test.invalid', { token: async () => 'synthetic-token' })
    assert.equal(await request('/notifications/record-id', { method: 'DELETE' }), null)
    assert.equal(calls, 1)
  } finally { globalThis.fetch = previous }
})

test('foreground alerts retain deduplication tags and do not request permission', () => {
  let calls = 0, options
  class FakeNotification {
    static requestPermission() { calls++ }
    constructor(title, value) { options = value }
  }
  showBrowserNotification({ id: 'stable-delivery', title: 'Synthetic task' }, () => {}, FakeNotification)
  assert.equal(calls, 0)
  assert.equal(options.tag, 'dehaze:stable-delivery')
  assert.equal(options.renotify, false)
})
