import assert from 'node:assert/strict'
import { before, after, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

let server, Dialog, Chat, Row, Settings, Brief, Switch, chatState, settingDefaults
before(async () => {
  server = await createServer({ server: { middlewareMode: true, watch: null, ws: false } })
  Dialog = (await server.ssrLoadModule('/src/components/ConfirmationDialog.jsx')).default
  Chat = (await server.ssrLoadModule('/src/components/ChatPage.jsx')).default
  Row = (await server.ssrLoadModule('/src/components/ItemList.jsx')).ItemRow
  Settings=(await server.ssrLoadModule('/src/settings/SettingsPage.jsx')).default
  Brief=(await server.ssrLoadModule('/src/components/DailyBrief.jsx')).default
  Switch=(await server.ssrLoadModule('/src/components/SettingSwitch.jsx')).default
  chatState=await server.ssrLoadModule('/src/utils/chat.js')
  settingDefaults=(await server.ssrLoadModule('/src/settings/state.js')).defaults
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

test('Settings header exposes save state and reload without duplicate save feedback',()=>{
 chatState.writeChatState('settings.category','appearance')
 const saved={values:{...settingDefaults},revision:3}
 const render=(draft,extra={})=>{
  chatState.writeChatState('settings.draft',draft)
  return renderToStaticMarkup(createElement(Settings,{preferences:{saved,available:true,loading:false,error:'',...extra}}))
 }
 try {
  const clean=render(null)
  assert.match(clean,/All changes saved/)
  assert.match(clean,/class="settings-heading"/)
  assert.equal((clean.match(/Reload settings/g)||[]).length,1)
  assert.match(clean,/<button type="submit"[^>]*disabled=""/)
  const equalDraft=render({values:{...settingDefaults},revision:3})
  assert.match(equalDraft,/<button type="submit"[^>]*disabled=""/)
  assert.doesNotMatch(equalDraft,/Unsaved changes/)
  const changed=render({values:{...settingDefaults,appearance:'dark'},revision:3})
  assert.match(changed,/Unsaved changes/)
  assert.doesNotMatch(changed,/<button type="submit"[^>]*disabled=""/)
  const failed=render(null,{error:'Synthetic preference load failed.'})
  assert.match(failed,/Preferences unavailable/)
  assert.match(failed,/role="alert"/)
 } finally {chatState.writeChatState('settings.draft',null)}
})

test('Daily Brief makes AI opt-in and refresh cost explicit',()=>{
 const plain=renderToStaticMarkup(createElement(Brief,{items:[],loading:false,incomplete:false}))
 assert.match(plain,/AI assistance is off/)
 assert.doesNotMatch(plain,/Refresh with AI/)
 const assisted=renderToStaticMarkup(createElement(Brief,{items:[],loading:false,incomplete:false,aiEnabled:true}))
 assert.match(assisted,/Refresh with AI/)
 chatState.writeChatState('settings.category','assistant')
 chatState.writeChatState('settings.draft',null)
 const settings=renderToStaticMarkup(createElement(Settings,{preferences:{saved:{values:settingDefaults,revision:0},available:true}}))
 assert.match(settings,/AI-assisted Daily Brief/)
 assert.match(settings,/Off by default/)
 assert.match(settings,/API credits/)
 chatState.writeChatState('settings.category','appearance')
})

test('binary settings use a named switch with explicit state and a non-submit button',()=>{
 for(const checked of [false,true]) {
  const html=renderToStaticMarkup(createElement(Switch,{label:'AI-assisted Daily Brief',checked,onChange(){},descriptionId:'help'}))
  assert.match(html,/type="button"/)
  assert.match(html,/role="switch"/)
  assert.match(html,new RegExp('aria-checked="'+checked+'"'))
  assert.match(html,/aria-label="AI-assisted Daily Brief"/)
  assert.match(html,/aria-describedby="help"/)
 }
 const disabled=renderToStaticMarkup(createElement(Switch,{label:'Setting',checked:false,disabled:true,onChange(){}}))
 assert.match(disabled,/disabled=""/)
})
