import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { suggestionDraft, creationProposals, draftIssue, allDayForm, restoreDraft, releaseDraft, mergeBatch, projectRows, screenshotSummary } from '../src/utils/screenshotImport.js'

const event = (fields = {}) => suggestionDraft({ kind: 'event', title: 'Lecture', description: '',
  location: 'Room 12', start_date: '2027-01-12', start_time: '09:00', end_date: '2027-01-12',
  end_time: '10:00', all_day: false, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
  source_text: 'Lecture January 12, 9–10', warnings: [], ...fields })
let server, Blocks, Import
before(async () => {
  server = await createServer({ server: { middlewareMode: true, watch: null, ws: false } })
  Blocks = (await server.ssrLoadModule('/src/components/ResponseBlocks.jsx')).default
  Import = (await server.ssrLoadModule('/src/components/ScreenshotImport.jsx')).default
})
after(async () => { await server?.close(); delete globalThis.sessionStorage })

test('valid events selected by default; incomplete schedules require attention', () => {
  assert.equal(event().selected, true)
  const incomplete = event({ end_time: null })
  assert.equal(incomplete.selected, false)
  assert.ok(draftIssue(incomplete))
  assert.equal(restoreDraft({ ...event(), selected: false }).selected, false)
})

test('context-supported holiday keeps its calendar date and inferred all-day metadata', () => {
  const row = event({ title: 'Christmas Day', source_text: 'Fri 25 Christmas Day',
    start_date: '2026-12-25', end_date: '2026-12-25', start_time: null, end_time: null,
    all_day: true, time_interpretation: 'inferred_all_day', inferred_fields: ['all_day'], timezone: 'Pacific/Auckland' })
  assert.equal(row.selected, true)
  assert.match(screenshotSummary(row), /Dec 25, 2026.*All day/)
  const proposal = creationProposals(row)[0].event
  assert.deepEqual(proposal.event.start, { date: '2026-12-25' })
  assert.deepEqual(proposal.event.end, { date: '2026-12-26' })
  assert.equal(proposal.assumptions[0].field, 'all_day')
  assert.doesNotMatch(row.warnings.join(' '), /Enter converted times/)
})

test('appointment and shift date-only drafts are unselected and cannot build an action', () => {
  for (const title of ['Appointment Friday', 'Shift Friday']) {
    const row = event({ title, start_time: null, end_time: null, time_interpretation: 'unresolved' })
    assert.equal(row.selected, false)
    assert.match(draftIssue(row), /No time specified.*choose All day or enter/)
    assert.match(screenshotSummary(row), /Jan 12, 2027.*Time needed/)
    assert.throws(() => creationProposals({ ...row, selected: true }), /No time specified/)
  }
})

test('manual all-day resolution preserves extracted dates and survives revalidation/reload', () => {
  let row = event({ start_time: null, end_time: null, time_interpretation: 'unresolved' })
  row.eventForm = allDayForm(row, true)
  assert.equal(draftIssue(row), '')
  row = restoreDraft(JSON.parse(JSON.stringify(row)))
  assert.equal(row.eventForm.allDay, true)
  assert.equal(row.eventForm.start, '2027-01-12')
  assert.deepEqual(creationProposals(row)[0].event.event.start, { date: '2027-01-12' })
})

test('manual timed resolution and changing inferred all-day to timed preserve entered values', () => {
  for (const all_day of [false, true]) {
    const row = event({ start_time: null, end_time: null, all_day, time_interpretation: all_day ? 'inferred_all_day' : 'unresolved' })
    if (all_day) row.eventForm = allDayForm(row, false)
    assert.ok(draftIssue(row))
    row.eventForm.start = '2027-01-12T15:00'; row.eventForm.end = '2027-01-12T16:00'
    assert.equal(draftIssue(row), '')
    assert.match(screenshotSummary(row), /3:00 PM.*4:00 PM/)
    const first = creationProposals(row)[0].event.event
    assert.ok(first.start.date_time); assert.equal(first.start.date, undefined)
    assert.equal(row.eventForm.allDay, false)
    assert.equal(creationProposals(restoreDraft(JSON.parse(JSON.stringify(row))))[0].event.event.start.date_time, first.start.date_time)
    row.eventForm = allDayForm(row, true); row.eventForm = allDayForm(row, false)
    assert.equal(row.eventForm.start, '2027-01-12T15:00')
  }
})

