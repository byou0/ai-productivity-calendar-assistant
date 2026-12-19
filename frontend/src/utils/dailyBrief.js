import { shiftDate } from './dates.js'
import { organizationZone } from '../settings/state.js'

// Recurrence owns the deadline. Never fall back to an obsolete parent date.
export function occurrenceDeadline(item) {
  if (!item.recurrence?.schedule) return item
  const target = item.recurrence.outstanding || item.recurrence.completion_target || item.recurrence.next_occurrence
  return { ...item, due_date: target && !target.scheduled_at ? target.occurrence_date : null,
    due_at: target?.scheduled_at || null, due_window_start: null, due_window_end: null, due_text: null }
}

export function dateInZone(value, timezone) {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(value)
  const fields = Object.fromEntries(parts.map(part => [part.type, part.value]))
  return `${fields.year}-${fields.month}-${fields.day}`
}

export function dailyBrief(items, now = new Date(), timezone = organizationZone()) {
  const today = dateInZone(now, timezone), end = shiftDate(today, 7)
  let overdue = 0, dueToday = 0, upcoming = 0
  for (const item of new Map(items.map(item => [item.id, item])).values()) {
    if (item.type !== 'task' || item.archived_at || item.completed_at || item.section === 'cleared') continue
    const effective = occurrenceDeadline(item)
    const instant = effective.due_at ? new Date(effective.due_at) : null
    if (instant && Number.isNaN(+instant)) continue
    const date = instant ? dateInZone(instant, timezone) : effective.due_date
    if (!date) continue // A flexible window is not an invented exact deadline.
    if (date < today || instant && instant < now) overdue += 1
    else if (date === today) dueToday += 1
    else if (date <= end) upcoming += 1
  }
  return { today, timezone, overdue, dueToday, upcoming }
}
