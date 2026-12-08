import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { archiveDeletionPrompt, deleteArchivedItems, selectedArchivedItems } from '../src/utils/archive.js'

const item = (id, extra = {}) => ({ id, title: `Archived task ${id}`, type: 'task', section: 'in_focus', archived_at: '2026-12-01T12:00:00Z', revision: `revision-${id}`, ...extra })
let server, ArchiveList
before(async () => {
  server = await createServer({ server: { middlewareMode: true, watch: null, ws: false } })
  ArchiveList = (await server.ssrLoadModule('/src/components/ArchiveList.jsx')).default
})
after(async () => { await server?.close() })

test('archive exposes named inspection, selection, restore and manual deletion controls', () => {
  const html = renderToStaticMarkup(createElement(ArchiveList, { items: [item(1), item(2, { type: 'note' }), item(3, { archived_at: null })], busyIds: new Set(), onSelect() {}, onRestore() {}, onDelete() {} }))
  assert.match(html, /Select Archived task 1/)
  assert.match(html, /Restore Archived task 1/)
  assert.match(html, /Permanently delete Archived task 1/)
  assert.match(html, /Open Archived task 1/)
  assert.match(html, /Select all 2 matching items/)
  assert.doesNotMatch(html, /Select Archived task 3|Complete Archived task/)
})

test('selection covers every filtered result, never active or hidden items', () => {
  const all = Array.from({ length: 60 }, (_, n) => item(n + 1))
  const selected = new Set(all.map((row) => row.id))
  assert.equal(selectedArchivedItems(all, selected).length, 60)
  assert.deepEqual(selectedArchivedItems(all.slice(10, 13), selected).map((row) => row.id), [11, 12, 13])
  assert.deepEqual(selectedArchivedItems([item(1, { archived_at: null })], selected), [])
  assert.deepEqual(selectedArchivedItems(all, new Set()), [])
})

test('deletion confirmation names a single item or the exact batch count and is irreversible', () => {
  assert.match(archiveDeletionPrompt([item(1)]), /"Archived task 1"/)
  assert.match(archiveDeletionPrompt([item(1), item(2)]), /2 archived items/)
  assert.match(archiveDeletionPrompt([item(1)]), /cannot be undone/)
})

test('bulk requests retain revisions and report partial failures without retrying successes', async () => {
  const calls = []
  const rows = [item(1), item(2), item(3)]
  const result = await deleteArchivedItems(rows, async (row) => {
    calls.push([row.id, row.revision])
    if (row.id === 2) throw new Error('This record changed. Reload it before deleting.')
  })
  assert.deepEqual(result.succeeded, [1, 3])
  assert.deepEqual(calls, rows.map((row) => [row.id, row.revision]))
  assert.equal(result.failed[0].title, 'Archived task 2')
  assert.match(result.failed[0].message, /record changed/)
  const retry = selectedArchivedItems(rows.filter((row) => !result.succeeded.includes(row.id)), new Set(result.failed.map((row) => row.id)))
  assert.deepEqual(retry.map((row) => row.id), [2])
})

test('an active item is rejected before its delete transport can run', async () => {
  const result = await deleteArchivedItems([item(1, { archived_at: null })], () => assert.fail('Active item deletion'))
  assert.equal(result.failed.length, 1)
  assert.deepEqual(result.succeeded, [])
})
