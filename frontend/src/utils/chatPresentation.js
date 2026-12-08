import { createElement } from 'react'

// Support the bold emphasis used in replies; all content remains escaped React text.
// This deliberately does not interpret HTML, links, or general Markdown.
export function renderChatText(text) {
  const parts = []
  const pattern = /(?<!\\)\*\*([^*\n]+)\*\*/g
  let start = 0
  for (const match of text.matchAll(pattern)) {
    parts.push(text.slice(start, match.index))
    parts.push(createElement('strong', { key: match.index }, match[1]))
    start = match.index + match[0].length
  }
  parts.push(text.slice(start))
  return parts
}

// Journal state may occur in several envelopes. Deduplicate by stable IDs only;
// retain every failure and never mutate the persisted transcript.
export function conversationForDisplay(messages) {
  const keyFor = (block) => block.type === 'action_result' && block.status !== 'failed' && block.action_id
    ? `action:${block.action_id}` : block.type === 'interaction' && block.interaction_id ? `interaction:${block.interaction_id}` : null
  const latest = new Map()
  const pendingPreviews = new Set(messages.flatMap((message) => (message.envelope?.blocks || [])
    .filter((block) => block.type === 'interaction' && block.status === 'pending')
    .flatMap((block) => (block.preview || []).map((action) => action.action_id))))
  messages.forEach((message, messageIndex) => message.envelope?.blocks.forEach((block, blockIndex) => {
    const key = keyFor(block)
    if (key) latest.set(key, `${messageIndex}:${blockIndex}`)
  }))
  return messages.map((message, messageIndex) => {
    if (!message.envelope) return message
    const blocks = message.envelope.blocks.filter((block, blockIndex) => {
      if (block.type === 'action_result' && block.status === 'pending_confirmation' && pendingPreviews.has(block.action_id)) return false
      const key = keyFor(block)
      return !key || latest.get(key) === `${messageIndex}:${blockIndex}`
    })
    return { ...message, envelope: { ...message.envelope, blocks } }
  }).filter((message) => message.role !== 'assistant' || message.status !== 'succeeded' || !message.envelope || message.envelope.blocks.length)
}

export function interactionStatusLabel(block, blocks = []) {
  const kind = block.kind === 'confirmation' ? 'Confirmation' : 'Clarification'
  if (block.kind === 'confirmation' && block.status === 'resolved' && block.decision === 'confirm') {
    const ids = new Set((block.preview || []).map((action) => action.action_id))
    const outcomes = blocks.filter((action) => action.type === 'action_result' && ids.has(action.action_id))
    if (outcomes.some((action) => action.status === 'failed')) return 'Approved — execution failed'
    if (ids.size && outcomes.length === ids.size && outcomes.every((action) => action.status === 'succeeded' && !action.undone)) return 'Approved — actions completed'
    return 'Confirmation approved'
  }
  if (block.status === 'resolved') return `${kind} ${block.kind === 'confirmation' ? 'resolved' : 'answered'}`
  return `${kind} ${block.status}`
}

export function visibleAssumptions(assumptions = []) {
  const routineFields = new Set(['title', 'description', 'section', 'due_date', 'due_text', 'due_window_start', 'due_window_end'])
  return assumptions.filter((assumption) => assumption.origin !== 'explicit' && (
    assumption.show_to_user === true ||
    // Older responses lack the flag; retain potentially consequential defaults,
    // but stop automatically narrating ordinary dates and section placement.
    (assumption.show_to_user === undefined && !routineFields.has(assumption.field))
  ))
}
