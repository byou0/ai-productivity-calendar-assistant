import { readAuthConfig } from './src/auth/config.js'

// Public metadata Vercel injects for Vite builds. Keep exact names: a wildcard
// would also admit secrets such as VITE_VERCEL_API_TOKEN.
// https://vercel.com/docs/environment-variables/framework-environment-variables
const vercelMetadata = [
  'VITE_VERCEL_ENV', 'VITE_VERCEL_TARGET_ENV', 'VITE_VERCEL_URL',
  'VITE_VERCEL_BRANCH_URL', 'VITE_VERCEL_PROJECT_PRODUCTION_URL',
  'VITE_VERCEL_DEPLOYMENT_ID', 'VITE_VERCEL_PROJECT_ID',
  'VITE_VERCEL_GIT_PROVIDER', 'VITE_VERCEL_GIT_REPO_SLUG',
  'VITE_VERCEL_GIT_REPO_OWNER', 'VITE_VERCEL_GIT_REPO_ID',
  'VITE_VERCEL_GIT_COMMIT_REF', 'VITE_VERCEL_GIT_COMMIT_SHA',
  'VITE_VERCEL_GIT_PREVIOUS_SHA', 'VITE_VERCEL_GIT_COMMIT_MESSAGE',
  'VITE_VERCEL_GIT_COMMIT_AUTHOR_LOGIN', 'VITE_VERCEL_GIT_COMMIT_AUTHOR_NAME',
  'VITE_VERCEL_GIT_PULL_REQUEST_ID',
  // Public browser analytics/Speed Insights endpoints supplied by Vercel.
  // https://vercel.com/docs/analytics/package#dynamic-configuration
  'VITE_VERCEL_OBSERVABILITY_CLIENT_CONFIG',
]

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
    'VITE_SUPABASE_PUBLISHABLE_KEY', 'VITE_SUPABASE_ANON_KEY',
    // Vite loadEnv creates this when an env file contains NODE_ENV.
    'VITE_USER_NODE_ENV', ...vercelMetadata])
  const unexpected = Object.keys(env).filter((key) => key.startsWith('VITE_') && !allowed.has(key)).sort()
  if (unexpected.length) {
    throw new Error(`Unexpected VITE_ variable(s): ${unexpected.join(', ')}. Only documented public frontend configuration is allowed.`)
  }
}
