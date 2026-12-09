import assert from 'node:assert/strict'
import { before, after, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { scheduleForm, schedulePayload } from '../src/utils/dates.js'
import { changeScheduleMode, expectedPlacement, manualCreateBody, scheduleErrors } from '../src/utils/itemEditor.js'

const policy={today:'2026-12-09',upcoming_window_days:7,timezone:'America/New_York'}
const draft=(extra={})=>({title:' Caliper review ',description:'Notes kept',type:'task',section:'in_focus',sectionMode:'automatic',priority:'high',schedule:scheduleForm(),recurrence:null,notification:{enabled:false,offset_minutes:0,date_hour:9,timezone:'America/New_York'},...extra})
const preview=(extra={})=>expectedPlacement({section:'in_focus',type:'task',mode:'automatic',schedule:scheduleForm({due_date:'2026-12-23'}),item:{},policy,...extra})
let server, Editor, Fields, Archive, Import
before(async()=>{
  server=await createServer({server:{middlewareMode:true,watch:null,ws:false}})
  Editor=(await server.ssrLoadModule('/src/components/ItemEditor.jsx')).default
  Fields=(await server.ssrLoadModule('/src/components/ScheduleFields.jsx')).default
  Archive=(await server.ssrLoadModule('/src/components/ArchiveList.jsx')).default
  Import=(await server.ssrLoadModule('/src/components/ScreenshotImport.jsx')).default
})
after(async()=>{await server?.close()})

test('title-only and scheduled creates preserve explicit placement and priority',()=>{
  assert.equal(manualCreateBody(draft()).section_mode,'automatic')
  assert.equal(manualCreateBody(draft()).title,'Caliper review')
  const schedule=scheduleForm({due_date:'2026-12-23'})
  const body=manualCreateBody(draft({schedule,sectionMode:'manual'}))
  assert.equal(body.section_mode,'manual');assert.equal(body.section,'in_focus');assert.equal(body.priority,'high')
  assert.equal(body.due_date,'2026-12-23');assert.equal(body.due_at,null)
  assert.equal(preview(),'on_horizon');assert.equal(preview({mode:'manual'}),'in_focus')
})

test('automatic preview uses the server window and timezone, and never guesses missing policy',()=>{
  assert.equal(preview({schedule:scheduleForm({due_date:'2026-12-16'})}),'in_focus')
  assert.equal(preview({schedule:scheduleForm({due_date:'2026-12-16'}),policy:{...policy,upcoming_window_days:3}}),'on_horizon')
  assert.equal(preview({policy:null}),null)
  assert.equal(preview({schedule:scheduleForm()}),'in_focus')
  assert.equal(preview({schedule:scheduleForm({due_window_start:'2026-12-23',due_window_end:'2026-12-30'})}),'in_focus')
  assert.equal(preview({schedule:scheduleForm({due_at:'2026-12-17T02:00:00Z'})}),'in_focus') // Still Dec 16 Eastern.
})

test('date-only to timed carries its date, requires a time, and retains compatible drafts',()=>{
  const original=scheduleForm({due_date:'2026-12-23',due_text:'Before the lab closes'})
  const timed=changeScheduleMode(original,'exact')
  assert.equal(timed.instant,'2026-12-23T')
  assert.match(scheduleErrors(timed).instantTime,/Choose a time/)
  assert.throws(()=>schedulePayload(timed),/valid date and time/)
  timed.instant+='15:00'
  assert.deepEqual(scheduleErrors(timed),{})
  const dateOnly=changeScheduleMode(timed,'date')
  assert.equal(dateOnly.date,'2026-12-23');assert.equal(dateOnly.text,original.text)
  assert.equal(changeScheduleMode(dateOnly,'exact').instant,timed.instant)
  assert.equal(changeScheduleMode(dateOnly,'none').date,'2026-12-23')
})

test('missing conditional fields and reversed windows have persistent field errors',()=>{
  assert.ok(scheduleErrors({...scheduleForm(),mode:'date'}).date)
  const errors=scheduleErrors({...scheduleForm(),mode:'window',start:'2026-12-23',end:'2026-12-22'})
  assert.ok(errors.start);assert.ok(errors.end)
  const html=renderToStaticMarkup(createElement(Fields,{value:{...scheduleForm(),mode:'date'},errors:{date:'Choose a deadline date.'},onChange(){}}))
  assert.match(html,/Date \(required\)/);assert.match(html,/aria-invalid="true"/);assert.match(html,/Choose a deadline date/)
})

test('recurrence is authoritative and disabled alerts do not silently create rules',()=>{
  const recurrence={frequency:'weekly',start_date:'2026-12-23',scheduled_time:null,weekdays:[],timezone:'America/New_York'}
  const body=manualCreateBody(draft({schedule:scheduleForm({due_date:'2026-12-25'}),recurrence}))
  assert.deepEqual(body.recurrence_schedule,recurrence);assert.equal('due_date' in body,false);assert.equal('notification' in body,false)
  const enabled=manualCreateBody(draft({recurrence,notification:{enabled:true,offset_minutes:0,date_hour:9,timezone:'UTC'}}))
  assert.equal(enabled.notification.timezone,'America/New_York');assert.equal(enabled.notification.enabled,true)
  assert.equal(preview({recurrence}),null)
})

test('Create and Edit share the primary field order, schedule group and linked footer form',()=>{
  for(const item of [{title:'',type:'task',section:'in_focus',section_mode:'automatic'},{id:1,title:'Saved task',type:'task',section:'on_horizon',section_mode:'manual',revision:'v1'}]){
    const html=renderToStaticMarkup(createElement(Editor,{item,onClose(){},onCreate(){},onSave(){}}))
    assert.ok(html.indexOf('Title (required)')<html.indexOf('Description'))
    assert.ok(html.indexOf('Description')<html.indexOf('Placement'))
    assert.ok(html.indexOf('Placement')<html.indexOf('aria-label="Schedule"'))
    assert.match(html,/Automatic placement/);assert.match(html,/item-editor-actions/)
    assert.equal(html.match(/<form id="([^"]+)"/)[1],html.match(/type="submit" form="([^"]+)"/)[1])
    if(item.id)assert.match(html,/Reset to automatic/)
  }
})

test('empty Archive explains its purpose and offers tasks; filtered emptiness offers recovery',()=>{
  const props={items:[],busyIds:new Set(),onSelect(){},onRestore(){},onDelete(){}}
  const empty=renderToStaticMarkup(createElement(Archive,props))
  assert.match(empty,/Nothing archived yet/);assert.match(empty,/href="#tasks"/);assert.doesNotMatch(empty,/archive-toolbar/)
  const filtered=renderToStaticMarkup(createElement(Archive,{...props,query:'gauge',hasArchivedItems:true,onClearSearch(){}}))
  assert.match(filtered,/Clear search/);assert.match(filtered,/No matching archived items/)
})

test('import offers a styled accessible chooser with adjacent limits and processing disclosure',()=>{
  const html=renderToStaticMarkup(createElement(Import))
  assert.match(html,/screenshot-picker/);assert.match(html,/Choose screenshot/)
  assert.match(html,/PNG, JPEG, or WebP, up to 5 MB/);assert.match(html,/OpenAI for processing/)
})
