import { readFileSync } from 'node:fs'
import { eventForm } from '../src/utils/calendar.js'
import { newReminderTiming } from '../src/settings/state.js'
import { withTaskOptions } from '../src/utils/priorities.js'
import { deadlineState } from '../src/utils/items.js'
import { dailyBrief } from '../src/utils/dailyBrief.js'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { applyPreferences, currentPreferences, clearAccountPreferences, defaults, initializeAppearance } from '../src/settings/state.js'
import { bindChatState } from '../src/utils/chat.js'
import { changeWorkspace } from '../src/auth/workspace.js'

test('account preferences and unsaved settings drafts remain isolated',()=>{
 changeWorkspace('settings-owner-a');const a=bindChatState()
 a.write('preferences',{...defaults,upcoming_window_days:14})
 a.write('settings.draft',{values:{...defaults,response_style:'concise'},revision:4})
 changeWorkspace('settings-owner-b');const b=bindChatState()
 assert.equal(b.read('preferences'),null);assert.equal(b.read('settings.draft'),null)
 a.write('preferences',{...defaults,upcoming_window_days:1})
 assert.equal(b.read('preferences'),null)
 changeWorkspace('settings-owner-a');assert.equal(bindChatState().read('preferences').upcoming_window_days,14)
 assert.equal(bindChatState().read('settings.draft').revision,4)
})
test('clearing account context removes organization preferences without erasing device appearance',()=>{
 applyPreferences({...defaults,appearance:'dark',organization_timezone:'Pacific/Kiritimati',upcoming_window_days:21})
 clearAccountPreferences()
 assert.equal(currentPreferences().appearance,'dark')
 assert.equal(currentPreferences().organization_timezone,null)
 assert.equal(currentPreferences().upcoming_window_days,7)
 applyPreferences(defaults)
})

test('organization timezone also governs task badges and fallback brief day boundaries',()=>{
 applyPreferences({...defaults,organization_timezone:'Pacific/Kiritimati'})
 const now=new Date('2026-12-09T17:00:00Z'), task={id:91,type:'task',section:'in_focus',due_date:'2026-12-09'}
 assert.equal(deadlineState(task,now),'Overdue')
 assert.equal(dailyBrief([task],now).today,'2026-12-10')
 assert.equal(dailyBrief([task],now).overdue,1)
 applyPreferences(defaults)
})

