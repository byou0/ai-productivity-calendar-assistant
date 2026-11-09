import assert from 'node:assert/strict'
import { test } from 'node:test'
import { completionPatch, filterTasks, itemsInSection, sortItems } from '../src/utils/items.js'

const task = { type: 'task', section: 'in_focus', completed_at: null, archived_at: null }

test('checkbox reopening restores an organized section and never implicitly selects Inbox', () => {
  assert.deepEqual(completionPatch(task), { completed: true })
  const cleared = { ...task, id: 1, section: 'cleared', completed_at: '2026-11-05T15:00:00Z' }
  assert.deepEqual(completionPatch({ ...cleared, previous_section: 'on_horizon' }), { completed: false, section: 'on_horizon' })
  assert.deepEqual(completionPatch({ ...cleared, previous_section: 'inbox' }), { completed: false, section: 'in_focus' })
  assert.deepEqual(completionPatch(cleared, { 1: 'in_focus' }), { completed: false, section: 'in_focus' })
  assert.deepEqual(completionPatch({ ...cleared, previous_section: 'on_horizon' }, { 1: 'inbox' }), { completed: false, section: 'on_horizon' })
})

test('All active excludes cleared tasks, notes, and archived items', () => {
  const items = [
    { ...task, id: 1 },
    { ...task, id: 2, section: 'cleared', completed_at: '2026-11-04T15:00:00Z' },
    { ...task, id: 3, type: 'note' },
    { ...task, id: 4, archived_at: '2026-11-04T15:00:00Z' },
    { ...task, id: 5, section: 'on_horizon' },
    { ...task, id: 6, section: 'inbox' },
  ]
  assert.deepEqual(filterTasks(items).map((item) => item.id), [1, 5, 6])
  assert.deepEqual(filterTasks(items, 'cleared').map((item) => item.id), [2])
  assert.deepEqual(filterTasks(items, 'on_horizon').map((item) => item.id), [5])
})

test('reopening restores visibility in the matching group without inserting a new item', () => {
  const cleared = { ...task, id: 1, section: 'cleared', completed_at: '2026-11-04T15:00:00Z' }
  assert.equal(filterTasks([cleared]).length, 0)
  const reopened = { ...cleared, section: 'in_focus', completed_at: null }
  assert.deepEqual(filterTasks([reopened], 'in_focus'), [reopened])
  assert.equal(filterTasks([reopened], 'cleared').length, 0)
})

test('editing/reopening and restoring from archive preserve created-date order', () => {
  const items = [
    { ...task, id: 1, created_at: '2026-11-01T12:00:00Z', updated_at: '2026-11-05T12:00:00Z' },
    { ...task, id: 3, created_at: '2026-11-04T12:00:00Z' },
    { ...task, id: 2, created_at: '2026-11-04T12:00:00Z' },
  ]
  assert.deepEqual(sortItems(items).map((item) => item.id), [3, 2, 1])
  assert.deepEqual(items.map((item) => item.id), [1, 3, 2])
})

test('newly completed tasks remain checked in their original group until the view is left', () => {
  const completed = { ...task, id: 1, section: 'cleared', completed_at: '2026-11-04T15:00:00Z' }
  const active = { ...task, id: 2 }
  const retained = { 1: 'in_focus' }
  assert.deepEqual(filterTasks([completed, active], 'all', retained), [completed, active])
  assert.deepEqual(filterTasks([completed, active], 'in_focus', retained), [completed, active])
  assert.deepEqual(itemsInSection([completed, active], 'in_focus', retained), [completed, active])
  assert.equal(filterTasks([completed], 'on_horizon', retained).length, 0)
  assert.ok(completed.completed_at)
  assert.equal(completed.section, 'cleared')
  // Navigation/refresh discards the view-only retention map.
  assert.deepEqual(filterTasks([completed, active], 'all', {}), [active])
  assert.deepEqual(itemsInSection([completed, active], 'in_focus', {}), [active])
  assert.deepEqual(filterTasks([completed, active], 'cleared'), [completed])
})

test('retention supports Horizon/Inbox and does not resurrect archived or removed items', () => {
  const completed = { ...task, id: 1, section: 'cleared', completed_at: '2026-11-04T15:00:00Z' }
  for (const section of ['on_horizon', 'inbox']) {
    assert.deepEqual(itemsInSection([completed], section, { 1: section }), [completed])
  }
  const archived = { ...completed, archived_at: '2026-11-04T16:00:00Z' }
  assert.deepEqual(filterTasks([archived], 'all', { 1: 'in_focus' }), [])
  assert.deepEqual(itemsInSection([archived], 'in_focus', { 1: 'in_focus' }), [])
  assert.deepEqual(filterTasks([], 'all', { 1: 'in_focus' }), [])
  const reopened = { ...completed, section: 'in_focus', completed_at: null }
  assert.deepEqual(filterTasks([reopened]), [reopened])
})
