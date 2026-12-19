// Actual public routes in Supabase mode with harmless public configuration.
// Does not submit credentials or simulate a successful sign-in.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'

const origin = process.env.PUBLIC_APP_URL || 'http://127.0.0.1:5174'
const target = new URL(origin)
assert.ok(['localhost', '127.0.0.1'].includes(target.hostname) && target.protocol === 'http:' && target.pathname === '/', 'Public acceptance is local-only')
const tab = await (await fetch('http://127.0.0.1:9342/json/new?'+encodeURIComponent(origin + '/'), { method:'PUT' })).json()
assert.ok(tab.webSocketDebuggerUrl, 'An isolated local CDP browser is required')
const socket = new WebSocket(tab.webSocketDebuggerUrl)
await new Promise(resolve => { socket.onopen = resolve })
let sequence = 0
const pending = new Map()
const reactErrors = []
socket.onmessage = ({ data }) => {
  const value = JSON.parse(data), task = pending.get(value.id)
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
const screenshotDir = process.env.WORKSPACE_SCREENSHOT_DIR || 'test-results/public-browser'
await fs.mkdir(screenshotDir, { recursive: true })
const shot = async name => {
  await call('Page.bringToFront')
  const value = await call('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
  await fs.writeFile(`${screenshotDir}/${name}.png`, Buffer.from(value.data, 'base64'))
}



const workspaceRequests=[]
const previous=socket.onmessage
socket.onmessage=event=>{const data=JSON.parse(event.data);if(data.method==='Network.requestWillBeSent'&&(new URL(data.params.request.url).pathname.startsWith('/api/') || new URL(data.params.request.url).hostname === 'api.dehaze.invalid'))workspaceRequests.push(data.params.request.url);previous(event)}
try {
  await call('Runtime.enable');await call('Page.enable');await call('Page.bringToFront');await call('Network.enable')
  await call('Page.navigate',{url:origin+'/'})
  await until('document.querySelector(".public-hero h1")?.textContent.includes("Clear your mind")')
  await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
  await shot('homepage-desktop')
  assert.equal(await evaluate('Boolean(document.querySelector(".app-shell"))'),false)
  await evaluate(`document.querySelector('.public-header a[href="/signin"]').click()`)
  await until('document.querySelector("#auth-email") && document.querySelector("#auth-title")?.textContent==="Welcome back"')
  await call('Page.reload');await until('!!document.querySelector("#auth-email")')
  await call('Page.navigate',{url:origin+'/signup'})
  await until('document.querySelector("#auth-title")?.textContent==="Create your account"')
  for(const path of ['privacy','terms']) {
    await call('Page.navigate',{url:origin+'/'+path})
    await until('!!document.querySelector(".public-legal h1")')
    assert.equal(await evaluate('Boolean(document.querySelector(".app-shell"))'),false)
    await call('Page.reload');await until('!!document.querySelector(".public-legal")')
    await until('document.title==='+JSON.stringify((path==='privacy'?'Privacy Policy':'Terms of Service')+' \u2014 Dehaze'))
    assert.equal(await evaluate('document.querySelector(".public-legal").textContent.includes("Draft for review")'),false)
    await shot(path)
  }
  await call('Page.navigate',{url:origin+'/#chat/saved-deep-link'})
  await until('!!document.querySelector("#auth-email")')
  assert.equal(await evaluate('location.hash'),'#chat/saved-deep-link')
  await call('Page.navigate',{url:origin+'/home'})
  await until('!!document.querySelector(".public-hero")')
  for(const [width,height] of [[768,900],[390,844],[360,740]]) {
    await call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false})
    assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true)
    await shot(`homepage-${width}`)
  }
  await evaluate('document.activeElement?.blur();document.body.focus()')
  await call('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab',windowsVirtualKeyCode:9})
  await call('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab',windowsVirtualKeyCode:9})
  assert.equal(await evaluate('document.activeElement.tagName'), 'A')
  assert.deepEqual(workspaceRequests,[])
  assert.deepEqual(reactErrors,[])
  console.log('PASS: signed-out homepage, real sign-in/registration entry forms (no credential submission), public legal pages/reload, protected deep-link preservation, zero workspace API requests, desktop/tablet/mobile and keyboard entry. No real Supabase sign-in tested.')
} catch(error) {await shot('failure');throw error}
finally {socket.close()}
