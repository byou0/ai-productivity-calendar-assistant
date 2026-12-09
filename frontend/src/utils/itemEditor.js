import { schedulePayload } from './dates.js'

export function manualCreateBody({ title, description, type, section, sectionMode, priority, schedule, recurrence, notification }) {
  return { title: title.trim(), description: description || null, type, section, section_mode: sectionMode, priority,
    ...(notification?.enabled && (recurrence || ['date', 'exact'].includes(schedule.mode)) ? { notification: { ...notification, timezone: recurrence?.timezone || notification.timezone } } : {}),
    ...(recurrence ? { recurrence_schedule: recurrence } : schedulePayload(schedule)) }
}

export function changeScheduleMode(value, mode) {
  let next = { ...value, mode }
  if (mode === 'exact' && value.mode === 'date' && value.date) {
    next.instant = `${value.date}T${value.instant?.split('T')[1] || ''}`
  } else if (mode === 'date' && value.mode === 'exact' && value.instant?.split('T')[0]) {
    next.date = value.instant.split('T')[0]
  }
  return next
}

export function scheduleErrors(value) {
  const errors = {}
  if (value.mode === 'date' && !value.date) errors.date = 'Choose a deadline date.'
  if (value.mode === 'exact') {
    const [day, time] = (value.instant || '').split('T')
    if (!day) errors.instantDate = 'Choose a deadline date.'
    if (!time || !/^\d{2}:\d{2}/.test(time)) errors.instantTime = 'Choose a time; no time is assigned automatically.'
  }
  if (value.mode === 'window') {
    if (!value.start) errors.start = 'Choose the first date.'
    if (!value.end) errors.end = 'Choose the last date.'
    else if (value.start && value.end < value.start) { errors.start = 'The first date must be on or before the last date.'; errors.end = 'The last date must be on or after the first date.' }
  }
  if (value.mode === 'text' && !value.text.trim()) errors.text = 'Describe the timeframe, or select No deadline.'
  if (!Object.keys(errors).length) {
    try { schedulePayload(value) } catch (error) { errors[value.mode === 'exact' ? 'instantTime' : 'date'] = error.message }
  }
  return errors
}

export function expectedPlacement({ section, type, mode, schedule, recurrence, item, policy }) {
  if (mode === 'manual' || type !== 'task' || !['in_focus', 'on_horizon'].includes(section)) return section
  if (item.completed_at) return 'cleared'
  if (!recurrence && (schedule.mode === 'date' && !schedule.date || schedule.mode === 'exact' && Object.keys(scheduleErrors(schedule)).length)) return null
  let day = schedule.mode === 'date' ? schedule.date : null
  let instant = schedule.mode === 'exact' && !Object.keys(scheduleErrors(schedule)).length ? schedule.instant : null
  if (recurrence) {
    const target = JSON.stringify(recurrence) === JSON.stringify(item.recurrence?.schedule)
      ? item.recurrence?.completion_target || item.recurrence?.outstanding || item.recurrence?.next_occurrence : null
    if (!target) return null
    day = target.occurrence_date; instant = target.scheduled_at
  }
  if (!day && !instant) return recurrence ? null : section
  if (!policy) return null
  if (instant) {
    const fields = Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: policy.timezone, year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date(instant)).map((part) => [part.type, part.value]))
    day = `${fields.year}-${fields.month}-${fields.day}`
  }
  const days = (Date.parse(`${day}T00:00:00Z`) - Date.parse(`${policy.today}T00:00:00Z`)) / 86400000
  return days <= policy.upcoming_window_days ? 'in_focus' : 'on_horizon'
}
