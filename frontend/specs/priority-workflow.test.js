import assert from 'node:assert/strict'
import { test } from 'node:test'
import { importantTasks, selectTaskPriorities, taskViewOptions, withTaskOptions } from '../src/utils/priorities.js'

const rows = [
  { id: 1, type: 'task', priority: 'normal', due_date: '2026-12-01' },
  { id: 2, type: 'task', priority: 'high', due_date: '2026-12-22' },
  { id: 3, type: 'task', priority: 'urgent', due_date: null },
  { id: 4, type: 'note', priority: 'urgent' },
  { id: 5, type: 'task', priority: 'high', archived_at: '2026-12-01' },
  { id: 6, type: 'task', priority: 'urgent', completed_at: '2026-12-01' },
]
test('default order remains unchanged, optional priority order uses deadlines for ties', () => {
  assert.deepEqual(selectTaskPriorities(rows), rows)
  const input = [rows[1], rows[0], rows[2], { ...rows[1], id: 7, due_date: '2026-12-10' }]
  assert.deepEqual(selectTaskPriorities(input, { sort: 'priority' }).map(x => x.id), [3, 7, 2, 1])
  assert.deepEqual(selectTaskPriorities(input, { sort: 'deadline' }).map(x => x.id), [1, 7, 2, 3])
  assert.equal(rows[1].priority, 'high')
})
test('priority filters apply only to tasks, missing priority remains normal', () => {
  assert.deepEqual(selectTaskPriorities(rows.slice(0, 4), { priority: 'important' }).map(x => x.id), [2, 3])
  assert.deepEqual(selectTaskPriorities([{id:8,type:'task'}], { priority: 'normal' }).map(x => x.id), [8])
  assert.equal(selectTaskPriorities(rows, { priority: 'low' }).length, 0)
})
test('Overview includes only open unarchived High and Urgent tasks', () => {
  assert.deepEqual(importantTasks(rows).map(x => x.id), [3, 2])
})
test('hash options restore after reload and preserve section and type filters', () => {
  const hash = withTaskOptions('tasks/in_focus/task', { priority: 'important', sort: 'priority' })
  assert.equal(hash, 'tasks/in_focus/task?priority=important&sort=priority')
  assert.deepEqual(taskViewOptions(hash), { priority: 'important', sort: 'priority' })
  assert.equal(withTaskOptions(hash, { priority: 'all', sort: 'default' }), 'tasks/in_focus/task')
  assert.deepEqual(taskViewOptions('tasks?priority=invalid&sort=invalid'), { priority: 'all', sort: 'default' })
})
