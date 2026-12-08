import assert from 'node:assert/strict'
import { test } from 'node:test'
import { interactionStatusLabel, conversationForDisplay } from '../src/utils/chatPresentation.js'

test('approval and execution have distinct labels, with neutral legacy fallback', () => {
  const block = { type: 'interaction', interaction_id: 'confirm', kind: 'confirmation', status: 'resolved', decision: 'confirm', preview: [{ action_id: 'one' }, { action_id: 'two' }] }
  const result = (id, status) => ({ type: 'action_result', action_id: id, status })
  assert.equal(interactionStatusLabel(block), 'Confirmation approved')
  assert.equal(interactionStatusLabel(block, [result('one', 'succeeded')]), 'Confirmation approved')
  assert.equal(interactionStatusLabel(block, [result('one', 'succeeded'), result('two', 'failed')]), 'Approved — execution failed')
  assert.equal(interactionStatusLabel(block, [result('one', 'succeeded'), result('two', 'succeeded')]), 'Approved — actions completed')
  assert.equal(interactionStatusLabel(block, [{ ...result('one', 'succeeded'), undone: true }, result('two', 'succeeded')]), 'Confirmation approved')
  assert.equal(interactionStatusLabel({ ...block, status: 'expired' }), 'Confirmation expired')
  assert.equal(interactionStatusLabel({ ...block, status: 'cancelled', decision: 'cancel' }), 'Confirmation cancelled')
  assert.equal(interactionStatusLabel({ kind: 'confirmation', status: 'resolved' }), 'Confirmation resolved')
  assert.equal(interactionStatusLabel({ kind: 'clarification', status: 'resolved' }), 'Clarification answered')
})

test('history retains task titles, original preview and unsuccessful results', () => {
  const preview = [{ action_id: 'one', title: 'Review biology lecture notes', target_id: 199 }]
  const question = { type: 'interaction', interaction_id: 'confirm', kind: 'confirmation', status: 'resolved', decision: 'confirm', question: 'Confirm this action?', preview }
  const failed = { type: 'action_result', action_id: 'one', status: 'failed' }
  const messages = [{ role: 'assistant', status: 'succeeded', envelope: { blocks: [question, failed] } }]
  const shown = conversationForDisplay(messages)
  assert.equal(shown[0].envelope.blocks[0].preview[0].title, preview[0].title)
  assert.equal(shown[0].envelope.blocks[0].question, 'Confirm this action?')
  assert.equal(interactionStatusLabel(question, shown[0].envelope.blocks), 'Approved — execution failed')
  assert.equal(messages[0].envelope.blocks.length, 2)
})
