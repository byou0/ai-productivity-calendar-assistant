// Actual App checks with synthetic API fixtures; local Vite 5189 and isolated CDP 9342.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import { defaults as settingDefaults } from '../src/settings/state.js'
// A fresh browser context keeps fixtures away from existing tabs and storage.
// Start blank; request interception is enabled before any application navigation.
const version = await (await fetch('http://127.0.0.1:9342/json/version')).json()
const browser = new WebSocket(version.webSocketDebuggerUrl)
await new Promise(resolve => { browser.onopen = resolve })
let browserSequence=0
const browserCalls=new Map()
browser.onmessage=({data})=>{const value=JSON.parse(data),task=browserCalls.get(value.id);if(task){browserCalls.delete(value.id);value.error?task.reject(Error(value.error.message)):task.resolve(value.result)}}
const browserCall=(method,params={})=>new Promise((resolve,reject)=>{const id=++browserSequence;browserCalls.set(id,{resolve,reject});browser.send(JSON.stringify({id,method,params}))})
const {browserContextId}=await browserCall('Target.createBrowserContext',{disposeOnDetach:true})
const {targetId}=await browserCall('Target.createTarget',{url:'about:blank',browserContextId})
const tabs=await (await fetch('http://127.0.0.1:9342/json/list')).json()
const tab=tabs.find(tab=>tab.id===targetId)
assert.ok(tab.webSocketDebuggerUrl, 'An isolated local CDP browser is required')
const socket = new WebSocket(tab.webSocketDebuggerUrl)
await new Promise(resolve => { socket.onopen = resolve })
let sequence = 0
const pending = new Map()
const reactErrors = []
socket.onmessage = ({ data }) => {
  const value = JSON.parse(data), task = pending.get(value.id)
  if (value.method === 'Runtime.consoleAPICalled' && value.params.type === 'error') { const text = value.params.args.map(argument => argument.value || argument.description || '').join(' '); reactErrors.push(text) }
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
    if (Date.now() > deadline) throw Error(`Timed out: ${expression} ${await evaluate('document.body.innerText.slice(0,1800)')}`)
    await new Promise(resolve => setTimeout(resolve, 60))
  }
}
const click = (scope, text) => evaluate(`(() => {
  const node = [...document.querySelectorAll(${JSON.stringify(scope + ' button')})].find(node => node.getClientRects().length && (node.textContent.trim() === ${JSON.stringify(text)} || node.getAttribute('aria-label') === ${JSON.stringify(text)}));
  if (!node || node.disabled) throw Error('Unavailable button: ' + ${JSON.stringify(text)});
  node.scrollIntoView({block:'nearest'}); node.focus(); node.click();
})()`)
const pointerClick=async(scope,text)=>{
 const point=await evaluate(`(()=>{const node=[...document.querySelectorAll(${JSON.stringify(scope+' button')})].find(n=>(n.textContent.trim()===${JSON.stringify(text)}||n.getAttribute('aria-label')===${JSON.stringify(text)}));if(!node)throw Error('Missing pointer target');node.scrollIntoView({block:'nearest'});const r=node.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()`)
 await call('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...point})
 await call('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,...point})
}
const fill = (selector, value) => evaluate(`(() => {
  const node = document.querySelector(${JSON.stringify(selector)});
  Object.getOwnPropertyDescriptor(node.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype, 'value').set.call(node, ${JSON.stringify(value)});
  node.dispatchEvent(new Event('input', { bubbles: true }));
})()`)
const route = async hash => { await evaluate(`location.hash=${JSON.stringify(hash)}`); await until(hash==='chat' ? `location.hash.startsWith('#chat')` : `location.hash===${JSON.stringify('#' + hash)}`) }

const reloadApp = async () => {
 const stamp=await evaluate('performance.timeOrigin')
 await call('Page.reload')
 await until(`performance.timeOrigin!==${stamp} && document.readyState==='complete' && !!document.querySelector('.app-shell')`)
}
const phase = process.argv[2] || 'after'
const dir = process.env.UI_REVIEW_DIR || 'frontend/ui-review'
await fs.mkdir(dir, { recursive: true })
const writes = []
let preferenceRecord={values:{...settingDefaults},revision:0}
let failedDeletion = true
let calendarFixture=false, pauseEvents=false, failEvents=false
let savedCalendarId='fixture-calendar',failCalendarSave=false
let holdSettings=false
const settingsWaiters=[]
const eventWaiters=[]
const taskWaiters=[]
let pauseTask=false
const sampleEvent={id:'fixture-event',title:'Prototype review with a long but readable title',calendar_id:'fixture-calendar',etag:'fixture-etag',organizer_self:true,start:{dateTime:'2026-12-18T14:00:00-05:00'},end:{dateTime:'2026-12-18T15:00:00-05:00'}}

const savedId='11111111-1111-4111-8111-111111111111', temporaryId='22222222-2222-4222-8222-222222222222'
const fixtureTime=new Date().toISOString()
const proposals=['Prepare prototype notes','Read the review feedback'].map((title,i)=>({action_id:String(i+1),creation_batch:true,operation:'create_item',title,arguments:{action_key:`task${i}`,item:{title,type:'task',section:'in_focus'}}}))
const conversation=id=>({id,title:'Planning the prototype review with a deliberately long conversation title',is_temporary:id===temporaryId,created_at:fixtureTime,last_user_activity_at:fixtureTime,messages:[{id:`${id}-user`,role:'user',text:'Help me prepare for the prototype review. Draft two tasks for approval.',created_at:fixtureTime,status:'succeeded'},{id:`${id}-reply`,role:'assistant',created_at:fixtureTime,status:'succeeded',envelope:{blocks:[{type:'text',text:'Here are two proposed tasks. Nothing has been saved.'},{type:'interaction',kind:'confirmation',status:'pending',interaction_id:`review-${id}`,question:'Confirm these 2 actions?',preview:proposals,controls:[{id:'yes',kind:'confirm',label:'Confirm'},{id:'no',kind:'cancel',label:'Cancel'}]}]}}]})

await call('Runtime.enable'); await call('Page.enable'); await call('Page.bringToFront'); await call('Page.addScriptToEvaluateOnNewDocument',{source:"for(const name of ['confirm','alert','prompt']) window[name]=()=>{throw Error('Unexpected native dialog: '+name)}"})
await call('Fetch.enable', { patterns: [{ urlPattern: '*/api/*' }] })
const listener = socket.onmessage
socket.onmessage = async event => {
  const data = JSON.parse(event.data)
  listener(event)
  if(data.method !== 'Fetch.requestPaused') return
  const { requestId, request } = data.params
  if (!new URL(request.url).pathname.startsWith('/api/')) { await call('Fetch.continueRequest', {requestId}).catch(error=>{if(!error.message.includes('Invalid InterceptionId'))throw error}); return }
  const path = new URL(request.url).pathname.replace(/^\/api/, '')
  if(!['GET','OPTIONS'].includes(request.method)) writes.push({path, method:request.method})
  let responseCode=200
  let body = []
  if(path === '/settings') {
    if(request.method==='PUT'){ const {expected_revision,...values}=JSON.parse(request.postData);if(expected_revision!==preferenceRecord.revision){responseCode=409;body={detail:'Settings changed on another device. Your draft is kept.'}}else{preferenceRecord={values,revision:preferenceRecord.revision+1};body=preferenceRecord} }else {body=structuredClone(preferenceRecord);if(holdSettings)await new Promise(resolve=>settingsWaiters.push(resolve))}
  }
  else if(path === '/items/9001' && request.method==='DELETE') { responseCode=failedDeletion?503:200; body=failedDeletion?{detail:'Synthetic failure: task was not deleted.'}:{} }
  else if(path === '/chat/conversations') body=[{id:savedId,title:conversation(savedId).title,updated_at:fixtureTime}]
  else if(path.startsWith('/chat/conversations/')) body=conversation(path.split('/')[3])
  else if(path === '/items/9001' && request.method==='PATCH') {
    if(pauseTask) await new Promise(resolve=>taskWaiters.push(resolve))
    body={id:9001,title:'Prepare the prototype review and collect feedback from the engineering team',type:'task',description:'Bring the latest notes.',section:'in_focus',section_mode:'manual',priority:'high',revision:2,completed_at:JSON.parse(request.postData||'{}').completed?fixtureTime:null}
  }
  else if(path === '/items') body = new URL(request.url).searchParams.get('archived') === 'true' ? [] : [{id:9001,title:'Prepare the prototype review and collect feedback from the engineering team',type:'task',description:'Bring the latest notes.', section:'in_focus', section_mode:'manual', priority:'high', revision:1, created_at:'2026-12-18T10:00:00Z', updated_at:'2026-12-18T10:00:00Z', completed_at:null, archived_at:null}]
  else if(path === '/daily-brief') body={summary:'Your prototype review is in Focus. There are no urgent deadlines today.',items:[],mode:'deterministic'}
  else if(path === '/notifications') body={records:[],unread_count:0,total:0}
  else if(path === '/notifications/rules') body={records:[],has_more:false}
  else if(path === '/items/placement-policy') body={today:'2026-12-18',upcoming_window_days:7}
  else if(path === '/items/cleared') body={records:[],completed_this_week:0,has_more:false,offset:0}
  else if(calendarFixture && path==='/calendar/config') body={account_id:'fixture-account',local_development_only:false,oauth_callback_uri:'http://127.0.0.1:5189/api/calendar/callback'}
  else if(calendarFixture && path.endsWith('/connection')) body={connected:true,configured:true,preferred_calendar_id:savedCalendarId}
  else if(calendarFixture && path.endsWith('/calendars')) body={calendars:[{id:'fixture-calendar',title:'Synthetic calendar',access_role:'owner'},{id:'fixture-second',title:'Second calendar',access_role:'writer'}],next_page_token:null}
  else if(calendarFixture && path.endsWith('/preferred-calendar')) {if(failCalendarSave){responseCode=503;body={detail:'Synthetic calendar preference failed.'}}else{savedCalendarId=JSON.parse(request.postData).calendar_id;body={preferred_calendar_id:savedCalendarId}}}
  else if(calendarFixture && path.endsWith('/events')) {
    if(pauseEvents) await new Promise(resolve=>eventWaiters.push(resolve))
    if(failEvents) { responseCode=503;body={detail:'Synthetic Calendar refresh failed. Your events were kept.'} }
    else body={events:[sampleEvent,{id:'fixture-holiday',title:'All-day fixture',start:{date:'2026-12-18'},end:{date:'2026-12-19'}}],next_page_token:null}
  }
  else if(calendarFixture && path.endsWith('/events/fixture-event')) body=sampleEvent
  else if(path.includes('/calendar')) body={connected:false,accounts:[]}
  await call('Fetch.fulfillRequest',{requestId,responseCode,responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify(body)).toString('base64')}).catch(error=>{if(!error.message.includes('Invalid InterceptionId')) throw error})
}
const shot = async name => {
 await evaluate(`document.body.getBoundingClientRect(); await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))); await Promise.all(document.getAnimations().filter(a=>Number.isFinite(a.effect?.getComputedTiming().endTime)).map(a=>a.finished.catch(()=>{})))`)
 const result=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false})
 await fs.writeFile(`${dir}/${phase}-${name}.png`,Buffer.from(result.data,'base64'))
}
await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
await call('Page.navigate',{url:'http://127.0.0.1:5189/#overview'})
await until('!!document.querySelector(".app-shell")')
await until('!!document.querySelector(".item-row")')
await shot('overview-desktop')
await route('tasks'); await until('!![...document.querySelectorAll("button")].find(b=>b.textContent.trim()==="Create Task")'); await click('body','Create Task')
await until('!!document.querySelector(".item-dialog[open]")')
await shot('editor-desktop')
await click('.item-dialog','Cancel')
await until('!document.querySelector(".item-dialog[open]")')
await route('overview');
await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true})
await shot('overview-mobile')

