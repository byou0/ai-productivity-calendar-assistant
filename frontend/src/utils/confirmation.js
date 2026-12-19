// A single projection drives the preview, approval label and submitted choices.
export function confirmationEventTime(event) {
  if (!event?.start || !event?.end) return 'Time unavailable — refresh this proposal'
  const start=event.start || {}, end=event.end || {}
  if (start.date) return null // Keep the existing date-only, exclusive-end formatter.
  const zone=start.timezone || start.timeZone || Intl.DateTimeFormat().resolvedOptions().timeZone
  let format
  try { format=new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short',timeZone:zone}) }
  catch { return 'Time unavailable — refresh this proposal' }
  const first = new Date(start.date_time || start.dateTime), last = new Date(end.date_time || end.dateTime)
  if (Number.isNaN(+first) || Number.isNaN(+last)) return 'Time unavailable — refresh this proposal'
  return `${format.format(first)} – ${format.format(last)} · ${zone}`
}

export function actionLabel(operation) {
  return { create_item: 'Save item', update_item: 'Update item', create_routine: 'Create routine', update_routine: 'Update routine',
    create_reminder: 'Save reminder', update_reminder: 'Update reminder', delete_reminder: 'Delete reminder',
    create_calendar_event: 'Create event', update_calendar_event: 'Update event', delete_calendar_event: 'Delete event' }[operation] || operation.replaceAll('_', ' ')
}

export function calendarReview(action) {
  if (!action.operation?.endsWith('calendar_event')) return null
  const args = action.arguments || {}, before = args._before
  const changes = Object.fromEntries((args.changes || []).map(({ field, value }) => [field, value]))
  const after = args.event || (before && { ...before, ...changes })
  return { before, after, destination: args._calendar_name || before?.calendar_name || args.calendar_id || 'Preferred calendar',
    changes: Object.entries(changes).filter(([field]) => !['start', 'end'].includes(field)) }
}

export function confirmationReview(preview = [], choices = {}, compact = false) {
  const excluded = new Set(preview.filter((action) => action.creation_batch && !compact && choices[action.action_id]?.included === false).map((action) => action.arguments?.action_key).filter(Boolean))
  const rows = preview.map((action) => {
    const choice = compact ? {} : choices[action.action_id] || {}
    const included = !action.creation_batch || choice.included !== false && !excluded.has(action.arguments?.item_action_key)
    const title = choice.title ?? action.title
    const args = { ...action.arguments }
    const field = { create_item: 'item', create_routine: 'routine', create_calendar_event: 'event' }[action.operation]
    if (field && args[field]) args[field] = { ...args[field], title }
    return { ...action, title, arguments: args, included }
  })
  const selected = rows.filter((action) => action.included)
  const noun = selected.every((action) => action.operation === 'create_item' && action.arguments?.item?.type === 'task') ? 'task'
    : selected.every((action) => action.operation === 'create_item' && action.arguments?.item?.type === 'note') ? 'note'
      : selected.every((action) => action.operation === 'create_calendar_event') ? 'event' : null
  return { rows, selected, valid: selected.length > 0 && selected.every((action) => action.operation === 'create_reminder' || !action.creation_batch || Boolean(action.title?.trim())),
    label: selected.length === 1 && selected[0].operation === 'update_calendar_event' ? 'Update event'
      : selected.length === 1 && selected[0].operation === 'delete_calendar_event' ? 'Delete event'
        : noun ? `Save ${selected.length} ${noun}${selected.length === 1 ? '' : 's'}` : `Confirm ${selected.length} action${selected.length === 1 ? '' : 's'}`,
    choices: rows.filter((action) => action.creation_batch).map((action) => ({ action_id: action.action_id, included: action.included, title: compact || !action.included ? null : choices[action.action_id]?.title ?? null })) }
}
