import assert from 'node:assert/strict'
import { test } from 'node:test'
import { changeWorkspace } from '../src/auth/workspace.js'
import { screenshotSession } from '../src/utils/screenshotSession.js'
import { creationProposal, creationProposals, suggestionDraft } from '../src/utils/screenshotImport.js'
import { features } from '../src/auth/config.js'

test('screenshot drafts and saved confirmations are owner-scoped and restored only for that owner', () => {
  const values = new Map()
  const storage = { getItem: (key) => values.get(key), setItem: (key, value) => values.set(key, value) }
  changeWorkspace('screenshot-owner-a')
  const a = screenshotSession(storage)
  a.write({ version: 1, rows: [{ title: 'Private draft' }] })
  a.write({ request: { request_id: 'stable-key' } }, '-batch')
  changeWorkspace('screenshot-owner-b')
  const b = screenshotSession(storage)
  assert.equal(b.read(), null); assert.equal(b.read('-batch'), null)
  assert.throws(() => a.write({ rows: ['late extraction'] }), { name: 'AbortError' })
  assert.throws(() => a.read(), { name: 'AbortError' })
  b.write({ version: 1, rows: [] })
  changeWorkspace('screenshot-owner-a')
  const restored = screenshotSession(storage)
  assert.equal(restored.read().rows[0].title, 'Private draft')
  assert.equal(restored.read('-batch').request.request_id, 'stable-key')
  changeWorkspace('sqlite')
  const sqlite = screenshotSession(storage)
  assert.equal(sqlite.read(), null)
  sqlite.write({ version: 1, rows: ['local draft'] })
  assert.equal(JSON.parse(values.get('dehaze-screenshot-drafts-v1')).rows[0], 'local draft')
})

test('notes stay notes through screenshot review and can retain attached date-only reminders', () => {
  const row = suggestionDraft({ kind: 'note', title: 'Reference idea', description: 'Keep this thought',
    source_text: 'Original source', warnings: [], all_day: false,
    reminder: { remind_date: '2026-12-08', timezone: 'UTC' } })
  const result = creationProposal(row)
  assert.equal(result.operation, 'create_item')
  assert.equal(result.item.item.type, 'note')
  assert.equal(result.source_text, 'Original source')
  assert.equal(result.item.item.due_date, undefined)
  const proposals = creationProposals(row)
  assert.equal(proposals.length, 2)
  assert.equal(proposals[1].reminder.item_action_key, result.item.action_key)
  assert.equal(proposals[1].reminder.reminder.remind_date, '2026-12-08')
  assert.equal(features.ocr, true)
})

test('blocked browser storage does not crash the importer before a user can extract', () => {
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'sessionStorage')
  try {
    Object.defineProperty(globalThis, 'sessionStorage', { configurable: true, get() { throw new Error('Storage blocked') } })
    const session = screenshotSession()
    assert.equal(session.read(), null)
    assert.equal(session.read('-batch'), null)
    assert.throws(() => session.write({ request: {} }), /Storage blocked/)
  } finally {
    if (previous) Object.defineProperty(globalThis, 'sessionStorage', previous)
    else delete globalThis.sessionStorage
  }
})