if(phase === 'after') {
 await route('tasks'); await click('body','Create Task'); await until('!!document.querySelector(".item-dialog[open]")')
 await fill('.item-dialog textarea','Keep this unsaved draft')
 await click('.item-dialog','Cancel')
 await until('!!document.querySelector(".confirmation-dialog[open]")')
 assert.equal(await evaluate('document.activeElement.textContent'), 'Cancel')
 assert.ok(await evaluate('document.documentElement.scrollWidth <= 390 && [...document.querySelectorAll("dialog[open]")].every(n=>n.getBoundingClientRect().left>=0 && n.getBoundingClientRect().right<=390)'), 'Mobile dialogs fit viewport'); await shot('dirty-confirmation-mobile')
 await call('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab',modifiers:8})
 await call('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab',modifiers:8})
 assert.equal(await evaluate('document.activeElement.textContent'),'Discard and continue')
 await call('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab'})
 await call('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab'})
 assert.equal(await evaluate('document.activeElement.textContent'),'Cancel')
 await call('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape'})
 await call('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape'})
 await until('!document.querySelector(".confirmation-dialog")')
 assert.equal(await evaluate('document.querySelector(".item-dialog textarea").value'),'Keep this unsaved draft')
 await click('.item-dialog','Cancel'); await until('!!document.querySelector(".confirmation-dialog[open]")')
 await click('.confirmation-dialog','Discard and continue')
 await until('!document.querySelector(".item-dialog[open]")')
 await until('document.activeElement.textContent.trim()==="Create Task"')
 // Exercise the shared decision service without executing any application mutation.
 await evaluate(`window.decisionModule = await import('/src/utils/confirmAction.jsx'); window.decision = null; window.decisionModule.requestConfirmation('Delete synthetic test record?').then(v=>window.decision=v)`)
 await until('!!document.querySelector(".confirmation-dialog[open]")')
 assert.equal(await evaluate(`await window.decisionModule.requestConfirmation('Delete second record?')`),false)
 await click('.confirmation-dialog','Delete permanently'); await until('window.decision===true')
 await evaluate(`window.controller = new AbortController(); window.decision=null; window.decisionModule.requestConfirmation('Discard draft?',{signal:window.controller.signal}).then(v=>window.decision=v)`)
 await until('!!document.querySelector(".confirmation-dialog[open]")')
 await evaluate('window.controller.abort()'); await until('window.decision===false && !document.querySelector(".confirmation-dialog")')
 await evaluate(`window.decision=null;window.decisionModule.requestConfirmation('Delete synthetic record?').then(v=>window.decision=v);`)
 await until('!!document.querySelector(".confirmation-dialog[open]")')
 await route('archive'); await until('window.decision===false')
 await evaluate(`window.decision=null;window.decisionModule.requestConfirmation('Delete synthetic record?').then(v=>window.decision=v);`)
 await until('!!document.querySelector(".confirmation-dialog[open]")')
 await evaluate(`(await import('/src/auth/workspace.js')).changeWorkspace('ui-polish-second-owner')`)
 await until('window.decision===false')
 // Unmounting a caller must cancel, not resume a later destructive continuation.
 await evaluate(`window.React = await import('/node_modules/.vite/deps/react.js'); window.ReactDOM=await import('/node_modules/.vite/deps/react-dom_client.js'); window.testHost=document.createElement('div');document.body.append(window.testHost);window.testRoot=(ReactDOM.createRoot||ReactDOM.default.createRoot)(window.testHost);window.unmountedDecision=null;function Probe(){const confirm=window.decisionModule.useConfirmation();return (React.createElement||React.default.createElement)('button',{onClick:()=>confirm('Delete probe?').then(v=>window.unmountedDecision=v)},'Probe confirmation')} window.testRoot.render((React.createElement||React.default.createElement)(Probe))`)
 await until('[...document.querySelectorAll("button")].some(b=>b.textContent==="Probe confirmation")')
 await click('body','Probe confirmation'); await until('!!document.querySelector(".confirmation-dialog[open]")')
 await evaluate('window.testRoot.unmount();window.testHost.remove()'); await until('window.unmountedDecision===false')
 await route('tasks'); await reloadApp(); await until('!!document.querySelector(".item-body")')
 await route('tasks'); await until('!!document.querySelector(".item-body")'); await evaluate('document.querySelector(".item-body").click()'); await until('!!document.querySelector(".item-dialog[open]")')
 await evaluate('document.querySelector(".editor-item-options").open=true')
 await click('.item-dialog','Delete item permanently'); await until('!!document.querySelector(".confirmation-dialog[open]")')
 await click('.confirmation-dialog','Cancel')
 assert.equal(writes.filter(w=>w.method==='DELETE').length,0)
 await click('.item-dialog','Delete item permanently'); await until('!!document.querySelector(".confirmation-dialog[open]")')
 await click('.confirmation-dialog','Delete permanently'); await until('document.querySelector(".item-dialog .inline-error")?.textContent.includes("Synthetic failure")')
 assert.ok(await evaluate('!!document.querySelector(".item-row")'))
 await shot('failed-deletion-mobile')
 failedDeletion=false
 await click('.item-dialog','Delete item permanently'); await until('!!document.querySelector(".confirmation-dialog[open]")')
 await click('.confirmation-dialog','Delete permanently'); await until('!document.querySelector(".item-dialog[open]") && !document.querySelector(".item-row")')
 assert.equal(writes.filter(w=>w.method==='DELETE').length,2)
 await route('tasks'); await reloadApp(); await until('!!document.querySelector(".item-body")')
 for(const width of [1440,820,390,360]) {
  await call('Emulation.setDeviceMetricsOverride',{width,height:width===360?640:900,deviceScaleFactor:1,mobile:width<600})
  for(const destination of ['overview','tasks','inbox','archive','routines','calendar','chat']) {
   await route(destination); await until(`document.querySelector('h1')?.textContent === ${JSON.stringify({overview:'Overview',tasks:'Tasks & notes',inbox:'Thought Inbox',archive:'Archive',routines:'Routines',calendar:'Calendar',chat:'AI Chat'}[destination])}`)
   assert.ok(await evaluate(`document.documentElement.scrollWidth <= ${width}+1`), `${destination} overflows at ${width}`)
   if(width===390 || width===1440) await shot(`${destination}-${width}`)
  }
 }
 await route('overview')
 await evaluate(`document.querySelector('.notification-bell').click()`)
 await until('!!document.querySelector(".notification-panel[data-open]")')
 await click('.notification-panel','Close notifications')
 assert.equal(await evaluate('document.activeElement.classList.contains("notification-bell")'),true)
 await call('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]})
 assert.equal(await evaluate(`getComputedStyle(document.querySelector('.button')).transitionDuration`),'0s')
 await click('body','Import screenshot'); await until('!!document.querySelector(".screenshot-picker")')
 await shot('import-mobile')

 // Restore real ChatPage state from synthetic API records, never a preview adapter.
 await evaluate(`(await import('/src/auth/workspace.js')).changeWorkspace('sqlite'); (await import('/src/utils/chat.js')).writeChatState('quick_capture.selected', ${JSON.stringify(temporaryId)}); (await import('/src/utils/chat.js')).writeChatState('selected', ${JSON.stringify(savedId)})`)
 await route('overview'); await reloadApp(); await until('!!document.querySelector(".chat-compact .chat-interaction")')
 await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
 await shot('expanded-capture-desktop')
 await fill('#quick-capture-message','A follow-up draft kept while collapsed')
 await click('body','Collapse Quick Capture'); await click('body','Expand Quick Capture')
 assert.equal(await evaluate('document.querySelector("#quick-capture-message").value'),'A follow-up draft kept while collapsed')
 await route('tasks'); assert.equal(await evaluate('document.querySelector("#quick-capture-message").value'),'A follow-up draft kept while collapsed')
 await route('overview'); await click('.topbar','Ask AI'); await until('!!document.querySelector(".assistant-panel .chat-interaction")')
 await shot('assistant-desktop')
 await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true})
 await until('document.querySelector(".assistant-panel").matches(":modal")')
 await shot('assistant-mobile')
 assert.ok(await evaluate('document.querySelector(".assistant-panel").getBoundingClientRect().right<=390'))
 await click('.assistant-panel','Close')
 await route(`chat/${savedId}`); await until('!!document.querySelector(".assistant-full .chat-interaction")'); await shot('approval-mobile')
 await call('Page.navigate',{url:'http://127.0.0.1:5189/home'}); await until('!!document.querySelector(".public-page")'); await shot('home-mobile')
 assert.ok(!writes.some(w=>!['/daily-brief','/items/9001','/settings'].includes(w.path)),JSON.stringify(writes))
 assert.equal(reactErrors.length,0,reactErrors.join('\n'))


 if(process.env.UI_FLUIDITY_REVIEW === '1') {
  await call('Page.navigate',{url:'http://127.0.0.1:5189/#overview'}); await until('!!document.querySelector(".chat-compact .chat-interaction")')
  await call('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'no-preference'}]})
  await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
  await evaluate(`window.captureNode=document.querySelector('.chat-compact .chat-messages');window.captureNode.scrollTo({top:10,behavior:'instant'});window.captureNode.dispatchEvent(new Event('scroll'));window.captureScroll=window.captureNode.scrollTop`)
  for(let i=0;i<3;i++) {
   await click('body','Collapse Quick Capture')
   await until('document.querySelector("#quick-capture-content").inert')
   assert.equal(await evaluate('document.querySelector(".chat-compact .chat-messages")===window.captureNode'),true)
   await click('body','Expand Quick Capture'); await until('!document.querySelector("#quick-capture-content").inert')
  }
  await until('document.querySelector(".chat-compact .chat-messages").scrollTop===window.captureScroll')
  await pointerClick('.topbar','Ask AI'); await until('document.querySelector(".assistant-panel").open')
  await evaluate(`document.querySelector('.assistant-panel textarea').focus();window.assistantNode=document.querySelector('.assistant-panel .chat-messages');window.assistantNode.scrollTo({top:15,behavior:'instant'});window.assistantNode.dispatchEvent(new Event('scroll'));window.assistantScroll=window.assistantNode.scrollTop`)
  await call('Emulation.setDeviceMetricsOverride',{width:820,height:1000,deviceScaleFactor:1,mobile:false})
  await until('document.querySelector(".assistant-panel").matches(":modal")')
  assert.ok(await evaluate('document.activeElement.matches(".assistant-panel textarea")'))
  for(let i=0;i<3;i++) {
   await click('.assistant-panel','Close'); await until('!document.querySelector(".assistant-panel").open')
   assert.ok(await evaluate('document.querySelector(".assistant-panel").inert'))
   assert.equal(await evaluate('document.querySelector(".assistant-panel .chat-messages")===window.assistantNode'),true)
   await pointerClick('.topbar','Ask AI'); await until('document.querySelector(".assistant-panel").open')
  }
  await shot('rapid-panel-reversal')
  await click('.assistant-panel','Close')
  // Exit never leaves the hidden notification panel interactive.
  await evaluate('document.querySelector(".notification-bell").click()'); await until('!!document.querySelector(".notification-panel[data-open]")')
  await click('.notification-panel','Close notifications')
  await until('document.querySelector(".notification-panel").inert && document.querySelector(".notification-panel").hidden')
  await route('tasks'); await until('!!document.querySelector(".task-check")')
  pauseTask=true
  const patchesBefore=writes.filter(w=>w.method==='PATCH').length
  await evaluate(`document.querySelector('.task-check').click();document.querySelector('.task-check').click();document.querySelector('.task-check').click()`)
  await until('!!document.querySelector(".task-check[aria-busy=true] .pending-ring")')
  await shot('task-saving')
  const taskDeadline=Date.now()+10000;while(!taskWaiters.length){if(Date.now()>taskDeadline)throw Error('Expected task update');await new Promise(r=>setTimeout(r,30))}
  assert.equal(writes.filter(w=>w.method==='PATCH').length,patchesBefore+1)
  pauseTask=false;for(const release of taskWaiters.splice(0))release()
  await until('!document.querySelector(".task-check[aria-busy=true]")')
  calendarFixture=true
  await route('calendar'); await until('!!document.querySelector(".calendar-event")')
  await shot('calendar-connected')
  pauseEvents=true; failEvents=true
  await click('.google-calendar','Refresh')
  await until('document.querySelector(".google-calendar").getAttribute("aria-busy")==="true"')
  assert.ok(await evaluate('!!document.querySelector(".calendar-event")'), 'Agenda retained while refreshing')
  await shot('calendar-refresh-pending')
  const deadline=Date.now()+10000;while(!eventWaiters.length){if(Date.now()>deadline)throw Error('Expected Calendar request');await new Promise(r=>setTimeout(r,30))}
  pauseEvents=false;for(const release of eventWaiters.splice(0))release()
  await until('document.querySelector(".google-calendar .inline-error")?.textContent.includes("Synthetic Calendar")')
  assert.ok(await evaluate('!!document.querySelector(".calendar-event")'), 'Failed refresh retains agenda')
  await shot('calendar-refresh-failed')
  failEvents=false
  await click('.google-calendar','Refresh');await until('document.querySelector(".google-calendar").getAttribute("aria-busy")==="false"')
  pauseEvents=true
  await fill('.calendar-controls input[type=date]','2026-12-20')
  await until('!document.querySelector(".calendar-event") && document.querySelector(".google-calendar").getAttribute("aria-busy")==="true"')
  const dateDeadline=Date.now()+10000;while(!eventWaiters.length){if(Date.now()>dateDeadline)throw Error('Expected date request');await new Promise(r=>setTimeout(r,30))}
  pauseEvents=false;for(const release of eventWaiters.splice(0))release()
  await until('document.querySelector(".google-calendar").getAttribute("aria-busy")==="false"')
  await fill('.calendar-controls input[type=date]','2026-12-18'); await until('!!document.querySelector(".calendar-event")')
  await click('.google-calendar','7 days'); await until('!!document.querySelector(".calendar-week-scroll")')
  await evaluate(`const grid=document.querySelector('.calendar-week-scroll');const event=document.querySelector('.calendar-week-event');if(event)grid.scrollTo({top:parseFloat(event.style.top)-100,behavior:'instant'})`); await shot('calendar-week-connected')
  await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true})
  assert.ok(await evaluate('document.documentElement.scrollWidth<=390'))
  await shot('calendar-week-mobile')
  await pointerClick('.topbar','Toggle navigation'); await until('document.querySelector(".nav-toggle").getAttribute("aria-expanded")==="true"')
  await pointerClick('.sidebar','Overview'); await until('document.querySelector("h1")?.textContent==="Overview" && document.querySelector(".nav-toggle").getAttribute("aria-expanded")==="false"')
  await call('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]})
  assert.equal(await evaluate('getComputedStyle(document.querySelector(".assistant-panel")).transitionDuration'),'0s')
  console.log('PASS: fluidity: repeated capture/panel reversals, retained transcript DOM/scroll, responsive composer focus, inert exits, one request for rapid task clicks, Calendar pending/failure retention and connected week grid.')
 }

 if(process.env.UI_SETTINGS_REVIEW === '1') {
  await call('Page.navigate',{url:'http://127.0.0.1:5189/#settings'});await until('!!document.querySelector(".settings-layout") && !document.querySelector(".settings-content fieldset").disabled')
  const select=async(label,value)=>{await evaluate(`(()=>{const label=[...document.querySelectorAll('.settings-content label')].find(n=>n.textContent.startsWith(${JSON.stringify(label)}));const node=label.querySelector('select');node.value=${JSON.stringify(value)};node.dispatchEvent(new Event('change',{bubbles:true}))})()`)}
  await select('Appearance','dark');await click('.settings-content','Save preferences');await until('document.documentElement.dataset.appearance==="dark"')
  await shot('settings-dark')
  await click('.settings-nav','Tasks & Organization')
  await select('Default placement','on_horizon');await fill('.settings-content input[type=number]','14')
  await click('.settings-content','Save preferences');await until('document.querySelector(".settings-content [role=status]")?.textContent==="Preferences saved."')
  assert.equal(preferenceRecord.values.upcoming_window_days,14)
  await reloadApp();await until('!!document.querySelector(".settings-content input[type=number]")')
  assert.equal(await evaluate('document.querySelector(".settings-content input[type=number]").value'),'14')
  await fill('.settings-content input[type=number]','21')
  await route('tasks');await route('settings');await until('!!document.querySelector(".settings-content input[type=number]")')
  assert.equal(await evaluate('document.querySelector(".settings-content input[type=number]").value'),'21')
  preferenceRecord.revision++
  await click('.settings-content','Save preferences');await until('document.querySelector(".settings-content .inline-error")?.textContent.includes("another device")')
  assert.equal(await evaluate('document.querySelector(".settings-content input[type=number]").value'),'21')
  await click('.settings-content','Load latest settings');await until('!!document.querySelector(".confirmation-dialog[open]")')
  await click('.confirmation-dialog','Discard and continue');await until('document.querySelector(".settings-content input[type=number]").value==="14"')
  await click('.settings-nav','Appearance');await select('Motion','reduce');await click('.settings-content','Save preferences');await until('document.documentElement.dataset.motion==="reduce"')
  assert.equal(await evaluate('getComputedStyle(document.querySelector(".settings-nav .button")).transitionDuration'),'0s')
  await select('Appearance','system');await click('.settings-content','Save preferences')
  await call('Emulation.setEmulatedMedia',{features:[{name:'prefers-color-scheme',value:'dark'}]});await until('document.documentElement.dataset.appearance==="dark"')
  await call('Emulation.setEmulatedMedia',{features:[{name:'prefers-color-scheme',value:'light'}]});await until('document.documentElement.dataset.appearance==="light"')
  await select('Appearance','dark');await click('.settings-content','Save preferences');await until('document.documentElement.dataset.appearance==="dark"')
  for(const width of [1440,820,390,360]){
   await call('Emulation.setDeviceMetricsOverride',{width,height:844,deviceScaleFactor:1,mobile:width<600})
   for(const label of ['Appearance','Tasks & Organization','Notifications & Reminders','Calendar & Scheduling','AI Assistant','Account & Data']){
    await click('.settings-nav',label)
    assert.ok(await evaluate(`document.documentElement.scrollWidth<=${width}`),label+' fits '+width)
   }
   if(width===390){await click('.settings-nav','Appearance');await shot('settings-mobile')}
  }
  await click('.topbar','Toggle navigation');await until('document.querySelector(".nav-toggle").getAttribute("aria-expanded")==="true"')
  await click('nav','Settings');await until('!!document.querySelector(".settings-layout")')
  await route('tasks');await until('[...document.querySelectorAll("button")].some(b=>b.textContent==="Create Task")');await click('body','Create Task');await until('!!document.querySelector(".item-dialog[open]")')
  assert.equal(await evaluate('document.querySelector(".item-dialog select").value'),'on_horizon')
  assert.equal(await evaluate('getComputedStyle(document.querySelector(".dialog-header")).backgroundColor'),await evaluate('getComputedStyle(document.querySelector(".item-dialog")).backgroundColor')); await shot('settings-dark-editor');await click('.item-dialog','Cancel')
  await route('overview');await click('.topbar','Ask AI');await until('document.querySelector(".assistant-panel").open');assert.equal(await evaluate('getComputedStyle(document.querySelector(".assistant-panel .chat-composer")).backgroundColor'),await evaluate('getComputedStyle(document.querySelector(".assistant-panel")).backgroundColor')); await shot('settings-dark-assistant');await click('.assistant-panel','Close')
  await call('Page.navigate',{url:'http://127.0.0.1:5189/home'});await until('!!document.querySelector(".public-page")')
  assert.equal(await evaluate('document.documentElement.dataset.appearance'),'dark');await shot('settings-dark-public')
  console.log('PASS: Settings saves/reload, draft retention, stale revision recovery, default placement, system/dark/light/reduced motion, all six categories at four widths; synthetic backend only.')
 }

 if(process.env.UI_SETTINGS_REFINEMENT === '1') {
  calendarFixture=true
  await call('Page.navigate',{url:'http://127.0.0.1:5189/#settings'});await until('!!document.querySelector(".settings-layout") && !document.querySelector(".settings-content fieldset").disabled')
  const choose=async(scope,label,value)=>evaluate(`(()=>{const l=[...document.querySelectorAll(${JSON.stringify(scope+' label')})].find(n=>n.textContent.startsWith(${JSON.stringify(label)}));if(!l)throw Error('Missing field '+${JSON.stringify(label)});const n=l.querySelector('select');n.value=${JSON.stringify(value)};n.dispatchEvent(new Event('change',{bubbles:true}))})()`)
  await click('.settings-nav','Notifications & Reminders');await until('document.body.textContent.includes("No reminder rules yet")')
  await choose('.settings-content','Remind me before','30');await choose('.settings-content','Local hour for date-only','8')
  await click('.settings-content','Save preferences');await until('document.querySelector(".settings-content button[type=submit]").disabled && !document.querySelector(".settings-content fieldset").disabled')
  assert.equal(preferenceRecord.values.reminder_offset_minutes,30);assert.equal(preferenceRecord.values.reminder_date_hour,8)
  await click('.settings-nav','Calendar & Scheduling');await until('!!document.querySelector(".google-calendar select")')
  await fill('.settings-content input[type=number]','45');await click('.settings-content','Save preferences');await until('document.querySelector(".settings-content button[type=submit]").disabled && !document.querySelector(".settings-content fieldset").disabled')
  failCalendarSave=true
  await choose('.google-calendar','Preferred writable calendar','fixture-second')
  await until('document.querySelector(".google-calendar .inline-error")?.textContent.includes("Synthetic calendar preference")')
  assert.equal(await evaluate('document.querySelector(".google-calendar select").value'),'fixture-calendar')
  assert.equal(savedCalendarId,'fixture-calendar')
  failCalendarSave=false
  await choose('.google-calendar','Preferred writable calendar','fixture-second')
  await until('document.querySelector(".google-calendar [role=status]")?.textContent.includes("Preferred calendar saved")')
  assert.equal(savedCalendarId,'fixture-second')
  await reloadApp();await until('document.querySelector(".google-calendar select")?.value==="fixture-second"')
  await click('.settings-nav','AI Assistant');await choose('.settings-content','Communication tone','direct');await choose('.settings-content','Response detail','concise')
  await click('.settings-content','Save preferences');await until('document.querySelector(".settings-content button[type=submit]").disabled && !document.querySelector(".settings-content fieldset").disabled')
  assert.equal(preferenceRecord.values.assistant_tone,'direct')
  // Explicit reload exposes loading state before a simulated remote-device update.
  holdSettings=true
  await click('.settings-content','Reload settings');await until('document.querySelector(".settings-content fieldset").disabled')
  holdSettings=false;for(const release of settingsWaiters.splice(0))release()
  await until('!document.querySelector(".settings-content fieldset").disabled')
  preferenceRecord={values:{...preferenceRecord.values,response_style:'detailed'},revision:preferenceRecord.revision+1}
  // Advance only Date.now for the documented focus refresh throttle, not event dates.
  await evaluate(`window.actualNow=Date.now;Date.now=()=>window.actualNow()+16000;window.dispatchEvent(new Event('focus'))`)
  await until('[...document.querySelectorAll(".settings-content select")].some(n=>n.value==="detailed")')
  await evaluate('Date.now=window.actualNow')
  // Dirty fields survive a remote refresh; original revision still rejects overwrite.
  await choose('.settings-content','Communication tone','supportive')
  preferenceRecord={values:{...preferenceRecord.values,response_style:'balanced'},revision:preferenceRecord.revision+1}
  await evaluate(`Date.now=()=>window.actualNow()+32000;window.dispatchEvent(new Event('focus'))`)
  const pollDeadline=Date.now()+10000;while(!await evaluate(`(await import('/src/settings/state.js')).currentPreferences().response_style==='balanced'`)){if(Date.now()>pollDeadline)throw Error('Expected remote preference refresh');await new Promise(r=>setTimeout(r,30))}
  await evaluate('Date.now=window.actualNow')
  assert.equal(await evaluate('document.querySelector(".settings-content select").value'),'supportive')
  await click('.settings-content','Save preferences');await until('document.querySelector(".settings-content .inline-error")?.textContent.includes("another device")')
  await click('.settings-content','Load latest settings');await until('!!document.querySelector(".confirmation-dialog[open]")');await click('.confirmation-dialog','Discard and continue');await until('!document.querySelector(".confirmation-dialog")')
  // The saved duration changes a new form, never an existing provider interval.
  await route('calendar');await until('!![...document.querySelectorAll("button")].find(n=>n.textContent==="New event"&&!n.disabled)')
  await click('.google-calendar','New event');await until('!!document.querySelector(".calendar-event-dialog[open]")')
  const duration=await evaluate(`(()=>{const x=[...document.querySelectorAll('.calendar-event-dialog input[type="datetime-local"]')].map(n=>new Date(n.value));return (x[1]-x[0])/60000})()`)
  assert.equal(duration,45)
  await shot('refined-new-event');await click('.calendar-event-dialog','Close event')
  for(const mode of ['light','dark']) {
   await route('settings');await click('.settings-nav','Appearance');await choose('.settings-content','Appearance',mode)
   const isDirty=await evaluate('!document.querySelector(".settings-content button[type=submit]").disabled')
   if(isDirty)await click('.settings-content','Save preferences')
   await until(`document.documentElement.dataset.appearance===${JSON.stringify(mode)}`)
   for(const width of [1440,820,390,360]) {
    await call('Emulation.setDeviceMetricsOverride',{width,height:width<600?844:1000,deviceScaleFactor:1,mobile:width<600})
    for(const routeName of ['overview','tasks','inbox','routines','calendar','chat','archive','settings']) {
     await route(routeName);await until(`document.querySelector('h1')?.textContent===${JSON.stringify({overview:'Overview',tasks:'Tasks & notes',inbox:'Thought Inbox',routines:'Routines',calendar:'Calendar',chat:'AI Chat',archive:'Archive',settings:'Settings'}[routeName])}`)
     assert.ok(await evaluate(`document.documentElement.scrollWidth<=${width}`),mode+' '+routeName+' '+width)
     if([1440,390].includes(width)&&['overview','calendar','chat','settings'].includes(routeName))await shot('refined-'+mode+'-'+routeName+'-'+width)
    }
   }
  }
  assert.ok(!writes.some(w=>/^\/calendar\/.*\/events/.test(w.path)&&w.method!=='GET'),'No calendar event mutations')
  assert.equal(reactErrors.length,0,reactErrors.join('\n'))
  console.log('PASS: refinement defaults/save/reload, calendar-save rollback/persistence, focus refresh with draft conflicts, new-event duration, eight routes in both themes at four widths; no provider writes.')
 }
 if(process.env.UI_THEME_AUDIT === '1') {
  await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
  await route('settings');await click('.settings-nav','Appearance')
  assert.equal(await evaluate('document.documentElement.dataset.appearance'),'dark')
  const selectedAppearance=await evaluate('document.querySelector(".settings-content select").value')
  const chooseAppearance=async value=>evaluate(`(()=>{const n=document.querySelector('.settings-content select');n.value=${JSON.stringify(value)};n.dispatchEvent(new Event('change',{bubbles:true}))})()`)
  await chooseAppearance('light');await until('!document.querySelector(".settings-content button[type=submit]").disabled')
  assert.equal(await evaluate('document.querySelector(".settings-save-state").textContent'),'Unsaved changes')
  await chooseAppearance(selectedAppearance);await until('document.querySelector(".settings-content button[type=submit]").disabled')
  assert.equal(await evaluate('getComputedStyle(document.querySelector(".settings-nav button:not([aria-current])")).backgroundColor'),'rgba(0, 0, 0, 0)')
  await shot('charcoal-settings')
  await route('overview');await call('DOM.enable');await call('CSS.enable')
  const documentNode=await call('DOM.getDocument')
  const {nodeId}=await call('DOM.querySelector',{nodeId:documentNode.root.nodeId,selector:'.notification-bell'})
  await call('CSS.forcePseudoState',{nodeId,forcedPseudoClasses:['hover']})
  assert.equal(await evaluate('getComputedStyle(document.querySelector(".notification-bell")).color'),'rgb(232, 236, 233)')
  assert.equal(await evaluate('getComputedStyle(document.querySelector(".notification-bell svg")).stroke'),'rgb(232, 236, 233)')
  await call('CSS.forcePseudoState',{nodeId,forcedPseudoClasses:['focus-visible']})
  assert.equal(await evaluate('getComputedStyle(document.querySelector(".notification-bell")).outlineStyle'),'solid')
  await call('CSS.forcePseudoState',{nodeId,forcedPseudoClasses:[]})
  await click('.topbar','Notifications, 0 unread');await until('!!document.querySelector(".notification-panel:not([hidden])")');await shot('charcoal-notifications');await click('.notification-panel','Close notifications')
  await click('.topbar','Ask AI');await until('!!document.querySelector(".assistant-panel[open]")');await shot('charcoal-assistant');await click('.assistant-panel','Close')
  for(const width of [1440,390]) {
   await call('Emulation.setDeviceMetricsOverride',{width,height:width===390?844:1000,deviceScaleFactor:1,mobile:width===390})
   await route('tasks');await click('body','Create Task');await until('!!document.querySelector(".item-dialog[open]")');await shot('charcoal-task-editor-'+width);await click('.item-dialog','Cancel')
   await route('routines');await click('body','New routine');await until('!!document.querySelector(".item-dialog[open]")');await shot('charcoal-routine-editor-'+width);await click('.item-dialog','Cancel')
   await evaluate(`window.themeDecision=null;import('/src/utils/confirmAction.jsx').then(m=>m.requestConfirmation('Delete a synthetic record?').then(v=>window.themeDecision=v))`)
   await until('!!document.querySelector(".confirmation-dialog[open]")');await shot('charcoal-confirmation-'+width);await click('.confirmation-dialog','Cancel');await until('window.themeDecision===false')
  }
  console.log('PASS: theme control states, inherited icon hover color, visible focus, transparent inactive Settings categories, edit/revert disables Save, notification/assistant/task/routine/confirmation surfaces; synthetic fixtures only.')
 }
 if(process.env.UI_OPTIONAL_THEMES === '1') {
  await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
  await route('settings');await click('.settings-nav','Appearance')
  const chooseTheme=async appearance=>{
   await evaluate(`(()=>{const n=document.querySelector('.settings-content select');n.value=${JSON.stringify(appearance)};n.dispatchEvent(new Event('change',{bubbles:true}))})()`)
   await click('.settings-content','Save preferences')
   await until(`document.documentElement.dataset.theme===${JSON.stringify(appearance)} && !document.querySelector('.settings-content fieldset').disabled`)
  }
  for(const appearance of ['editorial','precision','ambient']) {
   await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false})
   await route('settings');await click('.settings-nav','Appearance')
   await click('.topbar','Ask AI');await until('!!document.querySelector(".assistant-panel .chat-interaction")')
   await fill('.assistant-panel .chat-composer textarea','Keep this ongoing conversation and draft')
   await evaluate('void(window.optionalChatNode=document.querySelector(".assistant-panel .chat-messages"))')
   const before=writes.filter(w=>w.path.includes('/chat')).length
   await chooseTheme(appearance)
   assert.equal(preferenceRecord.values.appearance,appearance)
   assert.equal(await evaluate('window.optionalChatNode===document.querySelector(".assistant-panel .chat-messages")'),true)
   assert.equal(await evaluate('document.querySelector(".assistant-panel .chat-composer textarea").value'),'Keep this ongoing conversation and draft')
   assert.equal(writes.filter(w=>w.path.includes('/chat')).length,before)
   await shot('optional-'+appearance+'-assistant');await click('.assistant-panel','Close')
   await reloadApp();await until(`document.documentElement.dataset.theme===${JSON.stringify(appearance)} && !!document.querySelector('.settings-layout')`)
   for(const width of [1440,820,390,360]) {
    await call('Emulation.setDeviceMetricsOverride',{width,height:width<600?844:1000,deviceScaleFactor:1,mobile:width<600})
    for(const routeName of ['overview','tasks','inbox','routines','calendar','chat','archive','settings']) {
     await route(routeName);await until(`document.querySelector('h1')?.textContent===${JSON.stringify({overview:'Overview',tasks:'Tasks & notes',inbox:'Thought Inbox',routines:'Routines',calendar:'Calendar',chat:'AI Chat',archive:'Archive',settings:'Settings'}[routeName])}`)
     assert.ok(await evaluate(`document.documentElement.scrollWidth<=${width}`),appearance+' '+routeName+' '+width)
     if([1440,390].includes(width)&&['overview','calendar','chat'].includes(routeName))await shot('optional-'+appearance+'-'+routeName+'-'+width)
    }
   }
   await route('tasks');await click('body','Create Task');await until('!!document.querySelector(".item-dialog[open]")');await shot('optional-'+appearance+'-editor');await click('.item-dialog','Cancel')
   await route('routines');await click('body','New routine');await until('!!document.querySelector(".item-dialog[open]")');await shot('optional-'+appearance+'-routine');await click('.item-dialog','Cancel')
  }
  assert.ok(!writes.some(w=>/^\/calendar\/.*\/events/.test(w.path)&&w.method!=='GET'))
  for(const appearance of ['editorial','precision','ambient']) {
   for(const width of [1440,390]) {
    await call('Emulation.setDeviceMetricsOverride',{width,height:844,deviceScaleFactor:1,mobile:width<600})
    for(const path of ['/home','/signin']) {
     await call('Page.navigate',{url:'http://127.0.0.1:5190'+path})
     await until(path==='/signin'?'!!document.querySelector("#auth-email")':'!!document.querySelector(".public-page")')
     await evaluate(`(await import('/src/settings/state.js')).applyPreferences({appearance:${JSON.stringify(appearance)}})`)
     assert.ok(await evaluate(`document.documentElement.scrollWidth<=${width}`))
     await shot('optional-'+appearance+'-'+path.slice(1)+'-'+width)
    }
   }
  }
  console.log('PASS: three optional themes save/reload, eight routes at four widths, live conversation DOM/draft/pending review retained during switching, task/routine dialogs, public/auth pages; synthetic API only, no provider writes.')
 }
 if(process.env.UI_AUTH_REVIEW === '1') {
  for(const width of [1440,820,390,360]) {
   await call('Emulation.setDeviceMetricsOverride',{width,height:844,deviceScaleFactor:1,mobile:width<600})
   for(const path of ['/home','/privacy','/terms','/signin','/signup']) {
    await call('Page.navigate',{url:'http://127.0.0.1:5190'+path})
    await until(path==='/signin'||path==='/signup'?'!!document.querySelector("#auth-email")':'!!document.querySelector(".public-page")')
    assert.ok(await evaluate(`document.documentElement.scrollWidth<=${width}`), `${path} fits ${width}`)
    for(const appearance of ['light','dark']) {
     await evaluate(`(await import('/src/settings/state.js')).applyPreferences({appearance:${JSON.stringify(appearance)}})`)
     if(width===390 || width===1440) await shot(`${path.slice(1)}-${appearance}-${width}`)
    }
   }
  }
  console.log('PASS: public homepage, legal pages, sign-in and registration at four widths using local placeholder Supabase configuration. No real sign-in attempted.')
 }
 console.log('PASS: actual App, dirty draft kept/discarded, Escape/focus return, duplicate/abort/navigation/account cancellation, seven routes at four widths, notification focus, reduced motion; cancelled deletion sends zero writes; one mocked failed deletion and one explicitly retried success; no backend/provider requests.')
}
console.log('Captured actual App with intercepted synthetic API responses. Phase:',phase)
socket.close()
await browserCall('Target.disposeBrowserContext',{browserContextId})
browser.close()


