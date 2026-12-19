import assert from 'node:assert/strict'
import { before, after, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { publicRoute } from '../src/public/routes.js'
import { api } from '../src/api/client.js'

let server, Page
before(async () => { server = await createServer({ server: { middlewareMode: true, watch: null, ws: false } }); Page = (await server.ssrLoadModule('/src/public/PublicPage.jsx')).default })
after(async () => { await server?.close() })

test('signed-out root, explicit public routes and auth entry points are independent of workspace links', () => {
  assert.equal(publicRoute('/', '', false), 'home')
  assert.equal(publicRoute('/', '#public-main', false), 'home')
  assert.equal(publicRoute('/', '', true), null)
  assert.equal(publicRoute('/', '#chat/saved', false), null)
  assert.equal(publicRoute('/', '#access_token=callback', false), null)
  for (const signedIn of [true, false]) for (const name of ['home', 'privacy', 'terms']) assert.equal(publicRoute('/'+name, '#anything', signedIn), name)
  assert.equal(publicRoute('/signin', '', false), 'signin')
  assert.equal(publicRoute('/signup', '', false), 'signup')
  assert.equal(publicRoute('/signin', '', true), null)
})

test('homepage has real auth/legal links and accurate Calendar description without private UI', () => {
  const html = renderToStaticMarkup(createElement(Page))
  for (const href of ['/signin', '/signup', '/privacy', '/terms']) assert.ok(html.includes(`href="${href}"`))
  assert.match(html, /Clear your mind/)
  assert.match(html, /review AI-proposed event changes/)
  assert.doesNotMatch(html, /chat-composer|item-row|fake testimonial|window.fixture/)
})

test('public policies retain processing disclosures without developer notes or invented contacts', () => {
  const html = renderToStaticMarkup(createElement(Page, { page: 'privacy' }))
  for (const text of ['Supabase', 'OpenAI', 'calendar.events', 'calendar.calendarlist.readonly', '24 hours']) assert.ok(html.includes(text), text)
  assert.doesNotMatch(html, /Draft for review|before publication|require review|mailto:|GDPR certified|end-to-end encrypted/)
  assert.match(renderToStaticMarkup(createElement(Page, { page: 'terms' })), /Terms of Service/)
})

test('brief request uses central transport and sends preference/refresh, never source records or owner IDs', async () => {
  const original = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, options) => { calls.push({ url, options }); return new Response(JSON.stringify({ summary: 'Grounded summary', items: [], mode: 'deterministic' }), { headers: { 'Content-Type': 'application/json' } }) }
  try {
    const result = await api.dailyBrief({ refresh: true, include_calendar: false })
    assert.match(calls[0].url, /\/daily-brief\?timezone=/)
    assert.equal(calls[0].options.method, 'POST')
    assert.deepEqual(JSON.parse(calls[0].options.body), { refresh: true, include_calendar: false })
    assert.equal(result.summary, 'Grounded summary')
  } finally { globalThis.fetch = original }
})
