// Local release build: same public configuration checks as Vercel, no deployment.
import process from 'node:process'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'
import { loadEnv } from 'vite'
import { validateVercelEnvironment } from '../deployment-config.js'

const root = fileURLToPath(new URL('..', import.meta.url))
try {
  validateVercelEnvironment(loadEnv('production', root, 'VITE_'))
} catch (error) {
  // The shared validator emits variable names/static instructions, never values.
  console.error('Release build blocked: ' + error.message)
  process.exit(1)
}
console.log('Public frontend configuration validated. Building the release artifact; no deployment is performed.')
const result = spawnSync(process.execPath, [resolve(root, 'node_modules/vite/bin/vite.js'), 'build'], {
  cwd: root, env: { ...process.env, VERCEL: '1' }, stdio: 'inherit',
})
if (result.error) {
  console.error('Release build could not start. Verify the local Node installation and dependencies.')
  process.exit(1)
}
process.exit(result.status ?? 1)
