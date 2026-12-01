import { browserZone, localCandidates, timedEndpoint, validDate } from './calendar.js'

export function suggestionDraft(suggestion) {
  const mismatch = suggestion.timezone && suggestion.timezone !== browserZone()
  const warnings = [...suggestion.warnings]
  if (mismatch) warnings.push(`Source timezone: ${suggestion.timezone}. Enter converted times in ${browserZone()} before saving; original times remain in the source excerpt.`)
  const wall = (date, time) => date && time && !mismatch ? `${date}T${time}` : ''
  return {
    id: crypto.randomUUID(), suggestion, warnings, status: 'draft', error: '', pending: null,
    title: suggestion.title, description: suggestion.description || '',
    dueDate: suggestion.due_date || '', dueTime: mismatch ? '' : suggestion.due_time || '',
    dueOccurrence: 'earlier', reviewed: false,
    eventForm: {
      title: suggestion.title, description: suggestion.description || '', location: suggestion.location || '',
      allDay: suggestion.all_day, start: suggestion.all_day ? suggestion.start_date || '' : wall(suggestion.start_date, suggestion.start_time),
      end: suggestion.all_day ? suggestion.end_date || '' : wall(suggestion.end_date, suggestion.end_time),
      startOccurrence: 'earlier', endOccurrence: 'earlier',
    },
  }
}

export function taskPayload(row) {
  if (!row.title.trim()) throw new Error('Enter a task title.')
  if (row.dueDate && !validDate(row.dueDate)) throw new Error('Enter a valid due date.')
  if (row.dueTime && !row.dueDate) throw new Error('A deadline time also needs a date.')
  const payload = { type: 'task', title: row.title.trim(), description: row.description || null }
  if (row.dueTime) {
    const wall = `${row.dueDate}T${row.dueTime}`
    if (!localCandidates(wall).length) throw new Error('Choose a valid deadline time; this time may not exist because clocks change.')
    payload.due_at = timedEndpoint(wall, row.dueOccurrence).date_time
  } else if (row.dueDate) payload.due_date = row.dueDate
  return payload
}
