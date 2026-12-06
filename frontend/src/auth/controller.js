// Small external session store, independently testable without React or real accounts.
export function createAuthController(getClient, { onIdentity = () => {}, storage, marker = 'dehaze.auth.signed-out' } = {}) {
  let client, subscription, starting, session = null, version = 0, interactive = false, refreshing, memoryBlock = false
  let snapshot = { status: 'loading', user: null, error: '' }
  const listeners = new Set()
  const blocked = () => { try { return memoryBlock || storage?.getItem(marker) === '1' } catch { return memoryBlock } }
  const block = (value) => { memoryBlock = value; try { if (value) storage?.setItem(marker, '1'); else storage?.removeItem(marker) } catch { /* Memory gate still closes. */ } }
  function publish(next, status = next ? 'authenticated' : 'signed_out', error = '') {
    const previous = session?.user?.id
    session = next
    if (previous !== next?.user?.id || snapshot.status === 'loading') onIdentity(next?.user?.id || 'anonymous')
    snapshot = { status, user: next?.user || null, error }
    version += 1
    listeners.forEach((notify) => notify())
  }
  async function start() {
    if (starting) return starting
    starting = (async () => {
      try {
        client = await getClient()
        subscription = client.auth.onAuthStateChange((event, next) => {
          // No awaited auth calls inside the SDK's locked callback.
          if (blocked() && !interactive) { if (snapshot.status === 'loading') publish(null); return }
          if (snapshot.status === 'signing_out') return
          publish(next, next ? 'authenticated' : 'signed_out', !next ? snapshot.error : '')
        }).data.subscription
        const before = version
        const { data, error } = await client.auth.getSession()
        if (before !== version) return
        if (error) throw error
        publish(blocked() ? null : data.session)
      } catch { publish(null, 'error', 'Your session could not be restored. Check the connection and try again.') }
    })()
    return starting
  }
  async function authenticate(kind, email, password, redirectTo) {
    await start()
    if (!client) throw Error('Authentication is not configured.')
    interactive = true
    try {
      const { data, error } = await (kind === 'register'
        ? client.auth.signUp({ email, password, options: { emailRedirectTo: redirectTo } })
        : client.auth.signInWithPassword({ email, password }))
      if (error) throw error
      if (data.session) { block(false); publish(data.session) }
      return { confirmationRequired: !data.session }
    } finally { interactive = false }
  }
  async function logout(reason = '') {
    block(true); publish(null, 'signing_out')
    try {
      const { error } = await client.auth.signOut({ scope: 'local' })
      publish(null, 'signed_out', error ? 'The local workspace is closed. Server sign-out failed; sign in again when the connection is available.' : reason)
    } catch { publish(null, 'signed_out', 'The local workspace is closed. Check the connection before signing in again.') }
  }
  async function token() {
    if (snapshot.status !== 'authenticated') throw Object.assign(Error('Sign in to open your workspace.'), { status: 401, code: 'authentication_required' })
    const owner = session.user.id
    const { data, error } = await client.auth.getSession()
    if (owner !== session?.user?.id || snapshot.status !== 'authenticated') throw new DOMException('Account changed.', 'AbortError')
    if (error || !data.session) { publish(null, 'signed_out', 'Your session expired. Sign in again.'); throw Object.assign(Error('Your session expired.'), { status: 401 }) }
    if (data.session.user.id !== owner) { publish(data.session); throw new DOMException('Account changed.', 'AbortError') }
    let next = data.session
    if (next.expires_at && next.expires_at <= Date.now() / 1000 + 30) {
      if (!refreshing) refreshing = client.auth.refreshSession().finally(() => { refreshing = null })
      const result = await refreshing
      if (owner !== session?.user?.id || snapshot.status !== 'authenticated') throw new DOMException('Account changed.', 'AbortError')
      if (result.error || !result.data.session) { publish(null, 'signed_out', 'Your session expired. Sign in again.'); throw Object.assign(Error('Your session expired.'), { status: 401 }) }
      next = result.data.session
      if (next.user.id !== owner) { publish(next); throw new DOMException('Account changed.', 'AbortError') }
    }
    if (session.access_token !== next.access_token) publish(next)
    return next.access_token
  }
  function rejectToken(sent) {
    if (snapshot.status !== 'authenticated' || session.access_token !== sent) return
    void logout('Your session could not be verified. Sign in again.').catch(() => {})
  }
  return { start, authenticate, logout, token, rejectToken,
    subscribe: (notify) => { listeners.add(notify); return () => listeners.delete(notify) },
    getSnapshot: () => snapshot,
    showLogin: () => { block(true); publish(null, 'signed_out', 'Sign in to restore your workspace.') },
    retry: () => { starting = null; subscription?.unsubscribe(); return start() },
    dispose: () => { subscription?.unsubscribe(); listeners.clear() },
  }
}
