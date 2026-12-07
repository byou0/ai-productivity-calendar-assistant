import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { api } from '../src/api/client.js'
import { reopenCompletedOccurrence } from '../src/utils/recurrence.js'

let server, Group, List
const group = { id: 'recurring-task:7', entry_kind: 'recurring_task', parent_item_id: 7,
  parent_revision: 'revision', latest_mark_id: 'exact-mark', latest_occurrence_date: '2026-12-07',
  can_reopen: true, title: 'Pay rent', priority: 'high', completed_count: 2,
  completed_at: '2026-12-04T12:00:00Z', recurrence_active: true,
  recurrence_schedule: { frequency: 'monthly', start_date: '2026-12-01', day_of_month: 1, timezone: 'UTC' } }
before(async () => {
  server = await createServer({ server: { middlewareMode: true, watch: null, ws: false } })
  Group = (await server.ssrLoadModule('/src/components/ClearedRecurringTask.jsx')).default
  List = (await server.ssrLoadModule('/src/components/ItemList.jsx')).default
})
after(async () => { await server?.close() })

test('grouped Cleared checkbox clearly targets only the latest occurrence', () => {
  const html = renderToStaticMarkup(createElement(Group, { item: group, onSelect() {}, onReopenOccurrence() {} }))
  assert.match(html, /Reopen latest completed occurrence of Pay rent/)
  assert.match(html, /Reopen only the occurrence scheduled 2026-12-07/)
  assert.match(html, /2.*completed/)
  assert.doesNotMatch(html, /Delete task|Restore task|Archive task/)
})

test('replaced/removed schedules explicitly disable reopening and explain why', () => {
  const html = renderToStaticMarkup(createElement(Group, { item: { ...group, can_reopen: false }, onSelect() {}, onReopenOccurrence() {} }))
  assert.match(html, /<button[^>]*disabled=""[^>]*aria-label="Reopen latest/)
  assert.match(html, /history is read-only/)
  assert.match(html, /View task/)
})

test('legacy grouped responses render a real checkmark button rather than a decorative icon', () => {
  const legacy = { ...group }
  for (const key of ['can_reopen', 'parent_revision', 'latest_mark_id', 'latest_occurrence_date']) delete legacy[key]
  const html = renderToStaticMarkup(createElement(Group, { item: legacy, onSelect() {}, onReopenOccurrence() {} }))
  assert.match(html, /<button[^>]*aria-label="Reopen latest completed occurrence/)
  assert.doesNotMatch(html, /role="img"/)
})

test('legacy click resolves the observed completion and current revision before calling reopen', async () => {
  let written
  const calls = []
  const target = { mark_id: 'observed-mark', parent_item_id: 7, occurrence_date: '2026-12-07', completed_at: '2026-12-04T12:00:00Z' }
  const client = {
    async taskCompletions(id) { calls.push(['history', id]); return { records: [target] } },
    async taskRecurrence(id) { calls.push(['recurrence', id]); return { revision: 'current' } },
    async reopenTaskOccurrence(...args) { written = args },
  }
  const result = await reopenCompletedOccurrence(client, { parent_item_id: 7, completed_at: target.completed_at })
  assert.equal(result.mark_id, 'observed-mark')
  assert.deepEqual(calls, [['history', 7], ['recurrence', 7]])
  assert.deepEqual(written, [7, 'observed-mark', { expected_revision: 'current', expected_marked_at: target.completed_at }])
})

test('legacy recovery never substitutes a newer or ambiguous completion', async () => {
  let writes = 0
  const observed = { parent_item_id: 7, completed_at: '2026-12-04T12:00:00Z' }
  const client = { taskCompletions: async () => ({ records: [{ mark_id: 'newer', completed_at: '2026-12-05T12:00:00Z' }] }),
    reopenTaskOccurrence: async () => { writes++ } }
  await assert.rejects(reopenCompletedOccurrence(client, observed), /changed or is ambiguous/)
  client.taskCompletions = async () => ({ records: [{ mark_id: 'one', completed_at: observed.completed_at }, { mark_id: 'two', completed_at: observed.completed_at }] })
  await assert.rejects(reopenCompletedOccurrence(client, observed), /changed or is ambiguous/)
  assert.equal(writes, 0)
})

test('missing backend route reports the required restart instead of an unexplained failure', async () => {
  const client = { reopenTaskOccurrence: async () => { throw Object.assign(new Error('Not Found'), { status: 404, detail: 'Not Found' }) } }
  await assert.rejects(reopenCompletedOccurrence(client, { parent_item_id: 7, parent_revision: 'r', mark_id: 'mark', completed_at: '2026-12-04T12:00:00Z' }), /Restart or update the backend/)
})

test('current metadata reopens the exact mark without extra lookups or replacing its revision', async () => {
  let sent
  const client = { taskCompletions() { throw Error('Unnecessary read') }, taskRecurrence() { throw Error('Unnecessary read') },
    async reopenTaskOccurrence(...args) { sent = args } }
  await reopenCompletedOccurrence(client, { ...group, mark_id: group.latest_mark_id, occurrence_date: group.latest_occurrence_date })
  assert.deepEqual(sent, [7, 'exact-mark', { expected_revision: 'revision', expected_marked_at: group.completed_at }])
})

test('item list passes parent busy state to grouped occurrence control', () => {
  const html = renderToStaticMarkup(createElement(List, { title: 'Cleared', items: [group], busyIds: new Set([7]), onSelect() {}, onReopenOccurrence() {} }))
  assert.match(html, /<button[^>]*disabled=""[^>]*aria-label="Reopen latest/)
})

test('reopen transport uses exact parent/mark and observed revision/timestamp', async () => {
  const original = globalThis.fetch
  let sent
  globalThis.fetch = async (url, options) => { sent = { url, ...options }; return new Response('{}', { headers: { 'Content-Type': 'application/json' } }) }
  try {
    const body = { expected_revision: 'observed', expected_marked_at: '2026-12-04T12:00:00Z' }
    await api.reopenTaskOccurrence(7, 'mark/7', body)
    assert.match(sent.url, /\/items\/7\/recurrence\/marks\/mark%2F7\/reopen$/)
    assert.equal(sent.method, 'POST')
    assert.deepEqual(JSON.parse(sent.body), body)
  } finally { globalThis.fetch = original }
})
