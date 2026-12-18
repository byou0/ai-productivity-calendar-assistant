// Local visual-study capture only. Requires Vite 5188 and isolated Chromium CDP 9342.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
const tab = await (await fetch('http://127.0.0.1:9342/json/new?'+encodeURIComponent('http://127.0.0.1:5188/design-study/'), { method:'PUT' })).json()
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
const screenshotDir = 'frontend/design-study/shots'
await fs.mkdir(screenshotDir, { recursive: true })
const shot = async name => {
  await call('Page.bringToFront')
  const value = await call('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
  await fs.writeFile(`${screenshotDir}/${name}.png`, Buffer.from(value.data, 'base64'))
}




const apiCalls=[]
const handler=socket.onmessage
socket.onmessage=event=>{const data=JSON.parse(event.data);if(data.method==='Network.requestWillBeSent'&&/^\/(api|daily-brief|chat\/conversations|items)(\/|\?|$)/.test(new URL(data.params.request.url).pathname))apiCalls.push(data.params.request.url);handler(event)}
const navigate=async(direction,scene)=>{
  await call('Page.navigate',{url:`http://127.0.0.1:5188/design-study/?direction=${direction}&scene=${scene}`})
  await until(`document.querySelector('.design-study')?.dataset.direction===${JSON.stringify(direction)} && !!document.querySelector('.study-main h1')`)
  await call('Page.bringToFront')
}
const fullShot=async name=>{
  const metrics=await call('Page.getLayoutMetrics')
  const value=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true,clip:{x:0,y:0,width:metrics.cssContentSize.width,height:metrics.cssContentSize.height,scale:1}})
  await fs.writeFile(`${screenshotDir}/${name}.png`,Buffer.from(value.data,'base64'))
}
try {
  await call('Runtime.enable');await call('Network.enable');await call('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]})
  for(const direction of ['editorial','precision','ambient']) {
    await call('Emulation.setDeviceMetricsOverride',{width:1600,height:1120,deviceScaleFactor:1,mobile:false})
    await navigate(direction,'overview')
    await evaluate(`for(const store of [localStorage,sessionStorage])for(const key of Object.keys(store))if(key.includes('visual-study-only'))store.removeItem(key)`)
    assert.equal(await evaluate('document.querySelectorAll(".item-row").length'),5)
    assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true)
    await fullShot(`${direction}-overview-desktop`)
    await evaluate('document.querySelector(".study-manual input").click()')
    await until('!!document.querySelector("#quick-capture")')
    await fill('#quick-capture','A manual sample thought')
    await evaluate('document.querySelector("#quick-capture").form.requestSubmit()')
    await until('document.querySelector(".capture-message")?.textContent.includes("Saved")')
    await evaluate('document.querySelector(".study-manual input").click()')
    await navigate(direction,'capture')
    assert.equal(await evaluate('document.querySelectorAll(".study-capture-transcript .study-message").length'),2)
    await shot(`${direction}-capture-desktop`)
    await fill('#study-capture','A sample thought for comparison')
    await evaluate('document.querySelector("#study-capture").form.requestSubmit()')
    await until('document.querySelectorAll(".study-capture-transcript .study-message").length===4')
    await evaluate(`document.querySelector('[aria-label="Collapse Quick Capture"]').click()`)
    await evaluate(`document.querySelector('[aria-label="Expand Quick Capture"]').click()`)
    assert.equal(await evaluate('document.querySelectorAll(".study-capture-transcript .study-message").length'),4)
    await navigate(direction,'assistant')
    await until('!!document.querySelector(".study-assistant[open] .review-row")')
    await evaluate('document.querySelector(".study-approval").scrollIntoView({block:"start",behavior:"instant"})')
    await shot(`${direction}-assistant-desktop`)
    await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false})
    await navigate(direction,'overview')
    assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true)
    await fullShot(`${direction}-overview-mobile`)
    await navigate(direction,'assistant')
    await until('document.querySelector(".study-assistant")?.matches(":modal")')
    await evaluate('document.querySelector(".study-approval").scrollIntoView({block:"start",behavior:"instant"})')
    assert.equal(await evaluate('document.querySelector("#study-assistant-message").getBoundingClientRect().bottom<innerHeight'),true)
    await shot(`${direction}-assistant-mobile`)
    // Shared production confirmation selection must still update in the study.
    await evaluate(`document.querySelector('[aria-label="Include Prototype review"]').click()`)
    await until('document.querySelector(".study-approval").textContent.includes("Save 1 task")')
    await evaluate(`document.querySelector('[aria-label="Include Prepare the prototype review"]').click()`)
    await until('document.querySelector(".study-approval .interaction-controls button").disabled')
    await evaluate(`document.querySelector('[aria-label="Include Prepare the prototype review"]').click()`)
    await evaluate('document.querySelector(".study-approval .interaction-controls button").click()')
    await until('document.querySelectorAll(".study-approval .chat-action").length===2')
    assert.equal(await evaluate('document.querySelector(".study-approval").textContent.includes("Skipped: Prototype review")'),true)
    await evaluate(`document.querySelector('[aria-label="Remove context: Materials report"]').click()`)
    assert.equal(await evaluate('document.querySelectorAll(".study-assistant .context-chip").length'),0)
    await call('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27})
    await call('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27})
    await until('!document.querySelector(".study-assistant[open]")')
    await call('Emulation.setDeviceMetricsOverride',{width:360,height:740,deviceScaleFactor:1,mobile:false})
    assert.equal(await evaluate('document.documentElement.scrollWidth<=innerWidth'),true)
  }
  assert.deepEqual(apiCalls,[])
  assert.deepEqual(reactErrors,[])
  console.log('PASS: three directions, 15 comparable desktop/mobile screenshots, capture expansion/continuity, responsive overflow, shared selection/disabled/receipt states, context removal and Escape. Zero application API requests.')
} finally {socket.close()}
