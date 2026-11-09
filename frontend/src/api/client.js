const baseUrl = (import.meta.env.VITE_API_URL || '/api').replace(/\/$/, '')

async function request(path, { signal, method = 'GET', body } = {}) {
  let response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      signal, method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new Error('Your workspace is unavailable. Check the connection and try again.')
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    const detail = data?.detail
    throw new Error(Array.isArray(detail)
      ? detail.map((entry) => entry.msg).join('. ')
      : typeof detail === 'string' ? detail : `The request could not be completed (${response.status}).`)
  }
  return response.status === 204 ? null : response.json()
}

export const api = {
  items: (archived = false, signal) => request(`/items?archived=${archived}`, { signal }),
  createItem: (body) => request('/items', { method: 'POST', body }),
  updateItem: (id, body) => request(`/items/${id}`, { method: 'PATCH', body }),
  deleteItem: (id) => request(`/items/${id}`, { method: 'DELETE' }),
  capture: (text) => request('/captures', { method: 'POST', body: { text } }),
  getCapture: (id, signal) => request(`/captures/${id}`, { signal }),
  reminders: (id, signal) => request(`/items/${id}/reminders`, { signal }),
  createReminder: (id, body) => request(`/items/${id}/reminders`, { method: 'POST', body }),
  updateReminder: (id, body) => request(`/reminders/${id}`, { method: 'PATCH', body }),
  deleteReminder: (id) => request(`/reminders/${id}`, { method: 'DELETE' }),
}
