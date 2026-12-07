import { browserZone, localCandidates, timedEndpoint, validDate, eventPayload } from './calendar.js'
import { localDateKey } from './dates.js'

export function suggestionDraft(suggestion) {
  const mismatch = !suggestion.all_day && suggestion.timezone && suggestion.timezone !== browserZone()
  const warnings = [...suggestion.warnings]
  for (const field of suggestion.inferred_fields || []) warnings.push(`Inferred ${field}; check this value before saving.`)
  if (mismatch) warnings.push(`Source timezone: ${suggestion.timezone}. Enter converted times in ${browserZone()} before saving; original times remain in the source excerpt.`)
  const wall = (date, time) => date && time && !mismatch ? `${date}T${time}` : ''
  const row = {
    id: crypto.randomUUID(), suggestion, warnings, status: 'draft', error: '', pending: null,
    title: suggestion.title, description: suggestion.description || '',
    dueDate: suggestion.due_date || '', dueTime: mismatch ? '' : suggestion.due_time || '',
    dueOccurrence: 'earlier', kind: suggestion.kind, recurrence: suggestion.recurrence || null,
    calendarId: '',
    includeReminder: Boolean(suggestion.reminder), reminderDate: suggestion.reminder?.remind_date || (suggestion.reminder?.remind_at ? localDateKey(new Date(suggestion.reminder.remind_at)) : ''),
    reminderTime: suggestion.reminder?.remind_at ? new Date(suggestion.reminder.remind_at).toTimeString().slice(0, 5) : '', reminderOccurrence: 'earlier',
    eventForm: {
      title: suggestion.title, description: suggestion.description || '', location: suggestion.location || '',
      allDay: suggestion.all_day, start: suggestion.all_day ? suggestion.start_date || '' : wall(suggestion.start_date, suggestion.start_time),
      end: suggestion.all_day ? suggestion.end_date || '' : wall(suggestion.end_date, suggestion.end_time),
      dateStart: suggestion.start_date || '', dateEnd: suggestion.end_date || suggestion.start_date || '',
      startOccurrence: 'earlier', endOccurrence: 'earlier',
    },
  }
  return { ...row, selected: !draftIssue(row) }
}

function sourceDescription(row) {
  const source = row.suggestion
  const details = [row.description]
  if (source.start_date || source.start_time || source.end_date || source.end_time) details.push(`Scheduled window (not a blocked calendar event): ${row.eventForm.start || `${source.start_date || '?'} ${source.start_time || '?'}`} – ${row.eventForm.end || `${source.end_date || source.start_date || '?'} ${source.end_time || '?'}`} ${row.eventForm.start ? browserZone() : source.timezone || 'timezone unspecified'}`)
  if (source.location) details.push(`Location: ${source.location}`)
  return details.filter(Boolean).join('\n\n') || null
}

export function taskPayload(row) {
  if (!row.title.trim()) throw new Error('Enter a task title.')
  if (row.dueDate && !validDate(row.dueDate)) throw new Error('Enter a valid due date.')
  if (row.dueTime && !row.dueDate) throw new Error('A deadline time also needs a date.')
  const payload = { type: 'task', title: row.title.trim(), description: sourceDescription(row) }
  if (row.recurrence) payload.recurrence_schedule = row.recurrence
  if (row.dueTime) {
    const wall = `${row.dueDate}T${row.dueTime}`
    if (!localCandidates(wall).length) throw new Error('Choose a valid deadline time; this time may not exist because clocks change.')
    payload.due_at = timedEndpoint(wall, row.dueOccurrence).date_time
  } else if (row.dueDate) payload.due_date = row.dueDate
  return payload
}

