// Actual index.html + real disposable SQLite API. Paid providers are mocked by
// workspace_browser_server.py. This does not verify Supabase authentication.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'

const tab = await (await fetch('http://127.0.0.1:9342/json/new?'+encodeURIComponent('http://127.0.0.1:5173/'), { method:'PUT' })).json()
assert.ok(tab.webSocketDebuggerUrl, 'An isolated local CDP browser is required')
const socket = new WebSocket(tab.webSocketDebuggerUrl)
await new Promise(resolve => { socket.onopen = resolve })
let sequence = 0
const pending = new Map()
const reactErrors = []
let pausedBriefRequest = null
socket.onmessage = ({ data }) => {
  const value = JSON.parse(data), task = pending.get(value.id)
  if (value.method === 'Fetch.requestPaused') pausedBriefRequest = value.params.requestId
  if (value.method === 'Runtime.consoleAPICalled' && value.params.type === 'error') { const text = value.params.args.map(argument => argument.value || argument.description || '').join(' '); if (/Encountered two children|Invalid hook|Error boundary/.test(text)) reactErrors.push(text) }
  if (task) { pending.delete(value.id); value.error ? task.reject(Error(value.error.message)) : task.resolve(value.result) }
}
const call = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++sequence; const timer = setTimeout(() => { pending.delete(id); reject(Error('CDP timeout: '+method+' '+(params.expression || '').slice(0,100))) }, 15000)
  pending.set(id, { resolve: value => { clearTimeout(timer); resolve(value) }, reject: error => { clearTimeout(timer); reject(new Error(method+": "+error.message)) } }); socket.send(JSON.stringify({ id, method, params }))
})
const evaluate = async expression => {
  const value = await call('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true, replMode: true })
  if (value.exceptionDetails) throw Error(JSON.stringify(value.exceptionDetails))
  return value.result.value
}
const until = async expression => {
  const deadline = Date.now() + 12000
  while (!await evaluate(`Boolean(${expression})`)) {
    if (Date.now() > deadline) throw Error(`Timed out: ${expression}`)
    await new Promise(resolve => setTimeout(resolve, 60))
  }
}
const click = (scope, text) => evaluate(`(() => {
  const node = [...document.querySelectorAll(${JSON.stringify(scope + ' button')})].find(node => node.getClientRects().length && node.textContent.trim() === ${JSON.stringify(text)});
  if (!node || node.disabled) throw Error('Unavailable button: ' + ${JSON.stringify(text)});
  node.focus(); node.click();
})()`)
const fill = (selector, value) => evaluate(`(() => {
  const node = document.querySelector(${JSON.stringify(selector)});
  Object.getOwnPropertyDescriptor(node.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype, 'value').set.call(node, ${JSON.stringify(value)});
  node.dispatchEvent(new Event('input', { bubbles: true }));
})()`)
const route = async hash => { await evaluate(`location.hash=${JSON.stringify(hash)}`); await until(`location.hash===${JSON.stringify('#' + hash)}`) }
const reload = async () => { await call('Page.reload'); await until('!!document.querySelector(".app-shell")') }
const screenshotDir = process.env.WORKSPACE_SCREENSHOT_DIR || 'test-results/workspace-browser'
await fs.mkdir(screenshotDir, { recursive: true })
const shot = async name => {
  const value = await call('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
  await fs.writeFile(`${screenshotDir}/${name}.png`, Buffer.from(value.data, 'base64'))
}


const request = async path => { const response = await fetch('http://127.0.0.1:8000'+path); assert.ok(response.ok, 'Local API '+response.status); return response.json() }
const send = async (selector,text) => { await until(`!document.querySelector(${JSON.stringify(selector)})?.disabled`);await fill(selector,text);await evaluate(`document.querySelector(${JSON.stringify(selector)}).form.requestSubmit()`);await until(`document.querySelector(${JSON.stringify(selector)})?.value==='' && !document.querySelector(${JSON.stringify(selector)})?.disabled`) }
try {
  assert.equal((await request('/__workspace_acceptance__')).mode, 'disposable-sqlite-with-mocked-providers', 'Refuse browser mutations against an ordinary backend')
  await call('Runtime.enable');await call('Page.bringToFront')
  await call('Page.navigate',{url:'http://127.0.0.1:5173/#overview'});await reload()
  await evaluate(`for(const store of [localStorage,sessionStorage])for(const key of Object.keys(store))if(key.startsWith('dehaze.chat.'))store.removeItem(key)`)
  await reload()
  await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
  await until('!!document.querySelector("#quick-capture-message") && !document.querySelector("#quick-capture-message").disabled && document.body.innerText.includes("Acceptance focus task")')
  assert.equal(await evaluate('Boolean(window.fixture)'),false)
  await until('document.querySelector(".daily-brief")?.textContent.includes("AI-assisted")')
  await evaluate('document.querySelector(".brief-details").open=true')
  assert.equal(await evaluate('document.querySelector(".brief-details").textContent.includes("Acceptance focus task")'),true)
  await shot('overview')
  await send('#quick-capture-message','Discuss an acceptance thought')
  const chatsBefore=await request('/chat/conversations')
  assert.equal(chatsBefore.length,0)
  await fill('#quick-capture-message','Temporary draft')
  await evaluate(`document.querySelector('[aria-label="Collapse Quick Capture"]').click()`)
  await evaluate(`document.querySelector('[aria-label="Expand Quick Capture"]').click()`)
  await until('document.querySelector("#quick-capture-message")?.value==="Temporary draft"')
  await route('calendar');await click('.topbar','Quick Capture')
  await until('document.querySelector("#quick-capture-message")?.value==="Temporary draft"')
  await send('#quick-capture-message','Continue the temporary thought')
  assert.equal((await request('/chat/conversations')).length,0)
  await route('overview');await send('#quick-capture-message','Save acceptance task')
  await until('!!document.querySelector(".quick-capture-panel .review-row")')
  assert.equal((await request('/items')).some(row=>row.title==='Acceptance saved task'),false)
  await reload();await until('!!document.querySelector(".quick-capture-panel .review-row")')
  await shot('pending-approval')
  await evaluate(`(()=>{const buttons=[...document.querySelectorAll('.quick-capture-panel .interaction-controls button')];const confirm=buttons.find(b=>/Save 1 task|Confirm/.test(b.textContent));if(!confirm)throw Error('No approval button');confirm.click()})()`)
  await until('document.querySelector(".quick-capture-panel .chat-action[data-state=succeeded]")?.textContent.includes("Acceptance saved task")')
  assert.equal((await request('/items')).filter(row=>row.title==='Acceptance saved task').length,1)
  await until('!document.querySelector(".quick-chat-actions button")?.disabled')
  await click('.quick-chat-actions','New capture')
  await until('!document.querySelector("#quick-capture-message").disabled && !document.querySelector(".quick-chat-actions")')
  assert.equal((await request('/items')).filter(row=>row.title==='Acceptance saved task').length,1)
  await click('.topbar','Ask AI');await until('!!document.querySelector(".assistant-panel[open] #chat-message")')
  assert.equal((await request('/chat/conversations')).length,0)
  await send('#chat-message','A persistent acceptance conversation')
  await until('document.querySelector(".assistant-panel .chat-user")?.textContent.includes("A persistent acceptance conversation")')
  const permanent=await request('/chat/conversations');assert.equal(permanent.length,1)
  await fill('#chat-message','Persistent draft for expansion')
  await click('.assistant-heading','Expand');await until('location.hash.startsWith("#chat/") && !!document.querySelector(".assistant-full #chat-message")')
  assert.equal((await request('/chat/conversations')).length,1)
  assert.equal(await evaluate('document.querySelector("#chat-message").value'),'Persistent draft for expansion')
  await click('.assistant-return','Return to workspace');await until('location.hash==="#overview"')
  await click('.assistant-heading','Close')
  // Use the actual manual editor to attach an owner-authorized item reference.
  await evaluate(`(()=>{const node=[...document.querySelectorAll('button')].find(b=>b.textContent.includes('Acceptance focus task'));if(!node)throw Error('Task control missing');node.click()})()`)
  await until('!!document.querySelector(".item-editor-actions")')
  await click('.item-editor-actions','Ask AI');await until('!!document.querySelector(".context-chip")')
  await evaluate(`document.querySelector('[aria-label^="Remove context: Acceptance"]').click()`)
  await until('![...document.querySelectorAll(".context-chip")].some(chip=>chip.textContent.includes("Acceptance focus task"))');await click('.assistant-heading','Close')
  await route('routines');await until('document.body.innerText.includes("New routine")')
  await route('calendar');await until('document.body.innerText.includes("Connect Google Calendar")')
  await route('overview');await click('.quick-capture-panel-header','Import screenshot')
  await until('!!document.querySelector("#screenshot-import-panel input[type=file]")?.getClientRects().length')
  await shot('screenshot-entry')
  await evaluate(`(()=>{const canvas=document.createElement('canvas');canvas.width=100;canvas.height=100;const image=canvas.toDataURL('image/png').split(',')[1];const file=new File([Uint8Array.from(atob(image),c=>c.charCodeAt(0))],'acceptance.png',{type:'image/png'});const transfer=new DataTransfer();transfer.items.add(file);const input=document.querySelector('#screenshot-import-panel input[type=file]');input.files=transfer.files;input.dispatchEvent(new Event('change',{bubbles:true}))})()`)
  await until('!document.querySelector("#screenshot-import-panel button[type=submit]").disabled')
  await click('#screenshot-import-panel','Extract details')
  await until('!!document.querySelector(".screenshot-suggestion")')
  assert.equal((await request('/items')).some(row=>row.title==='Acceptance screenshot note'),false)
  await evaluate(`[...document.querySelectorAll('.screenshot-review-bar button')].find(b=>b.textContent.includes('Continue to confirmation')).click()`)
  await until('!!document.querySelector(".screenshot-confirmation .interaction-controls")')
  await evaluate(`[...document.querySelectorAll('.screenshot-confirmation .interaction-controls button')].find(b=>/Save 1 note|Confirm/.test(b.textContent)).click()`)
  await until('document.querySelector(".screenshot-suggestion")?.textContent.includes("Created")')
  assert.equal((await request('/items')).filter(row=>row.title==='Acceptance screenshot note').length,1)
  await shot('screenshot-saved')
  await click('.quick-capture-panel-header','Hide screenshot import')
  // Hold the real brief HTTP response while editing a real record. Old suggestions
  // must disappear as soon as the item snapshot changes, before the new reply arrives.
  await until('!document.querySelector(".brief-meta button").disabled')
  await call('Fetch.enable',{patterns:[{urlPattern:'*/daily-brief*',requestStage:'Response'}]})
  await evaluate(`[...document.querySelectorAll('button.item-body')].find(button=>button.textContent.includes('Acceptance focus task')).click()`)
  await until('!!document.querySelector(".item-editor-actions")')
  await fill('.item-dialog form textarea','Revised focus item')
  await click('.item-editor-actions','Save changes')
  await until('[...document.querySelectorAll(".item-title")].some(node=>node.textContent.includes("Revised focus item"))')
  for(let count=0; !pausedBriefRequest && count<50;count++) await new Promise(resolve=>setTimeout(resolve,100))
  assert.ok(pausedBriefRequest,'New brief response is deliberately held for the stale-reference check')
  assert.equal(await evaluate('document.querySelector(".daily-brief").textContent.includes("Acceptance focus task")'),false)
  await call('Fetch.continueRequest',{requestId:pausedBriefRequest});await call('Fetch.disable')
  await until('!document.querySelector(".brief-meta button").disabled')
  for(const [width,height] of [[768,900],[390,844],[360,740]]) {
    await call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false})
    assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true)
    await click('.topbar','Ask AI');await until('!!document.querySelector(".assistant-panel[open]")')
    await shot(`assistant-${width}`);await click('.assistant-heading','Close')
  }
  assert.deepEqual(reactErrors,[])
  console.log('PASS: actual index.html, real disposable SQLite HTTP persistence, temporary chat/navigation/reload, persisted approval and single save, Clear/resource survival, persistent assistant/Chat continuity, context removal, original routes, screenshot extraction/confirmation/save, tablet/mobile. Supabase authentication and external providers NOT verified.')
} catch(error) {await shot('failure');console.error(await evaluate('document.body.innerText.slice(-2000)'));throw error}
finally {socket.close()}
