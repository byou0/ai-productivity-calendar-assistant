import { workspaceScope, assertWorkspace } from '../auth/workspace.js'

export function createRequest(baseUrl, { token = async () => null, unauthorized = () => {}, scope = workspaceScope } = {}) {
  return async function request(path, { signal, method = 'GET', body, headers = {}, credentials } = {}) {
    const boundary = scope()
    const bearer = await token()
    assertWorkspace(boundary)
    const requestSignal = signal ? AbortSignal.any([signal, boundary.signal]) : boundary.signal
    const form = typeof FormData !== 'undefined' && body instanceof FormData
    let response
    try {
      response = await fetch(`${baseUrl}${path}`, {
        signal: requestSignal, method, credentials,
        headers: { ...(body === undefined || form ? {} : { 'Content-Type': 'application/json' }), ...headers,
          ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}) },
        body: body === undefined ? undefined : form ? body : JSON.stringify(body),
      })
    } catch (error) {
      assertWorkspace(boundary)
      if (error.name === 'AbortError') throw error
      throw Object.assign(new Error('Your workspace is unavailable. Check the connection and try again.'), { retryable: true })
    }
    assertWorkspace(boundary)
    if (!response.ok) {
      const data = await response.json().catch(() => null)
      assertWorkspace(boundary)
      const detail = data?.detail
      const error = new Error(Array.isArray(detail) ? detail.map((entry) => entry.msg).join('. ')
        : typeof detail === 'string' ? detail : detail?.message || `The request could not be completed (${response.status}).`)
      Object.assign(error, { status: response.status, code: detail?.code, detail,
        retryable: detail?.code === 'repository_not_migrated' ? false : detail?.retryable ?? response.status >= 500,
        retryAfter: response.headers.get('Retry-After') })
      // A Google authorization failure does not invalidate the Supabase session.
      if (response.status === 401 && bearer && !error.code?.startsWith('google_')) unauthorized(bearer)
      throw error
    }
    const data = response.status === 204 ? null : await response.json()
    assertWorkspace(boundary)
    return data
  }
}