export function creationProposal(row) {
  if (!row.title.trim()) throw new Error('Enter a title.')
  if (row.kind === 'event' && !row.eventForm.allDay && !row.eventForm.start && !row.eventForm.end) {
    throw new Error('No time specified — choose All day or enter a start and end time. Check the date too if it is missing.')
  }
  if (row.kind !== 'note' && row.suggestion.needs_clarification && !row.recurrence) throw new Error('Complete the missing recurrence schedule before reviewing this item.')
  const common = { action_key: row.id.replaceAll('-', '_'), scope: 'broad', assumptions: (row.suggestion.inferred_fields || []).map((field) => ({ field, origin: 'inferred', explanation: `Review inferred ${field}.`, show_to_user: true })) }
  const proposal = { item: null, routine: null, reminder: null, event: null, source_text: row.suggestion.source_text || '', scheduled_window: null }
  if (['task', 'scheduled_routine'].includes(row.kind) && row.eventForm.start && row.eventForm.end) {
    const event = eventPayload({ ...row.eventForm, title: row.title }, null)
    proposal.scheduled_window = { start: event.start, end: event.end }
  }
  if (row.kind === 'task') return { ...proposal, operation: 'create_item', item: { ...common, item: taskPayload(row), section_origin: 'default' } }
  if (row.kind === 'note') {
    const description = [sourceDescription(row), row.recurrence && `Source recurrence (reference only): ${JSON.stringify(row.recurrence)}`].filter(Boolean).join('\n\n') || null
    return { ...proposal, operation: 'create_item', item: { ...common, item: { type: 'note', title: row.title.trim(), description }, section_origin: 'default' } }
  }
  if (row.kind === 'scheduled_routine' || row.kind === 'passive_routine') {
    if (row.kind === 'scheduled_routine' && !row.recurrence) throw new Error('Set the routine schedule before reviewing.')
    return { ...proposal, operation: 'create_routine', routine: { ...common, routine: { title: row.title.trim(), description: sourceDescription(row), schedule: row.kind === 'passive_routine' ? null : row.recurrence } } }
  }
  if (row.recurrence) throw new Error('Recurring Calendar series are not supported here. Preserve the recurrence and review an alternative classification; no single event was saved.')
  return { ...proposal, operation: 'create_calendar_event', event: { ...common, calendar_id: row.calendarId || null, event: eventPayload({ ...row.eventForm, title: row.title, description: row.description }, null) } }
}

export function creationProposals(row) {
  const parent = creationProposal(row)
  if (!row.includeReminder) return [parent]
  if (!['task', 'note'].includes(row.kind)) throw new Error('Attached reminders need a task or note. Routine and event notification delivery is not available in PostgreSQL yet.')
  if (!validDate(row.reminderDate)) throw new Error('Choose an exact reminder date, or exclude the reminder.')
  const remindAt = row.reminderTime ? timedEndpoint(`${row.reminderDate}T${row.reminderTime}`, row.reminderOccurrence).date_time : null
  return [parent, { operation: 'create_reminder', source_text: row.suggestion.source_text || '', reminder: {
    action_key: `${parent.item.action_key}_reminder`, scope: 'broad', assumptions: [], item_id: null, item_action_key: parent.item.action_key,
    reminder: { remind_date: remindAt ? null : row.reminderDate, remind_at: remindAt, timezone: remindAt ? browserZone() : row.suggestion.reminder?.timezone || browserZone(), remind_text: row.suggestion.reminder?.remind_text || null },
  } }]
}

export function draftIssue(row) {
  try { creationProposals(row); return '' }
  catch (error) { return error.message }
}

export function allDayForm(row, allDay) {
  const form = row.eventForm
  if (allDay) return { ...form, allDay: true, timedStart: form.start, timedEnd: form.end,
    start: form.start?.slice(0, 10) || form.dateStart || row.suggestion.start_date || '',
    end: form.end?.slice(0, 10) || form.dateEnd || row.suggestion.end_date || row.suggestion.start_date || '' }
  return { ...form, allDay: false, dateStart: form.start, dateEnd: form.end,
    start: form.timedStart || '', end: form.timedEnd || '' }
}

export function restoreDraft(row) {
  const restored = { ...row, kind: row.kind || row.suggestion.kind }
  return { ...restored, selected: row.selected ?? (row.status === 'draft' && !row.pending && !draftIssue(restored)) }
}

