import { currentPreferences } from '../settings/state.js'
import { workspaceScope } from '../auth/workspace.js'
import { displayDate, displayTime, localDateKey, shiftDate, toLocalInput } from './dates.js'

export const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

export function validDate(value) {
  return /^\d{4}-\d{2}-\d{2}$/.test(value) && Number(value.slice(0, 4)) >= 1 && !Number.isNaN(Date.parse(`${value}T00:00:00Z`))
    && new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) === value
}

export function localCandidates(value) {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,3})?)?$/.test(value)) return []
  if (!validDate(value.slice(0, 10)) || Number(value.slice(11, 13)) > 23 || Number(value.slice(14, 16)) > 59 || Number(value.slice(17, 19) || 0) > 59) return []
  const wall = new Date(`${value}Z`).getTime()
  if (!Number.isFinite(wall)) return []
  const offsets = new Set([-48, -24, 0, 24, 48].map((hours) => new Date(wall + hours * 3600000).getTimezoneOffset()))
  return [...offsets].map((offset) => new Date(wall + offset * 60000))
    .filter((instant) => new Date(`${toLocalInput(instant)}Z`).getTime() === wall)
    .sort((a, b) => a - b)
}

export function timedEndpoint(value, occurrence = 'earlier') {
  const candidates = localCandidates(value)
  if (!candidates.length) throw new Error('Choose a valid local date and time. That time may not exist because the clocks change.')
  const instant = candidates[occurrence === 'later' ? candidates.length - 1 : 0]
  const offset = -instant.getTimezoneOffset()
  const suffix = `${offset < 0 ? '-' : '+'}${String(Math.floor(Math.abs(offset) / 60)).padStart(2, '0')}:${String(Math.abs(offset) % 60).padStart(2, '0')}`
  return { date_time: `${toLocalInput(instant)}${suffix}`, timezone: browserZone() }
}

export function eventForm(event, day = localDateKey()) {
  const input = (instant) => {
    const value = toLocalInput(instant)
    return value.endsWith(':00') ? value.slice(0, 16) : value
  }
  if (event) {
    const occurrence = (instant) => {
      if (!instant) return 'earlier'
      return localCandidates(toLocalInput(instant)).findIndex((candidate) => candidate.getTime() === new Date(instant).getTime()) > 0 ? 'later' : 'earlier'
    }
    return {
    title: event.title || '', description: event.description || '', location: event.location || '',
    allDay: Boolean(event.start.date),
    start: event.start.date || input(event.start.dateTime),
    end: event.end.date ? shiftDate(event.end.date, -1) : input(event.end.dateTime),
    startOccurrence: occurrence(event.start.dateTime), endOccurrence: occurrence(event.end.dateTime),
    }
  }
  const start = new Date(`${day}T09:00:00`)
  if (day === localDateKey()) {
    const current = new Date()
    start.setHours(current.getHours(), Math.ceil((current.getMinutes() + 1) / 30) * 30, 0, 0)
  }
  return { title: '', description: '', location: '', allDay: false,
    start: input(start), end: input(new Date(start.getTime() + currentPreferences().event_duration_minutes * 60000)), startOccurrence: 'earlier', endOccurrence: 'earlier' }
}

export function eventPayload(form, original) {
  if (!form.title.trim()) throw new Error('Enter an event title.')
  let start, end
  if (form.allDay) {
    if (!validDate(form.start) || !validDate(form.end) || form.end < form.start) throw new Error('Choose a valid first and last day.')
    start = { date: form.start }; end = { date: shiftDate(form.end, 1) }
    if (!validDate(end.date)) throw new Error('The last day is outside the supported date range.')
  } else {
    start = timedEndpoint(form.start, form.startOccurrence)
    end = timedEndpoint(form.end, form.endOccurrence)
    if (new Date(end.date_time) <= new Date(start.date_time)) throw new Error('End must be after start.')
  }
  const full = { title: form.title.trim(), description: form.description || null, location: form.location || null, start, end }
  if (!original) return full
  const baseline = eventForm(original)
  const changed = {}
  for (const name of ['title', 'description', 'location']) {
    if (full[name] !== (original[name] || (name === 'title' ? '' : null))) changed[name] = full[name]
  }
  if (form.allDay !== baseline.allDay || form.start !== baseline.start || form.end !== baseline.end
      || form.startOccurrence !== baseline.startOccurrence || form.endOccurrence !== baseline.endOccurrence) {
    changed.start = start; changed.end = end
  }
  return changed
}

