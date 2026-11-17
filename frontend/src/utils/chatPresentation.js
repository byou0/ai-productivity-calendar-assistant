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

export function visibleAssumptions(assumptions = []) {
  const routineFields = new Set(['title', 'description', 'section', 'due_date', 'due_text', 'due_window_start', 'due_window_end'])
  return assumptions.filter((assumption) => assumption.origin !== 'explicit' && (
    assumption.show_to_user === true ||
    // Older responses lack the flag; retain potentially consequential defaults,
    // but stop automatically narrating ordinary dates and section placement.
    (assumption.show_to_user === undefined && !routineFields.has(assumption.field))
  ))
}
