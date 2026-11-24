import { agendaRange } from '../utils/calendar.js'

// Calendar requests use the same transport/error handling as the rest of the app.
export function createCalendarApi(request) {
  const call = (path, options = {}) => request(`/calendar${path}`, { ...options, credentials: 'include',
    headers: { ...(options.method ? { 'X-Dehaze-Calendar': '1' } : {}), ...options.headers } })
  const account = (id) => `/accounts/${encodeURIComponent(id)}`
  const query = (values) => `?${new URLSearchParams(Object.entries(values).filter(([, value]) => value != null))}`
  const events = (id, calendarId, eventId) => `${account(id)}/events${eventId ? `/${encodeURIComponent(eventId)}` : ''}${query({ calendar_id: calendarId })}`
  return {
    config: (signal) => call('/config', { signal }),
    status: (id, signal) => call(`${account(id)}/connection`, { signal }),
    connect: (id) => call(`${account(id)}/connect`, { method: 'POST' }),
    disconnect: (id) => call(`${account(id)}/connection`, { method: 'DELETE' }),
    calendars: (id, pageToken, signal) => call(`${account(id)}/calendars${query({ page_size: 100, page_token: pageToken })}`, { signal }),
    select: (id, calendarId) => call(`${account(id)}/preferred-calendar`, { method: 'PUT', body: { calendar_id: calendarId } }),
    events: (id, { calendarId, start, end, pageToken }, signal) => call(`${account(id)}/events${query({
      calendar_id: calendarId, start, end, page_token: pageToken, page_size: 100,
    })}`, { signal }),
    event: (id, calendarId, eventId, signal) => call(events(id, calendarId, eventId), { signal }),
    write: (id, operation) => call(events(id, operation.calendarId, operation.event?.id), {
      method: { create: 'POST', update: 'PATCH', delete: 'DELETE' }[operation.kind],
      body: operation.kind === 'delete' ? undefined : operation.payload,
      headers: { 'Idempotency-Key': operation.key, ...(operation.event ? { 'If-Match': operation.event.etag } : {}) },
    }),
  }
}

export async function loadDayCalendar(api, day, signal) {
  const config = await api.config(signal)
  const status = await api.status(config.account_id, signal)
  const calendarId = status.preferred_calendar_id
  if (!status.connected || !calendarId) return { config, status, events: [], nextPage: null }
  const page = await api.events(config.account_id, { calendarId, ...agendaRange(day, 1) }, signal)
  return { config, status, events: page.events, nextPage: page.next_page_token }
}