export function agendaRange(day, days = 7) {
  if (!validDate(day) || !validDate(shiftDate(day, days))) throw new Error('Choose a valid date.')
  return { start: new Date(`${day}T00:00:00`).toISOString(), end: new Date(`${shiftDate(day, days)}T00:00:00`).toISOString() }
}

export function agendaDays(events, day) {
  return Array.from({ length: 7 }, (_, index) => {
    const date = shiftDate(day, index)
    const start = new Date(`${date}T00:00:00`), end = new Date(`${shiftDate(date, 1)}T00:00:00`)
    const records = events.filter((event) => event.status !== 'cancelled' && (event.start.date
      ? event.start.date <= date && event.end.date > date
      : new Date(event.start.dateTime) < end && new Date(event.end.dateTime) > start))
      .sort((a, b) => Number(Boolean(b.start.date)) - Number(Boolean(a.start.date))
        || new Date(a.start.dateTime || `${a.start.date}T00:00:00`) - new Date(b.start.dateTime || `${b.start.date}T00:00:00`) || a.id.localeCompare(b.id))
    return { date, events: records }
  })
}

export function eventLabel(event) {
  if (event.start.date) {
    const last = shiftDate(event.end.date, -1)
    return `All day · ${displayDate(event.start.date)}${last !== event.start.date ? ` – ${displayDate(last)}` : ''}`
  }
  return `${displayDate(localDateKey(new Date(event.start.dateTime)))} ${displayTime(event.start.dateTime)} – ${displayDate(localDateKey(new Date(event.end.dateTime)))} ${displayTime(event.end.dateTime)}`
}

export function connectionLabel(status) {
  if (!status) return 'Checking Google connection…'
  if (!status.configured) return 'Google Calendar needs backend configuration.'
  if (status.requires_reauthorization) return 'Google authorization expired. Reconnect to continue.'
  return status.connected ? 'Google Calendar connected' : 'Google Calendar is not connected'
}

export function calendarError(error) {
  if (error.status === 412 || error.code === 'stale_event') return 'This event changed in Google Calendar. Reload it and review the latest version before saving again.'
  if (error.status === 401 || error.code === 'calendar_disconnected') return 'Google Calendar is disconnected or authorization expired. Reconnect to continue.'
  if (error.status === 429) return `Google is limiting requests. Retry${error.retryAfter ? ` after ${error.retryAfter} seconds` : ' shortly'}.`
  return error.message || 'The Calendar request could not be completed.'
}

export function shouldRetainOperation(error) {
  return error.retryable || error.status === 429 || error.status === 409 && error.code === 'operation_in_progress' || !error.status || error.status >= 500
}

export function operationStorage(accountId, storage) {
  const scope = workspaceScope()
  if (!storage) { try { storage = window.sessionStorage } catch { storage = {} } }
  const key = `dehaze-calendar-pending:${scope.namespace}${accountId}`
  return {
    load() {
      try {
        const value = JSON.parse(storage.getItem(key) || 'null')
        return value && ['create', 'update', 'delete'].includes(value.kind) && typeof value.key === 'string'
          && typeof value.calendarId === 'string' && value.form && typeof value.form.title === 'string'
          && typeof value.form.start === 'string' && typeof value.form.end === 'string'
          && (value.kind === 'create' || value.event?.id && value.event?.etag) ? value : null
      } catch { return null }
    },
    save(operation) { if (!scope.active()) return; try { storage.setItem(key, JSON.stringify(operation)) } catch { /* In-memory retry remains available. */ } },
    clear() { if (!scope.active()) return; try { storage.removeItem(key) } catch { /* Local storage can be unavailable. */ } },
  }
}
