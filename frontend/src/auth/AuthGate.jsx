import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import App from '../App.jsx'
import { authConfig, postgresMode } from './config.js'
import { auth } from './runtime.js'
import { workspaceScope } from './workspace.js'
import './AuthGate.css'

function AuthForm({ message }) {
  const [mode, setMode] = useState('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const sending = useRef(false)
  async function submit(event) {
    event.preventDefault()
    if (sending.current) return
    sending.current = true; setBusy(true); setError(''); setNotice('')
    try {
      const result = await auth.authenticate(mode, email.trim(), password, window.location.origin)
      setPassword('')
      if (result.confirmationRequired) { setMode('login'); setNotice('Check your email to confirm your account, then sign in.') }
    } catch (failure) { setError(failure.message || 'Authentication could not complete. Please try again.') }
    finally { sending.current = false; setBusy(false) }
  }
  return <main className="auth-screen"><section className="auth-panel" aria-labelledby="auth-title">
    <p className="eyebrow">DEHAZE</p><h1 id="auth-title">{mode === 'register' ? 'Create your account' : 'Welcome back'}</h1>
    <p className="page-subtitle">Capture now. Organize later. Revisit when it matters.</p>
    {message && <p className="auth-feedback" role="status">{message}</p>}
    <form onSubmit={submit} aria-busy={busy}>
      <fieldset disabled={busy} className="plain-fieldset">
        <label htmlFor="auth-email">Email<input id="auth-email" type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
        <label htmlFor="auth-password">Password<input id="auth-password" type="password" autoComplete={mode === 'register' ? 'new-password' : 'current-password'} minLength={mode === 'register' ? 6 : undefined} required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
        {error && <p role="alert" className="inline-error">{error}</p>}
        {notice && <p role="status" className="auth-feedback">{notice}</p>}
        <button className="button primary" type="submit">{busy ? 'Please wait?' : mode === 'register' ? 'Create account' : 'Sign in'}</button>
        <button className="text-button" type="button" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError(''); setNotice(''); setPassword('') }}>{mode === 'login' ? 'Create an account' : 'Already have an account? Sign in'}</button>
      </fieldset>
    </form>
  </section></main>
}

export default function AuthGate() {
  const state = useSyncExternalStore(auth.subscribe, auth.getSnapshot, auth.getSnapshot)
  useEffect(() => { if (postgresMode && !authConfig.error) void auth.start() }, [])
  if (!postgresMode) return <App />
  if (authConfig.error) return <main className="auth-screen"><section className="auth-panel"><h1>Authentication setup needed</h1><p role="alert">{authConfig.error}</p></section></main>
  if (state.status === 'loading' || state.status === 'signing_out') return <main className="auth-screen"><p role="status">{state.status === 'signing_out' ? 'Closing your workspace?' : 'Restoring your session?'}</p></main>
  if (state.status === 'error') return <main className="auth-screen"><section className="auth-panel"><h1>Your session is unavailable</h1><p role="alert">{state.error}</p><button className="button secondary" onClick={() => auth.retry()}>Try again</button><button className="text-button" onClick={() => auth.showLogin()}>Sign in instead</button></section></main>
  if (state.status !== 'authenticated') return <AuthForm message={state.error} />
  return <App key={workspaceScope().epoch} account={state.user} onLogout={() => auth.logout()} />
}
