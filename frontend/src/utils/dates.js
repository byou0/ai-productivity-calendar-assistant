export const sections = {
  inbox: 'Thought Inbox', in_focus: 'In Focus', on_horizon: 'On the Horizon', cleared: 'Cleared',
}

// Calendar dates stay local dates, rather than becoming UTC midnight instants.
export function localDateKey(date = new Date()) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

export function shiftDate(key, amount) {
  const date = new Date(`${key}T12:00:00`)
  date.setDate(date.getDate() + amount)
  return localDateKey(date)
}

export function displayDate(key, options = { month: 'short', day: 'numeric' }) {
  return new Date(`${key}T12:00:00`).toLocaleDateString(undefined, options)
}

export function displayTime(value) {
  return new Date(value).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
}

export function scheduleLabel(item, prefix = 'due') {
  if (item[`${prefix}_at`]) {
    const date = new Date(item[`${prefix}_at`])
    return `${displayDate(localDateKey(date))} · ${displayTime(date)}`
  }
  if (item[`${prefix}_date`]) return displayDate(item[`${prefix}_date`])
  if (item[`${prefix}_window_start`]) {
    return item[`${prefix}_text`] || `${displayDate(item[`${prefix}_window_start`])} – ${displayDate(item[`${prefix}_window_end`])}`
  }
  return item[`${prefix}_text`] || ''
}

export function toLocalInput(instant) {
  if (!instant) return ''
  const date = new Date(instant)
  const seconds = String(date.getSeconds()).padStart(2, '0')
  const milliseconds = date.getMilliseconds() ? `.${String(date.getMilliseconds()).padStart(3, '0')}` : ''
  return `${localDateKey(date)}T${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}:${seconds}${milliseconds}`
}

export function scheduleForm(item = {}, prefix = 'due') {
  return {
    mode: item[`${prefix}_at`] ? 'exact' : item[`${prefix}_date`] ? 'date'
      : item[`${prefix}_window_start`] ? 'window' : item[`${prefix}_text`] ? 'text' : 'none',
    date: item[`${prefix}_date`] || '',
    instant: toLocalInput(item[`${prefix}_at`]),
    start: item[`${prefix}_window_start`] || '', end: item[`${prefix}_window_end`] || '',
    text: item[`${prefix}_text`] || '',
  }
}

export function schedulePayload(form, prefix = 'due') {
  const payload = {
    [`${prefix}_date`]: null, [`${prefix}_at`]: null,
    [`${prefix}_window_start`]: null, [`${prefix}_window_end`]: null,
    [`${prefix}_text`]: form.text.trim() || null,
  }
  if (form.mode === 'date') {
    if (!form.date) throw new Error('Choose a date.')
    payload[`${prefix}_date`] = form.date
  }
  if (form.mode === 'exact') {
    const instant = new Date(form.instant)
    if (!form.instant || Number.isNaN(instant.getTime())) throw new Error('Choose a valid date and time.')
    if (toLocalInput(instant).slice(0, 16) !== form.instant.slice(0, 16)) {
      throw new Error('That local time does not exist because the clocks change. Choose another time.')
    }
    payload[`${prefix}_at`] = instant.toISOString()
  }
  if (form.mode === 'window') {
    if (!form.start || !form.end || form.end < form.start) throw new Error('Choose a valid start and end date.')
    payload[`${prefix}_window_start`] = form.start
    payload[`${prefix}_window_end`] = form.end
  }
  if (form.mode === 'none') payload[`${prefix}_text`] = null
  if (form.mode === 'text' && !payload[`${prefix}_text`]) throw new Error('Describe the timeframe, or choose no deadline.')
  return payload
}

export function dayDeadlines(items, day) {
  const open = items.filter((item) => !item.archived_at && !item.completed_at)
  return {
    dateOnly: open.filter((item) => item.due_date === day),
    timed: open.filter((item) => item.due_at && localDateKey(new Date(item.due_at)) === day)
      .sort((a, b) => new Date(a.due_at) - new Date(b.due_at)),
  }
}