test('missing date context cannot become eligible through all-day inference alone', () => {
  const row = event({ start_date: null, end_date: null, start_time: null, end_time: null, all_day: true, time_interpretation: 'inferred_all_day' })
  assert.equal(row.selected, false); assert.ok(draftIssue(row))
  assert.throws(() => creationProposals(row), /valid first and last day/)
})

test('mixed batch selects timed and all-day events, excluding unresolved date-only events', () => {
  const rows = [event(), event({ title: 'Holiday', all_day: true, start_time: null, end_time: null, time_interpretation: 'inferred_all_day' }),
    event({ title: 'Shift Friday', start_time: null, end_time: null, time_interpretation: 'unresolved' })]
  const proposals = rows.filter(row => row.selected && !draftIssue(row)).flatMap(creationProposals)
  assert.equal(proposals.length, 2)
  assert.ok(proposals[0].event.event.start.date_time); assert.ok(proposals[1].event.event.start.date)
  assert.equal(new Set(proposals.map(p => p.event.action_key)).size, 2)
})

test('edits immediately change summary and submitted calendar/time/type without a new record', () => {
  const row = event(), id = row.id
  row.title = 'Revised lecture'; row.eventForm.start = '2027-01-12T11:00'; row.eventForm.end = '2027-01-12T12:30'
  row.calendarId = 'selected-calendar'
  assert.match(screenshotSummary(row), /11:00 AM.*12:30 PM/)
  const proposal = creationProposals(row)[0]
  assert.equal(proposal.event.event.title, row.title)
  assert.equal(proposal.event.calendar_id, row.calendarId)
  assert.equal(proposal.event.action_key, id.replaceAll('-', '_'))
  row.eventForm.allDay = true; row.eventForm.start = row.eventForm.end = '2027-01-12'
  assert.match(screenshotSummary(row), /All day/)
  assert.equal(creationProposals(row)[0].event.event.end.date, '2027-01-13')
  row.kind = 'note'
  assert.equal(creationProposals(row)[0].item.item.type, 'note')
})

test('partial results, retry and reload retain successful action identity and lock it', () => {
  const rows = [event(), event({ title: 'Seminar' })]
  const preview = rows.map((row, index) => ({ action_id: `action-${index}`, arguments: { action_key: row.id.replaceAll('-', '_') } }))
  const result = (blocks) => ({ assistant_message: { envelope: { blocks } } })
  const first = mergeBatch(null, { request: { conversation_id: 'cid' }, preview, result: result([
    { type: 'action_result', action_id: 'action-0', status: 'succeeded' },
    { type: 'action_result', action_id: 'action-1', status: 'failed', error: { retryable: true } },
  ]) })
  const partial = projectRows(rows, JSON.parse(JSON.stringify(first)))
  assert.equal(partial[0].status, 'saved'); assert.equal(partial[0].selected, false)
  assert.equal(partial[1].status, 'failed')
  const retried = mergeBatch(first, { ...first, result: result([{ type: 'action_result', action_id: 'action-1', status: 'succeeded' }]) })
  const complete = projectRows(rows, retried)
  assert.deepEqual(complete.map((row) => row.status), ['saved', 'saved'])
  assert.equal(complete[0].reviewConversationId, 'cid')
  assert.equal(projectRows(complete, null)[0].parentActionId, 'action-0')
  const undone = mergeBatch(retried, { ...retried, result: result([{ type: 'action_result', action_id: 'action-0', status: 'succeeded', undone: true }]) })
  assert.equal(projectRows(rows, undone)[0].status, 'draft')
})

test('explicit cancellation releases drafts without resurrecting cancelled results', () => {
  const row = { ...event(), status: 'skipped', outcomes: [{ action_id: 'a', status: 'cancelled' }], parentActionId: 'a' }
  const released = projectRows([releaseDraft(row)], null)[0]
  assert.equal(released.status, 'draft'); assert.equal(released.selected, true)
  assert.deepEqual(released.outcomes, [])
})

