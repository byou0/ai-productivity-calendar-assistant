// A single projection drives the preview, approval label and submitted choices.
export function confirmationEventTime(event) {
  const start=event.start || {}, end=event.end || {}
  if (start.date) return null // Keep the existing date-only, exclusive-end formatter.
  const zone=start.timezone || start.timeZone || Intl.DateTimeFormat().resolvedOptions().timeZone
  const format=new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short',timeZone:zone})
  return `${format.format(new Date(start.date_time || start.dateTime))} – ${format.format(new Date(end.date_time || end.dateTime))} · ${zone}`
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
    label: noun ? `Save ${selected.length} ${noun}${selected.length === 1 ? '' : 's'}` : `Confirm ${selected.length} action${selected.length === 1 ? '' : 's'}`,
    choices: rows.filter((action) => action.creation_batch).map((action) => ({ action_id: action.action_id, included: action.included, title: compact ? null : choices[action.action_id]?.title ?? null })) }
}
