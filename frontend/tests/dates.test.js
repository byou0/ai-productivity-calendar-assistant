import assert from 'node:assert/strict'
import process from 'node:process'
import { test } from 'node:test'
import { dayDeadlines, displayDate, localDateKey, scheduleForm, scheduleLabel, schedulePayload, shiftDate } from '../src/utils/dates.js'

process.env.TZ = 'America/New_York'

test('calendar dates remain local dates and shift across month/year boundaries', () => {
  assert.equal(localDateKey(new Date('2026-11-06T12:00:00')), '2026-11-06')
  assert.equal(shiftDate('2026-12-31', 1), '2027-01-01')
  assert.equal(shiftDate('2026-11-01', -1), '2026-10-31')
  assert.equal(displayDate('2026-11-06', { day: 'numeric' }), '6')
})

test('a date-only deadline never acquires a timestamp', () => {
  const payload = schedulePayload(scheduleForm({ due_date: '2026-11-06' }))
  assert.equal(payload.due_date, '2026-11-06')
  assert.equal(payload.due_at, null)
  assert.equal(payload.due_window_start, null)
})

test('an exact timestamp round trips through local input without losing seconds', () => {
  const instant = '2026-11-06T22:00:21.123Z'
  const form = scheduleForm({ due_at: instant })
  assert.equal(form.instant, '2026-11-06T17:00:21.123')
  assert.equal(schedulePayload(form).due_at, instant)
})

test('choosing a new time at minute precision produces an ordinary UTC timestamp', () => {
  const form = { ...scheduleForm(), mode: 'exact', instant: '2026-11-06T17:30' }
  assert.equal(schedulePayload(form).due_at, '2026-11-06T22:30:00.000Z')
})

test('flexible and text-only schedules preserve their precision', () => {
  const payload = schedulePayload(scheduleForm({ due_window_start: '2026-11-09', due_window_end: '2026-11-15', due_text: 'next week' }))
  assert.equal(payload.due_window_start, '2026-11-09')
  assert.equal(payload.due_window_end, '2026-11-15')
  assert.equal(payload.due_at, null)
  assert.equal(payload.due_date, null)
  assert.equal(scheduleLabel(payload), 'next week')
  const text = schedulePayload(scheduleForm({ remind_text: 'when things settle down' }, 'remind'), 'remind')
  assert.equal(text.remind_at, null)
  assert.equal(text.remind_text, 'when things settle down')
})

test('changing precision explicitly clears all previous structured fields', () => {
  const form = scheduleForm({ due_at: '2026-11-06T22:00:00Z' })
  const payload = schedulePayload({ ...form, mode: 'date', date: '2026-11-07' })
  assert.equal(payload.due_at, null)
  assert.equal(payload.due_date, '2026-11-07')
  assert.equal(payload.due_window_start, null)
  assert.equal(payload.due_window_end, null)
})

test('removing scheduling clears wording as well as dates', () => {
  const form = scheduleForm({ due_text: 'next week' })
  const payload = schedulePayload({ ...form, mode: 'none' })
  assert.ok(Object.values(payload).every((value) => value === null))
})

test('invalid windows, missing input, and nonexistent daylight-saving times are rejected', () => {
  const form = scheduleForm()
  assert.throws(() => schedulePayload({ ...form, mode: 'window', start: '2026-11-15', end: '2026-11-09' }))
  assert.throws(() => schedulePayload({ ...form, mode: 'exact' }))
  assert.throws(() => schedulePayload({ ...form, mode: 'text' }))
  assert.throws(() => schedulePayload({ ...form, mode: 'exact', instant: '2026-03-08T02:30' }))
})

test('day timeline uses local days, sorts instants, and excludes completed, archived, and flexible items', () => {
  const items = [
    { id: 1, due_date: '2026-11-06' },
    { id: 2, due_at: '2026-11-07T01:00:00Z' },
    { id: 3, due_at: '2026-11-06T16:00:00Z' },
    { id: 4, due_date: '2026-11-06', completed_at: '2026-11-06T15:00:00Z' },
    { id: 5, due_date: '2026-11-06', archived_at: '2026-11-06T15:00:00Z' },
    { id: 6, due_window_start: '2026-11-06', due_window_end: '2026-11-09' },
    { id: 7, due_text: 'next week' },
  ]
  const result = dayDeadlines(items, '2026-11-06')
  assert.deepEqual(result.dateOnly.map((item) => item.id), [1])
  assert.deepEqual(result.timed.map((item) => item.id), [3, 2])
})
