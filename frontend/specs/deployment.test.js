import assert from 'node:assert/strict'
import { test } from 'node:test'
import { validateVercelEnvironment } from '../deployment-config.js'

const valid = { VITE_API_URL: 'https://api.example.com', VITE_AUTH_MODE: 'supabase',
  VITE_SUPABASE_URL: 'https://project.supabase.co', VITE_SUPABASE_PUBLISHABLE_KEY: 'sb_publishable_synthetic' }
test('Vercel accepts independent public API and authentication configuration', () => {
  assert.doesNotThrow(() => validateVercelEnvironment(valid))
})
test('Vercel rejects missing, relative and loopback API endpoints', () => {
  for (const url of [undefined, '', '/other', 'http://api.example.com', 'https://localhost', 'https://127.0.0.1', 'https://[::1]', 'https://user:password@api.example.com']) {
    assert.throws(() => validateVercelEnvironment({ ...valid, VITE_API_URL: url }))
  }
})

test('services frontend uses public same-origin ingress rather than a runtime binding', () => {
  assert.doesNotThrow(() => validateVercelEnvironment({ ...valid, VITE_API_URL: '/api' }))
})
test('Vercel rejects local auth, privileged keys and undocumented exposed variables', () => {
  for (const change of [{ VITE_AUTH_MODE: 'sqlite' }, { VITE_SUPABASE_URL: 'http://localhost:54321' },
    { VITE_SUPABASE_PUBLISHABLE_KEY: 'sb_secret_test' }, { VITE_OPENAI_API_KEY: 'synthetic' }]) {
    assert.throws(() => validateVercelEnvironment({ ...valid, ...change }))
  }
})
