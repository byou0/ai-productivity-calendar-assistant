import { readAuthConfig } from './src/auth/config.js'

function requireRemoteHttps(value, name) {
  let url
  try { url = new URL(value) } catch { throw new Error(`${name} must be an absolute HTTPS URL.`) }
  if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash ||
      ['localhost', '127.0.0.1', '[::1]', '0.0.0.0'].includes(url.hostname) || url.hostname.endsWith('.localhost')) {
    throw new Error(`${name} must be a remote HTTPS URL without credentials, query or fragment.`)
  }
}

export function validateVercelEnvironment(env) {
  // Services share public ingress. This is not an internal binding URL.
  if (env.VITE_API_URL !== '/api') requireRemoteHttps(env.VITE_API_URL, 'VITE_API_URL')
  const auth = readAuthConfig(env)
  if (auth.mode !== 'supabase' || auth.error) {
    throw new Error('Vercel requires Supabase authentication with a public publishable or anon key.')
  }
  requireRemoteHttps(auth.url, 'VITE_SUPABASE_URL')
  const allowed = new Set(['VITE_API_URL', 'VITE_AUTH_MODE', 'VITE_SUPABASE_URL',
    'VITE_SUPABASE_PUBLISHABLE_KEY', 'VITE_SUPABASE_ANON_KEY'])
  if (Object.keys(env).some((key) => key.startsWith('VITE_') && !allowed.has(key))) {
    throw new Error('Unexpected VITE_ variable: only documented public frontend configuration is allowed.')
  }
}
