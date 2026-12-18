import assert from 'node:assert/strict'
import { before, after, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { dailyBrief, occurrenceDeadline } from '../src/utils/dailyBrief.js'
import { calendarContext, contextualMessage, mergeContext } from '../src/utils/assistant.js'
import { confirmationReview } from '../src/utils/confirmation.js'
import { api } from '../src/api/client.js'

let server, Sidebar, Brief, Blocks, Row, App
before(async () => {
  server = await createServer({ server: { middlewareMode: true, watch: null, ws: false } })
  Sidebar = (await server.ssrLoadModule('/src/components/Sidebar.jsx')).default
  Brief = (await server.ssrLoadModule('/src/components/DailyBrief.jsx')).default
  Blocks = (await server.ssrLoadModule('/src/components/ResponseBlocks.jsx')).default
  Row = (await server.ssrLoadModule('/src/components/ItemList.jsx')).ItemRow
  App = (await server.ssrLoadModule('/src/App.jsx')).default
})
after(async () => { await server?.close() })
const task = (id, fields = {}) => ({ id, title: `Task ${id}`, type: 'task', section: 'in_focus', ...fields })

test('original inline capture layout uses one temporary composer, manual toggle and collapse control', () => {
  const previous = globalThis.window
  try {
    globalThis.window = { location: { hash: '#overview' }, matchMedia: () => ({ matches: false }) }
    const overview = renderToStaticMarkup(createElement(App))
    assert.match(overview, /class="quick-capture-panel"/)
    assert.equal((overview.match(/id="quick-capture-message"/g) || []).length, 1)
    assert.match(overview, />Manual<\/label>/)
    assert.match(overview, /Collapse Quick Capture/)
    assert.match(overview, /Capture a thought, task, or reminder/)
    assert.doesNotMatch(overview, /capture-surface|inline-capture-host|capture-mode/)
    globalThis.window.location.hash = '#tasks'
    const tasks = renderToStaticMarkup(createElement(App))
    assert.equal((tasks.match(/id="quick-capture-message"/g) || []).length, 1)
    assert.match(tasks, />Quick Capture<\/button>/)
  } finally { globalThis.window = previous }
})

test('original sidebar destinations and labels remain intact without experimental navigation', () => {
  for (const page of ['overview', 'inbox', 'tasks', 'calendar', 'routines', 'chat', 'archive']) {
    const html = renderToStaticMarkup(createElement(Sidebar, { page, items: [] }))
    for (const label of ['Overview', 'Thought Inbox', 'Tasks &amp; notes', 'Calendar', 'Routines', 'AI Chat', 'Archive']) assert.ok(html.includes(label), label)
    assert.equal((html.match(/aria-current="page"/g) || []).length, 1)
    assert.doesNotMatch(html, />Today<|>Work<|>Planning</)
  }
})

test('daily brief counts exact saved deadlines once without changing placement or priority', () => {
  const items = [task(1, { due_date: '2026-12-10', priority: 'urgent', section: 'on_horizon' }),
    task(2, { due_date: '2026-12-11' }), task(3, { due_date: '2026-12-18' }),
    task(4, { due_date: '2026-12-19' }), task(5, { due_date: '2026-12-11', completed_at: '2026-12-11' }),
    task(6, { due_date: '2026-12-10', archived_at: '2026-12-11' }), task(7, { type: 'note', due_date: '2026-12-10' }),
    task(8, { due_window_start: '2026-12-10', due_window_end: '2026-12-18', due_text: 'Maybe next week' })]
  const before = structuredClone(items)
  const result = dailyBrief([...items, items[0]], new Date('2026-12-11T15:00:00Z'), 'America/New_York')
  assert.deepEqual([result.overdue, result.dueToday, result.upcoming], [1, 1, 1])
  assert.deepEqual(items, before)
})

test('brief respects local midnight, timed overdue status, DST and date-only deadlines', () => {
  const items = [task(1, { due_date: '2026-03-08' }), task(2, { due_at: '2026-03-08T06:59:00Z' }), task(3, { due_at: '2026-03-08T07:30:00Z' })]
  const beforeMidnight = dailyBrief(items, new Date('2026-03-08T04:59:00Z'), 'America/New_York')
  assert.equal(beforeMidnight.today, '2026-03-07'); assert.equal(beforeMidnight.upcoming, 3)
  const afterJump = dailyBrief(items, new Date('2026-03-08T07:00:00Z'), 'America/New_York')
  assert.deepEqual([afterJump.overdue, afterJump.dueToday], [1, 2])
  const tokyo = dailyBrief([task(1, { due_date: '2026-12-12' })], new Date('2026-12-11T15:30:00Z'), 'Asia/Tokyo')
  assert.equal(tokyo.today, '2026-12-12'); assert.equal(tokyo.dueToday, 1)
})

test('recurrence is authoritative in both the brief and task row, including short-month occurrence dates', () => {
  const item = task(1, { due_date: '2026-01-31', recurrence: { schedule: { frequency: 'monthly', day_of_month: 31 }, completion_target: { occurrence_date: '2026-02-28' } } })
  assert.equal(occurrenceDeadline(item).due_date, '2026-02-28')
  assert.equal(dailyBrief([item], new Date('2026-02-28T12:00:00Z'), 'UTC').dueToday, 1)
  const html = renderToStaticMarkup(createElement(Row, { item, onSelect() {}, onToggle() {} }))
  assert.match(html, /Feb 28/); assert.doesNotMatch(html, /Jan 31/)
  assert.equal(occurrenceDeadline({ ...item, recurrence: { schedule: item.recurrence.schedule } }).due_date, null)
})

test('brief is compact deterministic information, with useful loading/incomplete/empty states', () => {
  const html = props => renderToStaticMarkup(createElement(Brief, { items: [], onOpen() {}, ...props }))
  assert.match(html({}), /Daily brief/); assert.match(html({}), /No dated tasks/)
  assert.match(html({ loading: true }), /Checking your day/)
  assert.match(html({ incomplete: true }), /workspace reconnects/)
  assert.doesNotMatch(html({}), /No AI ranking|America\//); assert.doesNotMatch(html({}), /textarea|High-priority work/)
})

test('selected record context is bounded, removable and read again through authorized APIs', async () => {
  const chips = mergeContext([], [{ kind: 'item', id: 21, label: 'Old title' }])
  const reads = []
  const text = await contextualMessage('Discuss', chips, { item: async id => { reads.push(id); return { id, type: 'note', title: 'Current title' } } })
  assert.deepEqual(reads, [21]); assert.match(text, /note ID 21: Current title/); assert.match(text, /not approval/)
  assert.equal(await contextualMessage('Discuss', [], { item() { assert.fail('Detached context was fetched') } }), 'Discuss')
  await assert.rejects(contextualMessage('Discuss', chips, { item: async () => { throw Error('Not found') } }), /Not found/)
})

test('Calendar edit review shows before/after local times, timezone, named destination and exact action', () => {
  const before = { title: 'Bench booking', start: { dateTime: '2026-12-18T14:00:00-05:00', timeZone: 'America/New_York' }, end: { dateTime: '2026-12-18T15:00:00-05:00' } }
  const action = { action_id: 'event-edit', operation: 'update_calendar_event', title: 'Bench booking', arguments: { _before: before, _calendar_name: 'Lab calendar', calendar_id: 'lab', changes: [{ field: 'start', value: { date_time: '2026-12-18T15:00:00-05:00', timezone: 'America/New_York' } }, { field: 'end', value: { date_time: '2026-12-18T16:00:00-05:00' } }] } }
  const html = renderToStaticMarkup(createElement(Blocks, { envelope: { blocks: [{ type: 'interaction', kind: 'confirmation', status: 'pending', interaction_id: 'p', preview: [action], controls: [{ id: 'confirm', kind: 'confirm', label: 'Confirm' }] }] }, onControl() {} }))
  for (const label of ['Before', 'After', 'America/New_York', 'Lab calendar', 'Update event']) assert.ok(html.includes(label), label)
  assert.doesNotMatch(html, /\[object Object\]/)
})

test('Calendar context distinguishes the event, calendar, local times and timezone and revalidates its owner-scoped read', async () => {
  const event = { id: 'bench-1', calendar_id: 'lab', title: 'Bench booking', start: { dateTime: '2026-12-18T14:00:00-05:00', timeZone: 'America/New_York' }, end: { dateTime: '2026-12-18T15:00:00-05:00' } }
  const chip = calendarContext(event)
  assert.equal(chip.id, 'bench-1'); assert.equal(chip.calendarId, 'lab')
  assert.match(chip.label, /2026/); assert.match(chip.label, /America\/New_York/)
  const calls = []
  const text = await contextualMessage('Discuss only', [chip], {}, { config: async () => ({ account_id: 'current-owner' }), event: async (...args) => { calls.push(args); return event } })
  assert.deepEqual(calls, [['current-owner', 'lab', 'bench-1']])
  assert.match(text, /current ETag/); assert.match(text, /not approval/)
  await assert.rejects(contextualMessage('Discuss', [chip], {}, { config: async () => ({ account_id: 'current-owner' }), event: async () => ({ ...event, calendar_id: 'other' }) }), /no longer available/)
})

test('selected counts, edited values and exclusion payloads share one review projection', () => {
  const preview = ['One', 'Two'].map((title, index) => ({ action_id: `a${index}`, title, operation: 'create_item', creation_batch: true, arguments: { item: { title, type: 'task' } } }))
  const result = confirmationReview(preview, { a0: { included: true, title: 'Edited' }, a1: { included: false } })
  assert.equal(result.label, 'Save 1 task'); assert.equal(result.selected[0].title, 'Edited')
  assert.equal(result.choices[1].included, false)
  assert.equal(confirmationReview(preview, { a0: { included: false }, a1: { included: false } }).valid, false)
  assert.equal(confirmationReview(preview).label, 'Save 2 tasks')
})

test('screenshot review transport preserves the actual nested batch contract and never executes it', async () => {
  const original = globalThis.fetch, calls = []
  globalThis.fetch = async (url, options) => { calls.push({ url, options }); return new Response('{}', { headers: { 'Content-Type': 'application/json' } }) }
  try {
    const request = { conversation_id: '11111111-1111-4111-8111-111111111111', request_id: '22222222-2222-4222-8222-222222222222', batch: { proposals: [{ operation: 'create_item', item: { action_key: 'a', item: { title: 'Review lab notes', type: 'task' } } }] } }
    await api.reviewScreenshotBatch(request, 'UTC')
    assert.equal(calls.length, 1)
    assert.match(calls[0].url, /\/screenshot-import\/batches\?timezone=UTC$/)
    assert.equal(calls[0].options.method, 'POST')
    assert.deepEqual(JSON.parse(calls[0].options.body), request)
    assert.equal(JSON.parse(calls[0].options.body).proposals, undefined)
  } finally { globalThis.fetch = original }
})
