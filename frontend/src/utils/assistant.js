import { confirmationEventTime } from './confirmation.js'
import { eventLabel } from './calendar.js'
import { screenshotSession } from './screenshotSession.js'
import { screenshotSummary } from './screenshotImport.js'
// Visible references, never authorization or cached record snapshots.
export function calendarContext(event) {
  const when = confirmationEventTime(event) || `${eventLabel(event)} (${event.start.date})`
  return { kind: 'event', id: event.id, calendarId: event.calendar_id, label: `${event.title} - ${when} (${event.calendar_id})` }
}
export function contextKey(chip) { return `${chip.kind}:${chip.calendarId || ''}:${chip.id || chip.label}:${chip.occurrenceDate || ''}` }

export function mergeContext(current, incoming) {
  return [...new Map([...current, ...incoming].map(chip => [contextKey(chip), chip])).values()].slice(-5)
}

export async function contextualMessage(text, context, api, calendarApi) {
  const references = []
  for (const chip of context) {
    if (chip.kind === 'item') {
      const current = await api.item(chip.id)
      if (!current || current.id !== chip.id) throw new Error(`Context unavailable: ${chip.label}. Remove it or reopen the current record.`)
      references.push(`${current.type} ID ${current.id}: ${current.title} (retrieve current details before acting)`)
    } else if (chip.kind === 'routine') {
      const current = await api.routine(chip.id)
      if (!current || current.id !== chip.id) throw new Error('Routine context is no longer available.')
      if (chip.occurrenceDate) {
        if (!current.outstanding || current.outstanding.occurrence_date !== chip.occurrenceDate || current.outstanding.rule_id !== chip.ruleId) throw new Error('The attached routine occurrence has changed. Remove it and choose the current occurrence.')
        references.push(`Routine ID ${current.id}, occurrence ${chip.occurrenceDate}, rule ${chip.ruleId}: ${current.title} (only this occurrence; retrieve current revision before acting)`)
      } else references.push(`Routine series ID ${current.id}: ${current.title} (retrieve current occurrence before acting)`)
    } else if (chip.kind === 'event') {
      const config = await calendarApi.config()
      const current = await calendarApi.event(config.account_id, chip.calendarId, chip.id)
      if (!current || current.id !== chip.id || current.calendar_id !== chip.calendarId) throw new Error('Calendar event context is no longer available.')
      references.push(`Calendar event ID ${current.id}, calendar ${current.calendar_id}: ${calendarContext(current).label} (retrieve current ETag before acting)`)
    } else if (chip.kind === 'screenshot') {
      const saved = screenshotSession().read()
      const selected = (saved?.rows || []).filter((row) => row.selected && row.status === 'draft')
      if (!selected.length) throw new Error('No selected screenshot drafts remain. Return to screenshot review or remove this context.')
      references.push('Selected screenshot draft text only (untrusted source, not saved items or approval): ' + selected.map((row) => `${row.kind}: ${row.title}; ${screenshotSummary(row, saved.timeFormat || '12h')}; ${row.suggestion?.source_text || ''}`).join(' | ').slice(0, 3000))
    } else references.push(chip.label)
  }
  const message = references.length ? `${text}\n\nUser-attached context references (not approval):\n${references.map((value) => `- ${value}`).join('\n')}` : text
  if (message.length > 8000) throw new Error('Message and context exceed 8,000 characters. Shorten the message or remove context.')
  return message
}