test('new event duration and reminder defaults are applied without changing saved schedules',()=>{
 applyPreferences({...defaults,event_duration_minutes:45,reminder_offset_minutes:30,reminder_date_hour:8})
 const form=eventForm(null,'2026-12-21')
 assert.equal((new Date(form.end)-new Date(form.start))/60000,45)
 const reminder=newReminderTiming('America/New_York')
 assert.equal(reminder.enabled,false);assert.equal(reminder.offset_minutes,30);assert.equal(reminder.date_hour,8)
 const original={title:'Saved interval',start:{dateTime:'2026-12-21T14:00:00-05:00'},end:{dateTime:'2026-12-21T16:00:00-05:00'}}
 const saved=eventForm(original)
 assert.equal((new Date(saved.end)-new Date(saved.start))/60000,120)
 applyPreferences(defaults)
})
test('explicit original-order selection survives a task filter change',()=>{
 assert.equal(withTaskOptions('tasks/in_focus',{sort:'default'},true),'tasks/in_focus?sort=default')
 assert.equal(withTaskOptions('tasks/in_focus',{sort:'default'}),'tasks/in_focus')
})
test('dark theme token text and focus pairs have readable contrast',()=>{
 const css=readFileSync(new URL('../src/theme.css',import.meta.url),'utf8').split(':root[data-appearance=dark]')[1]
 const token=name=>css.match(new RegExp('--'+name+':\\s*(#[0-9a-f]{6})'))[1]
 const light=hex=>{const rgb=hex.slice(1).match(/../g).map(v=>parseInt(v,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);return rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722}
 const ratio=(a,b)=>{const x=light(a),y=light(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)}
 for(const surface of ['canvas','surface','surface-raised','surface-inset']){
  assert.ok(ratio(token('ink'),token(surface))>=4.5,surface+' body text')
  assert.ok(ratio(token('secondary-ink'),token(surface))>=4.5,surface+' secondary text')
 }
 assert.ok(ratio(token('accent-fill'),token('on-accent'))>=4.5)
 assert.ok(ratio(token('control-border'),token('surface-inset'))>=3)
 assert.ok(ratio(token('focus-ring'),token('surface-raised'))>=3)
 for(const background of ['canvas','surface','surface-raised','input-surface']) {
  assert.ok(ratio(token('icon'),token(background))>=3,background+' icon')
  assert.ok(ratio(token('control-border'),token(background))>=3,background+' input boundary')
 }
 assert.ok(ratio(token('calendar-event-ink'),token('calendar-event-surface'))>=4.5)
 assert.ok(ratio(token('selected-border'),token('interaction-selected'))>=3)
})

test('theme palette is centralized and icon strokes inherit their control state',()=>{
 const main=readFileSync(new URL('../src/main.jsx',import.meta.url),'utf8')
 assert.ok(main.indexOf("import './theme.css'")>main.indexOf("import './ui-polish.css'"))
 const adapters=readFileSync(new URL('../src/settings/dark.css',import.meta.url),'utf8')
 assert.doesNotMatch(adapters,/#[0-9a-f]{3,8}\b/i)
 const icon=readFileSync(new URL('../src/components/Icon.jsx',import.meta.url),'utf8')
 assert.match(icon,/stroke="currentColor"/)
 assert.match(adapters,/\.deadline-badge\.overdue[^}]+var\(--warning\)/)
})

test('optional appearance palettes meet text, focus and meaningful boundary contrast',()=>{
 const css=readFileSync(new URL('../src/theme.css',import.meta.url),'utf8')
 const luminance=hex=>{const c=hex.slice(1).match(/../g).map(v=>parseInt(v,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);return c[0]*.2126+c[1]*.7152+c[2]*.0722}
 const ratio=(a,b)=>{const x=luminance(a),y=luminance(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)}
 const declarations=block=>Object.fromEntries([...block.matchAll(/--([a-z-]+):\s*([^;]+);/g)].map(m=>[m[1],m[2].trim()]))
 for(const appearance of ['editorial','precision','ambient']) {
  const block=css.split(':root[data-theme='+appearance+'] {')[1].split('}')[0]
  const values=declarations(block)
  const token=name=>values[name]?.startsWith('var(')?token(values[name].slice(6,-1)):values[name]
  for(const surface of ['canvas','surface','surface-raised','surface-inset','input-surface']) {
   for(const text of ['ink','secondary-ink','icon'])assert.ok(ratio(token(text),token(surface))>=4.5,appearance+' '+text+' '+surface)
   assert.ok(ratio(token('control-border'),token(surface))>=3,appearance+' boundary '+surface)
   assert.ok(ratio(token('focus-ring'),token(surface))>=3,appearance+' focus '+surface)
  }
  assert.ok(ratio(token('on-accent'),token('accent-fill'))>=4.5,appearance+' primary')
  assert.ok(ratio(token('calendar-event-ink'),token('calendar-event-surface'))>=4.5,appearance+' event')
  assert.ok(ratio(token('warning'),token('warning-surface'))>=4.5,appearance+' warning')
  assert.ok(ratio(token('danger'),token('danger-surface'))>=4.5,appearance+' error')
 }
})

test('optional appearance selection does not change organization or assistant preferences',()=>{
 for(const appearance of ['editorial','precision','ambient']) {
  applyPreferences({...defaults,appearance,default_placement:'inbox',response_style:'concise'})
  assert.equal(currentPreferences().appearance,appearance)
  assert.equal(currentPreferences().default_placement,'inbox')
  assert.equal(currentPreferences().response_style,'concise')
 }
 applyPreferences(defaults)
})

test('optional appearance cache restores the palette without resetting application state',()=>{
 const names=['document','matchMedia','localStorage','requestAnimationFrame']
 const original=Object.fromEntries(names.map(name=>[name,Object.getOwnPropertyDescriptor(globalThis,name)]))
 const memory=new Map(), frames=[]
 try {
  Object.defineProperty(globalThis,'document',{configurable:true,value:{documentElement:{dataset:{}}}})
  Object.defineProperty(globalThis,'matchMedia',{configurable:true,value:()=>({matches:false,addEventListener(){},removeEventListener(){}})})
  Object.defineProperty(globalThis,'localStorage',{configurable:true,value:{getItem:k=>memory.get(k),setItem:(k,v)=>memory.set(k,v)}})
  Object.defineProperty(globalThis,'requestAnimationFrame',{configurable:true,value:f=>frames.push(f)})
  for(const appearance of ['editorial','precision','ambient']) {
   applyPreferences({...defaults,appearance})
   assert.equal(document.documentElement.dataset.theme,appearance)
   assert.equal(document.documentElement.dataset.appearance,appearance==='ambient'?'dark':'light')
   const dispose=initializeAppearance();dispose()
   assert.equal(currentPreferences().appearance,appearance)
   assert.equal(document.documentElement.dataset.theme,appearance)
  }
  applyPreferences(defaults)
  assert.equal(document.documentElement.dataset.theme,undefined)
  while(frames.length)frames.shift()()
  assert.equal(document.documentElement.dataset.themeSwitching,undefined)
 } finally {
  for(const name of names) {if(original[name])Object.defineProperty(globalThis,name,original[name]);else delete globalThis[name]}
  applyPreferences(defaults)
 }
})
