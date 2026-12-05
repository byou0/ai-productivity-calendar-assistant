import { createCalendarApi } from './calendar.js'

export const baseUrl = (import.meta.env?.VITE_API_URL || '/api').replace(/\/$/, '')
const itemTimezone = () => `timezone=${encodeURIComponent(Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC')}`

async function request(path, { signal, method = 'GET', body, headers = {}, credentials } = {}) {
  let response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      signal, method, credentials,
      headers: { ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...headers },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    const unavailable = new Error('Your workspace is unavailable. Check the connection and try again.')
    unavailable.retryable = true
    throw unavailable
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    const detail = data?.detail
    const error = new Error(Array.isArray(detail)
      ? detail.map((entry) => entry.msg).join('. ')
      : typeof detail === 'string' ? detail : detail?.message || `The request could not be completed (${response.status}).`)
    error.status = response.status
    error.code = detail?.code
    error.retryable = detail?.retryable ?? response.status >= 500
    error.retryAfter = response.headers.get('Retry-After')
    throw error
  }
  return response.status === 204 ? null : response.json()
}

export const calendarApi = createCalendarApi(request)

export const api = {
  notifications: (offset = 0, signal) => request(`/notifications?offset=${offset}&limit=30`, { signal }),
  notificationRead: (id, read) => request(`/notifications/${id}/read`, { method: 'PATCH', body: { read } }),
  notificationTarget: (id) => request(`/notifications/${id}/target`),
  notificationRules: (offset = 0, signal) => request(`/notifications/rules?offset=${offset}`, { signal }),
  sourceNotificationRules: (kind, id, calendarId, signal) => request(`/notifications/rules?source_kind=${encodeURIComponent(kind)}&source_id=${encodeURIComponent(id)}${calendarId ? `&calendar_id=${encodeURIComponent(calendarId)}` : ''}`, { signal }),
  saveNotificationRule: (id, body) => request(`/notifications/rules/${id}`, { method: 'PATCH', body }),
  createNotificationRule: (body) => request('/notifications/rules', { method: 'POST', body }),
  claimBrowserNotifications: (body, signal) => request('/notifications/browser-claims', { method: 'POST', body, signal }),
  cleared: (query, type, offset, signal) => request(`/items/cleared?${itemTimezone()}&query=${encodeURIComponent(query || '')}&offset=${offset}&limit=50${type && type !== 'all' ? `&type=${encodeURIComponent(type)}` : ''}`, { signal }),
  taskCompletions: (id, offset = 0, signal) => request(`/items/${id}/recurrence/completions?limit=20&offset=${offset}`, { signal }),
  routines: (signal) => request('/routines', { signal }),
  routine: (id, signal) => request(`/routines/${id}`, { signal }),
  createRoutine: (body) => request('/routines', { method: 'POST', body }),
  updateRoutine: (id, body) => request(`/routines/${id}`, { method: 'PATCH', body }),
  deleteRoutine: (id, revision) => request(`/routines/${id}?expected_revision=${encodeURIComponent(revision)}`, { method: 'DELETE' }),
  routineHistory: (id, start, end, signal) => request(`/routines/${id}/history?start=${start}&end=${end}`, { signal }),
  markRoutine: (id, body) => request(`/routines/${id}/occurrences`, { method: 'POST', body }),
  editRoutineMark: (id, markId, body) => request(`/routines/${id}/marks/${markId}`, { method: 'PATCH', body }),
  deleteRoutineMark: (id, markId, stamp) => request(`/routines/${id}/marks/${markId}?expected_marked_at=${encodeURIComponent(stamp)}`, { method: 'DELETE' }),
  taskRecurrence: (id) => request(`/items/${id}/recurrence`),
  setTaskRecurrence: (id, body) => request(`/items/${id}/recurrence`, { method: 'PUT', body }),
  markTask: (id, body) => request(`/items/${id}/recurrence/occurrences`, { method: 'POST', body }),
  extractScreenshot: (body, signal) => request(`/screenshot-import/extract?${itemTimezone()}`, { method: 'POST', body, signal }),
  reviewScreenshotBatch: (body, timezone) => request(`/screenshot-import/batches?timezone=${encodeURIComponent(timezone)}`, { method: 'POST', body, credentials: 'include', headers: { 'X-Dehaze-Calendar': '1' } }),
  respondScreenshotBatch: (id, body) => request(`/screenshot-import/batches/${id}/respond`, { method: 'POST', body, credentials: 'include', headers: { 'X-Dehaze-Calendar': '1' } }),
  retryScreenshotBatch: (id, turnId, body) => request(`/screenshot-import/batches/${id}/turns/${turnId}/retry`, { method: 'POST', body, credentials: 'include', headers: { 'X-Dehaze-Calendar': '1' } }),
  importTask: (body, timezone) => request(`/screenshot-import/tasks?timezone=${encodeURIComponent(timezone)}`, { method: 'POST', body }),
  conversations: (signal) => request('/chat/conversations', { signal }),
  createConversation: (id, isTemporary = false) => request('/chat/conversations', { method: 'POST', body: { client_conversation_id: id, is_temporary: isTemporary } }),
  promoteConversation: (id) => request(`/chat/conversations/${id}/promote`, { method: 'POST' }),
  editMessage: (id, messageId, body) => request(`/chat/conversations/${id}/messages/${messageId}/edit`, { method: 'POST', body, headers: { 'X-Dehaze-Calendar': '1' } }),
  undoAction: (id, actionId, requestId) => request(`/chat/conversations/${id}/actions/${actionId}/undo`, { method: 'POST', body: { request_id: requestId }, headers: { 'X-Dehaze-Calendar': '1' } }),
  undoTurn: (id, turnId, requestId) => request(`/chat/conversations/${id}/turns/${turnId}/undo`, { method: 'POST', body: { request_id: requestId } }),
  conversation: (id, signal) => request(`/chat/conversations/${id}`, { signal }),
  deleteConversation: (id) => request(`/chat/conversations/${id}`, { method: 'DELETE' }),
  sendMessage: (id, body) => request(`/chat/conversations/${id}/messages`, { method: 'POST', body, headers: { 'X-Dehaze-Calendar': '1' } }),
  retryTurn: (id, turnId, retryId) => request(`/chat/conversations/${id}/turns/${turnId}/retry`, { method: 'POST', body: { retry_request_id: retryId }, headers: { 'X-Dehaze-Calendar': '1' } }),
  items: (archived = false, signal) => request(`/items?archived=${archived}&${itemTimezone()}`, { signal }),
  item: (id) => request(`/items/${id}?${itemTimezone()}`),
  createItem: (body) => request(`/items?${itemTimezone()}`, { method: 'POST', body }),
  updateItem: (id, body) => request(`/items/${id}?${itemTimezone()}`, { method: 'PATCH', body }),
  deleteItem: (id, revision) => request(`/items/${id}${revision ? `?expected_revision=${encodeURIComponent(revision)}` : ''}`, { method: 'DELETE' }),
  capture: (text) => request('/captures', { method: 'POST', body: { text } }),
  getCapture: (id, signal) => request(`/captures/${id}`, { signal }),
  reminders: (id, signal) => request(`/items/${id}/reminders`, { signal }),
  createReminder: (id, body) => request(`/items/${id}/reminders`, { method: 'POST', body }),
  updateReminder: (id, body) => request(`/reminders/${id}`, { method: 'PATCH', body }),
  deleteReminder: (id, revision) => request(`/reminders/${id}${revision ? `?expected_revision=${encodeURIComponent(revision)}` : ''}`, { method: 'DELETE' }),
}
