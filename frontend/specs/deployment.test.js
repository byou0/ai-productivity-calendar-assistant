import assert from 'node:assert/strict'
import { test } from 'node:test'
import { validateVercelEnvironment } from '../deployment-config.js'
import { loadEnv } from 'vite'
import { mkdtempSync, writeFileSync, unlinkSync, rmdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import process from 'node:process'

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

test('Vercel automatic public deployment and Git metadata does not block a build', () => {
  const names = ['ENV', 'TARGET_ENV', 'URL', 'BRANCH_URL', 'PROJECT_PRODUCTION_URL',
    'DEPLOYMENT_ID', 'PROJECT_ID', 'GIT_PROVIDER', 'GIT_REPO_SLUG', 'GIT_REPO_OWNER',
    'GIT_REPO_ID', 'GIT_COMMIT_REF', 'GIT_COMMIT_SHA', 'GIT_PREVIOUS_SHA',
    'GIT_COMMIT_MESSAGE', 'GIT_COMMIT_AUTHOR_LOGIN', 'GIT_COMMIT_AUTHOR_NAME', 'GIT_PULL_REQUEST_ID']
  const metadata = Object.fromEntries(names.map((name) => [`VITE_VERCEL_${name}`, 'synthetic-public-metadata']))
  assert.doesNotThrow(() => validateVercelEnvironment({ ...valid, ...metadata }))
})

test('Vercel public observability client configuration is allowed by exact name', () => {
  const config = JSON.stringify({ analytics: { scriptSrc: '/_vercel/insights/script.js',
    eventEndpoint: '/_vercel/insights/event', viewEndpoint: '/_vercel/insights/view' },
  speedInsights: { scriptSrc: '/_vercel/speed-insights/script.js', endpoint: '/_vercel/speed-insights/vitals' } })
  assert.doesNotThrow(() => validateVercelEnvironment({ ...valid, VITE_VERCEL_OBSERVABILITY_CLIENT_CONFIG: config }))
  assert.throws(() => validateVercelEnvironment({ ...valid, VITE_VERCEL_OBSERVABILITY_API_TOKEN: 'PRIVATE_SENTINEL' }),
    (error) => error.message.includes('VITE_VERCEL_OBSERVABILITY_API_TOKEN') && !error.message.includes('PRIVATE_SENTINEL'))
})

test('actual Vite loadEnv may introduce its public NODE_ENV marker', () => {
  const dir = mkdtempSync(join(tmpdir(), 'dehaze-vite-env-'))
  const previous = process.env.VITE_USER_NODE_ENV
  try {
    delete process.env.VITE_USER_NODE_ENV
    writeFileSync(join(dir, '.env'), 'NODE_ENV=production\n')
    const loaded = loadEnv('production', dir, 'VITE_')
    assert.equal(loaded.VITE_USER_NODE_ENV, 'production')
    assert.doesNotThrow(() => validateVercelEnvironment({ ...loaded, ...valid }))
  } finally {
    if (previous === undefined) delete process.env.VITE_USER_NODE_ENV
    else process.env.VITE_USER_NODE_ENV = previous
    unlinkSync(join(dir, '.env'))
    rmdirSync(dir)
  }
})

test('unknown and secret-like variables remain blocked; diagnostics show names only', () => {
  for (const name of ['VITE_DATABASE_URL', 'VITE_OPENAI_API_KEY', 'VITE_GOOGLE_CLIENT_SECRET',
    'VITE_SUPABASE_SERVICE_ROLE_KEY', 'VITE_VERCEL_API_TOKEN', 'VITE_VERCEL_UNKNOWN']) {
    assert.throws(() => validateVercelEnvironment({ ...valid, [name]: 'PRIVATE_SENTINEL' }), (error) => {
      assert.ok(error.message.includes(name))
      assert.ok(!error.message.includes('PRIVATE_SENTINEL'))
      return true
    })
  }
})