// Called only after the server has cancelled review or resolved a terminal failure.
export function releaseDraft(row) {
  return { ...row, status: 'draft', selected: true, outcomes: [], actionPreview: [],
    parentActionId: null, reviewConversationId: null, reviewError: '' }
}

// Keep authoritative action outcomes across response/retry/Undo turns and reloads.
export function mergeBatch(previous, next) {
  if (!next) return null
  const blocks = next.result?.assistant_message?.envelope?.blocks || []
  const previews = new Map([...(previous?.preview || []), ...(next.preview || []),
    ...blocks.filter((block) => block.type === 'interaction').flatMap((block) => block.preview || [])]
    .map((action) => [action.action_id, action]))
  return { ...next, preview: [...previews.values()], outcomes: {
    ...previous?.outcomes, ...next.outcomes,
    ...Object.fromEntries(blocks.filter((block) => block.type === 'action_result').map((block) => [block.action_id, block])),
  } }
}

export function projectRows(rows, batch) {
  const state = mergeBatch(null, batch)
  const previews = state?.preview || []
  const invalid = (state?.result?.assistant_message?.envelope?.blocks || [])
    .filter((block) => block.type === 'interaction').flatMap((block) => block.invalid_items || [])
  return rows.map((row) => {
    const key = row.id.replaceAll('-', '_')
    const actions = previews.filter((action) => action.arguments?.action_key === key || action.arguments?.item_action_key === key)
    const outcomes = actions.length ? actions.map((action) => state.outcomes[action.action_id]).filter(Boolean) : row.outcomes || []
    const parent = actions.find((action) => action.arguments?.action_key === key)
    const parentActionId = parent?.action_id || row.parentActionId
    const outcome = outcomes.find((block) => block.action_id === parentActionId)
    const rejected = invalid.find((entry) => entry.action_key === key)
    const status = outcome?.undone ? 'draft' : outcome?.status === 'succeeded' ? 'saved'
      : outcome?.status === 'cancelled' ? 'skipped' : outcome?.status === 'failed' ? 'failed'
        : outcome?.status === 'processing' ? 'processing' : row.status
    return { ...row, status, selected: status === 'saved' || status === 'skipped' ? false : row.selected,
      outcomes, parentActionId,
      actionPreview: actions.length ? actions : row.actionPreview,
      reviewConversationId: actions.length ? state.request?.conversation_id : row.reviewConversationId,
      reviewError: rejected?.errors.map((entry) => entry.reason).join(' ') || '' }
  })
}

export function screenshotSummary(row, clock = '12h') {
  const date = (value) => value ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(`${value.slice(0, 10)}T12:00:00`)) : ''
  const time = (value) => {
    const wall = value.includes('T') ? value.slice(11, 16) : value
    if (clock === '24h' || !/^\d{2}:\d{2}$/.test(wall)) return wall
    const hour = Number(wall.slice(0, 2))
    return `${hour % 12 || 12}:${wall.slice(3)} ${hour < 12 ? 'AM' : 'PM'}`
  }
  const start = row.eventForm?.start, end = row.eventForm?.end
  try {
    if (row.kind === 'event' && !row.eventForm.allDay && !start && !end) {
      const day = row.eventForm.dateStart || row.suggestion.start_date
      return day ? `${date(day)} · Time needed` : 'Date and time needed'
    }
    if (row.kind === 'event' || start) {
      if (!start) return 'Date and time needed'
      const sameDay = start.slice(0, 10) === end?.slice(0, 10)
      if (row.eventForm.allDay) return `${date(start)}${end && !sameDay ? ` – ${date(end)}` : ''} · All day`
      return `${date(start)} · ${time(start) || 'Start time needed'}${end ? `–${sameDay ? '' : `${date(end)} `}${time(end)}` : ' · End time needed'}`
    }
    if (row.dueDate) return `Due ${date(row.dueDate)}${row.dueTime ? ` · ${time(row.dueTime)}` : ''}`
    return row.recurrence ? `${row.recurrence.frequency} · From ${date(row.recurrence.start_date)}` : row.kind === 'passive_routine' ? 'Track whenever completed' : 'No scheduled date'
  } catch { return 'Check the date and time' }
}
