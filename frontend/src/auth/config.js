// Only public build-time Supabase configuration belongs in this module.
export function readAuthConfig(env = {}) {
  const url = (env.VITE_SUPABASE_URL || '').trim()
  const key = (env.VITE_SUPABASE_PUBLISHABLE_KEY || env.VITE_SUPABASE_ANON_KEY || '').trim()
  const mode = env.VITE_AUTH_MODE || (url || key ? 'supabase' : 'sqlite')
  let error = ''
  if (!['supabase', 'sqlite'].includes(mode)) error = 'VITE_AUTH_MODE must be supabase or sqlite.'
  if (mode === 'supabase') {
    try {
      const parsed = new URL(url)
      if (parsed.protocol !== 'https:' && !(parsed.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(parsed.hostname))) throw Error()
      if (parsed.username || parsed.password || parsed.search || parsed.hash || !key) throw Error()
      let role
      try { role = JSON.parse(atob(key.split('.')[1])).role } catch { /* Publishable keys are opaque. */ }
      if (!key.startsWith('sb_publishable_') && role !== 'anon') error = 'Use a Supabase publishable or anon key. Secret and service-role keys must never be frontend configuration.'
    } catch { error = 'Configure VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY for this frontend.' }
  }
  return { mode, url, key, error }
}
export const authConfig = readAuthConfig(import.meta.env || {})
export const postgresMode = authConfig.mode !== 'sqlite'
export const features = { ocr: true, notifications: true, messageEditing: !postgresMode }
