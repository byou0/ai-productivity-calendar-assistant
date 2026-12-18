import assert from 'node:assert/strict'
import { before, after, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let server, Dialog, Chat, Row
before(async () => {
  server = await createServer({ server: { middlewareMode: true, watch: null, ws: false } })
  Dialog = (await server.ssrLoadModule('/src/components/ConfirmationDialog.jsx')).default
  Chat = (await server.ssrLoadModule('/src/components/ChatPage.jsx')).default
  Row = (await server.ssrLoadModule('/src/components/ItemList.jsx')).ItemRow
})
after(async () => { await server?.close() })

test('confirmation has an accessible title and description, with cancellation first', () => {
  const html = renderToStaticMarkup(createElement(Dialog, { title: 'Delete task?', message: 'The saved task cannot be recovered.', cancelLabel: 'Cancel', confirmLabel: 'Delete permanently', destructive: true, onResolve() {} }))
  assert.match(html, /aria-labelledby="[^"]+"/)
  assert.match(html, /aria-describedby="[^"]+"/)
  assert.ok(html.indexOf('Cancel</button>') < html.indexOf('Delete permanently</button>'))
  assert.match(html, /button destructive/)
  assert.doesNotMatch(html, /button primary/)
})

test('screenshot replacement keeps its existing safe default cancellation and escaped content', () => {
  const html = renderToStaticMarkup(createElement(Dialog, { title: 'Replace review?', message: '<img src=x> is a filename, not markup.', confirmLabel: 'Replace review', onResolve() {} }))
  assert.match(html, /Keep current review/)
  assert.match(html, /&lt;img src=x&gt;/)
  assert.doesNotMatch(html, /<img/)
})

test('multiple dialog instances never share their accessible label identifiers', () => {
  const html = renderToStaticMarkup(createElement('div', null, [1, 2].map(key => createElement(Dialog, { key, title: 'Review', message: 'Kept', confirmLabel: 'Continue', onResolve() {} }))))
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1])
  assert.equal(ids.length, 4)
  assert.equal(new Set(ids).size, 4)
})

test('inactive temporary chat retains its DOM only when the containing surface opts in', () => {
  assert.equal(renderToStaticMarkup(createElement(Chat, { active: false, compact: true })), '')
  const html=renderToStaticMarkup(createElement(Chat, { active: false, compact: true, retainWhenInactive: true }))
  assert.match(html, /Quick Capture chat/)
  assert.match(html, /quick-capture-message/)
  assert.doesNotMatch(html, /Saved conversations/)
})

test('a pending task retains its title, disables repeat interaction and exposes busy feedback', () => {
  const html=renderToStaticMarkup(createElement(Row, { item: { id: 91, title: 'Synthetic pending task', type: 'task', section: 'in_focus' }, busy: true, onToggle() {}, onSelect() {} }))
  assert.match(html, /aria-busy="true"/)
  assert.match(html, /Complete Synthetic pending task/)
  assert.match(html, /pending-ring/)
  assert.match(html, /disabled=""/)
})
