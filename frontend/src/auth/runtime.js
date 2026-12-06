import { authConfig, postgresMode } from './config.js'
import { createAuthController } from './controller.js'
import { supabaseClient } from './supabase.js'
import { changeWorkspace } from './workspace.js'
let storage
try { storage = globalThis.localStorage } catch { /* Session still works in memory. */ }
export const auth = createAuthController(supabaseClient, {
  onIdentity: changeWorkspace, storage, marker: `dehaze.auth.signed-out.${authConfig.url}`,
})
export const accessToken = () => postgresMode ? auth.token() : Promise.resolve(null)
