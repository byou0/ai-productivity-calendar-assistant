import assert from 'node:assert/strict'
import { test } from 'node:test'
import { beginQuickCapture, bindChatState, clearCaptureState, readChatState, writeChatState } from '../src/utils/chat.js'
import { changeWorkspace } from '../src/auth/workspace.js'
import { contextualMessage, contextKey, mergeContext } from '../src/utils/assistant.js'
import { screenshotSession } from '../src/utils/screenshotSession.js'
import { suggestionDraft } from '../src/utils/screenshotImport.js'

const storage = () => {
  const rows = new Map()
  return { getItem: key => rows.get(key) || null, setItem: (key, value) => rows.set(key, value), removeItem: key => rows.delete(key) }
}

test('clear removes only the retired temporary thread and its draft; permanent plans and saved resources are independent', () => {
  changeWorkspace('capture-clear-fixture')
  writeChatState('selected', 'permanent')
  writeChatState('draft.permanent', 'Continue my plan')
  writeChatState('outbox.permanent', { interaction_id: 'pending-approval' })
  beginQuickCapture('Temporary follow-up', 'temporary')
  writeChatState('edit.temporary', { text: 'A correction' })
  writeChatState('outbox.temporary', { text: 'Unacknowledged' })
  clearCaptureState()
  for (const key of ['quick_capture.selected', 'quick_capture.creating', 'draft.temporary', 'outbox.temporary', 'edit.temporary']) assert.equal(readChatState(key), null)
  assert.equal(readChatState('selected'), 'permanent')
  assert.equal(readChatState('draft.permanent'), 'Continue my plan')
  assert.deepEqual(readChatState('outbox.permanent'), { interaction_id: 'pending-approval' })
  changeWorkspace('sqlite')
})

test('logout drops sensitive capture and screenshot state, preserves permanent drafts, and fences stale writers', () => {
  const before = globalThis.sessionStorage
  globalThis.sessionStorage = storage()
  try {
    changeWorkspace('capture-logout-fixture')
    const old = bindChatState()
    writeChatState('draft.permanent', 'Saved conversation draft')
    writeChatState('manual.text', 'Private direct-save draft')
    beginQuickCapture('Private temporary draft', 'temporary-logout')
    screenshotSession().write({ version: 1, rows: [{ title: 'Private extraction' }] })
    screenshotSession().write({ interaction_id: 'private-review' }, '-batch')
    changeWorkspace('anonymous')
    assert.equal(old.active(), false)
    old.write('quick_capture.selected', 'must-not-return')
    changeWorkspace('capture-logout-fixture')
    assert.equal(readChatState('quick_capture.selected'), null)
    assert.equal(readChatState('draft.temporary-logout'), null)
    assert.equal(readChatState('manual.text'), null)
    assert.equal(screenshotSession().read(), null)
    assert.equal(screenshotSession().read('-batch'), null)
    assert.equal(readChatState('draft.permanent'), 'Saved conversation draft')
  } finally { globalThis.sessionStorage = before; changeWorkspace('sqlite') }
})

test('finishing retirement of an old capture does not erase a newer capture selected in another window', () => {
  changeWorkspace('capture-retirement-race-fixture')
  beginQuickCapture('Older draft', 'older-capture')
  beginQuickCapture('Newer draft', 'newer-capture')
  clearCaptureState(bindChatState(), 'older-capture')
  assert.equal(readChatState('quick_capture.selected'), 'newer-capture')
  assert.equal(readChatState('quick_capture.creating'), 'newer-capture')
  assert.equal(readChatState('draft.newer-capture'), 'Newer draft')
  assert.equal(readChatState('draft.older-capture'), null)
  changeWorkspace('sqlite')
})

test('routine occurrence context remains distinct from its series and rejects a stale occurrence', async () => {
  const series = { kind: 'routine', id: 7, label: 'Exercise series' }
  const occurrence = { ...series, occurrenceDate: '2026-12-11', ruleId: 3, label: 'Exercise December 11' }
  assert.equal(mergeContext([series], [occurrence]).length, 2)
  assert.notEqual(contextKey(series), contextKey(occurrence))
  const api = { routine: async () => ({ id: 7, title: 'Exercise', outstanding: { occurrence_date: '2026-12-11', rule_id: 3 } }) }
  assert.match(await contextualMessage('Discuss only', [occurrence], api), /only this occurrence/)
  await assert.rejects(contextualMessage('Discuss', [occurrence], { routine: async () => ({ id: 7, outstanding: null }) }), /occurrence has changed/)
})

test('screenshot context uses current selected drafts, excludes saved rows, never includes the image or approval', async () => {
  const before = globalThis.sessionStorage
  globalThis.sessionStorage = storage()
  try {
    changeWorkspace('capture-screenshot-fixture')
    const row = suggestionDraft({ kind: 'task', title: 'Current edited title', due_date: '2026-12-18', warnings: [], source_text: 'Assignment by Friday' })
    screenshotSession().write({ version: 1, rows: [row, { ...row, id: 'saved', title: 'Already saved', status: 'saved' }, { ...row, id: 'excluded', title: 'Excluded', selected: false }], timeFormat: '12h' })
    const text = await contextualMessage('Discuss', [{ kind: 'screenshot', label: 'Selected suggestions' }], {})
    assert.match(text, /Current edited title/)
    assert.match(text, /Assignment by Friday/)
    assert.match(text, /not saved items or approval/)
    assert.doesNotMatch(text, /Already saved|Excluded|data:image/)
    screenshotSession().write({ version: 1, rows: [] })
    await assert.rejects(contextualMessage('Discuss', [{ kind: 'screenshot' }], {}), /No selected screenshot drafts/)
  } finally { globalThis.sessionStorage = before; changeWorkspace('sqlite') }
})
