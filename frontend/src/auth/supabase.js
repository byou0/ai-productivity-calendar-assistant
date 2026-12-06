import { authConfig } from './config.js'
let client
export async function supabaseClient() {
  if (authConfig.error) throw new Error(authConfig.error)
  const { createClient } = await import('@supabase/supabase-js')
  if (!client) client = createClient(authConfig.url, authConfig.key, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true, flowType: 'pkce',
      storageKey: `dehaze.auth.${new URL(authConfig.url).hostname}` },
  })
  return client
}