test('a failed attached reminder never unlocks its successfully created parent', () => {
  const row = event(), key = row.id.replaceAll('-', '_')
  const result = { assistant_message: { envelope: { blocks: [
    { type: 'action_result', action_id: 'parent', status: 'succeeded' },
    { type: 'action_result', action_id: 'reminder', status: 'failed', error: { retryable: false } },
  ] } } }
  const [projected] = projectRows([row], { request: { conversation_id: 'cid' }, result, preview: [
    { action_id: 'parent', arguments: { action_key: key } },
    { action_id: 'reminder', arguments: { action_key: `${key}_reminder`, item_action_key: key } },
  ] })
  assert.equal(projected.status, 'saved'); assert.equal(projected.selected, false)
  assert.equal(projected.outcomes.length, 2)
})

test('extracted cards stay collapsed, selectable and accessible with no review acknowledgment', () => {
  const rows = [event(), event({ title: 'Seminar' })]
  globalThis.sessionStorage = { getItem: (key) => key.endsWith('-batch') ? null : JSON.stringify({ version: 1, rows }) }
  const html = renderToStaticMarkup(createElement(Import))
  assert.equal((html.match(/aria-expanded="false"/g) || []).length, 2)
  assert.match(html, /Select Lecture/); assert.match(html, /Continue to confirmation \(2\)/)
  assert.doesNotMatch(html, /I reviewed|Return to extracted|Scheduled start|Target calendar/)
})

test('compact screenshot confirmation preserves explicit approval and shared duplicate warning', () => {
  const envelope = { blocks: [{ type: 'interaction', interaction_id: 'review', kind: 'confirmation', status: 'pending',
    question: 'Create selected items?', controls: [{ id: 'confirm', kind: 'confirm', label: 'Confirm creations' }],
    preview: [{ action_id: 'a', title: 'Lecture', creation_batch: true, operation: 'create_calendar_event',
      arguments: {}, possible_duplicates: [{ id: 'existing' }] }] }] }
  const compact = renderToStaticMarkup(createElement(Blocks, { envelope, compactCreationReview: true, onControl() {} }))
  assert.match(compact, /Save 1 event/); assert.match(compact, /similarly titled/)
  assert.doesNotMatch(compact, /Include Lecture/)
  const normal = renderToStaticMarkup(createElement(Blocks, { envelope, onControl() {} }))
  assert.match(normal, /Include Lecture/)
})

test('date-only cards show inferred provenance or an actionable unresolved explanation', () => {
  const rows = [event({ title: 'Christmas Day', all_day: true, start_time: null, end_time: null, time_interpretation: 'inferred_all_day' }),
    event({ title: 'Appointment Friday', start_time: null, end_time: null, time_interpretation: 'unresolved' })]
  globalThis.sessionStorage = { getItem: (key) => key.endsWith('-batch') ? null : JSON.stringify({ version: 1, rows }) }
  const html = renderToStaticMarkup(createElement(Import))
  assert.match(html, /All day inferred/)
  assert.match(html, /Needs attention/)
  assert.match(html, /No time specified.*choose All day or enter/)
  assert.match(html, /aria-label="Select Appointment Friday"[^>]*disabled=""/)
  assert.match(html, /Continue to confirmation \(1\)/)
})

test('server clock format handles midnight/noon without changing payloads', () => {
  const row = event({ start_time: '00:00', end_time: '12:00' })
  const original = JSON.stringify(creationProposals(row))
  assert.match(screenshotSummary(row), /12:00 AM.*12:00 PM/)
  assert.match(screenshotSummary(row, '24h'), /00:00.*12:00/)
  assert.equal(JSON.stringify(creationProposals(row)), original)
  row.eventForm.allDay = true; row.eventForm.start = row.eventForm.end = '2027-01-12'
  assert.equal(screenshotSummary(row, '12h'), screenshotSummary(row, '24h'))
})

test('restored drafts retain the backend display format without a frontend settings control', () => {
  const rows = [event({ start_time: '15:00', end_time: '16:00' })]
  for (const timeFormat of ['12h', '24h']) {
    globalThis.sessionStorage = { getItem: key => key.endsWith('-batch') ? null : JSON.stringify({ version: 1, rows, timeFormat }) }
    const html = renderToStaticMarkup(createElement(Import))
    assert.match(html, timeFormat === '12h' ? /3:00 PM.*4:00 PM/ : /15:00.*16:00/)
    assert.doesNotMatch(html, /Time format|24-hour/)
  }
})
