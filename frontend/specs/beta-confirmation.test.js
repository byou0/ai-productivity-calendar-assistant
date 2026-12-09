import assert from 'node:assert/strict'
import { before, after, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { confirmationReview, confirmationEventTime } from '../src/utils/confirmation.js'
import { screenshotFileIssue } from '../src/utils/screenshotFile.js'
let server, Blocks, state, Editor
const actions = ['Inspect calipers', 'Count fasteners'].map((title, index) => ({ action_id: String(index+1), creation_batch: true, operation:'create_item', title:`Beta QA Evidence — ${title}`,
  arguments:{action_key:`task${index}`,item:{title:`Beta QA Evidence — ${title}`,type:'task',section:'in_focus',due_at:index===0?'2026-12-22T15:00:00-05:00':null}} }))
before(async () => {
  server=await createServer({server:{middlewareMode:true,watch:null,ws:false}})
  Blocks=(await server.ssrLoadModule('/src/components/ResponseBlocks.jsx')).default
  state=await server.ssrLoadModule('/src/utils/chat.js')
  Editor=(await server.ssrLoadModule('/src/components/ItemEditor.jsx')).default
})
after(async () => { await server?.close() })

test('two tasks become one selected action, edited preview and exact submitted choices', () => {
  const choices={'1':{title:'Inspected tools'},'2':{included:false}}
  const review=confirmationReview(actions,choices)
  assert.equal(review.label,'Save 1 task');assert.equal(review.selected.length,1)
  assert.equal(review.selected[0].arguments.item.title,'Inspected tools')
  assert.deepEqual(review.choices,[{action_id:'1',included:true,title:'Inspected tools'},{action_id:'2',included:false,title:null}])
  assert.equal(confirmationReview(actions,{'1':{included:false},'2':{included:false}}).valid,false)
  assert.equal(confirmationReview(actions,{'1':{title:' '}}).valid,false)
  assert.equal(confirmationReview(actions,{'2':{included:true}}).label,'Save 2 tasks')
})

test('persisted selection drives count and preview without a stale question or dangling separator', () => {
  state.writeChatState('creation.choices.beta',{'2':{included:false}})
  const block={type:'interaction',kind:'confirmation',status:'pending',interaction_id:'beta',question:'Confirm these 2 actions?',preview:actions,controls:[{id:'ok',kind:'confirm',label:'Confirm'}]}
  const html=renderToStaticMarkup(createElement(Blocks,{envelope:{blocks:[block]},onControl(){}}))
  assert.match(html,/Save 1 task/);assert.doesNotMatch(html,/Confirm these 2 actions/)
  assert.match(html,/Excluded/);assert.match(html,/Count fasteners/)
  assert.doesNotMatch(html,/In Focus ·<\/p>/)
  state.writeChatState('creation.choices.beta',null)
})

test('empty batch disables confirm but keeps cancellation available', () => {
  state.writeChatState('creation.choices.none',{'1':{included:false},'2':{included:false}})
  const html=renderToStaticMarkup(createElement(Blocks,{envelope:{blocks:[{type:'interaction',kind:'confirmation',status:'pending',interaction_id:'none',preview:actions,controls:[{id:'yes',kind:'confirm',label:'Confirm'},{id:'no',kind:'cancel',label:'Cancel'}]}]},onControl(){}}))
  assert.match(html,/Select at least one item/);assert.match(html,/<button[^>]*disabled=""[^>]*><span>Save 0 tasks/)
  assert.match(html,/<button[^>]*><span>Cancel/)
  state.writeChatState('creation.choices.none',null)
})

test('screenshot compact approval uses the same selection invariant', () => {
  const selected=actions.filter((action)=>action.action_id==='1')
  const review=confirmationReview(selected,{},true)
  assert.equal(review.label,'Save 1 task');assert.equal(review.choices.length,1)
  assert.equal(review.choices[0].action_id,'1')
})

test('file picker, paste and drop share format and size validation', () => {
  for (const type of ['image/png','image/jpeg','image/webp']) assert.equal(screenshotFileIssue({type,size:5*1024*1024}),'')
  for (const file of [{type:'image/gif',size:100},{type:'image/png',size:5*1024*1024+1},{type:'image/png',size:0}]) assert.match(screenshotFileIssue(file),/PNG, JPEG, or WebP/)
})

test('approval times use the named zone through DST and date-only values stay date-only', () => {
  const value=confirmationEventTime({start:{date_time:'2026-12-18T19:00:00Z',timezone:'America/New_York'},end:{date_time:'2026-12-18T20:00:00Z'}})
  assert.match(value,/2:00/);assert.match(value,/3:00/);assert.match(value,/America\/New_York/)
  assert.equal(confirmationEventTime({start:{date:'2026-12-25'},end:{date:'2026-12-26'}}),null)
  const dst=confirmationEventTime({start:{date_time:'2026-11-01T05:30:00Z',timezone:'America/New_York'},end:{date_time:'2026-11-01T07:30:00Z'}})
  assert.match(dst,/1:30/);assert.match(dst,/2:30/)
})

test('pinned editor action submits the original validated form', () => {
  const html=renderToStaticMarkup(createElement(Editor,{item:{id:1,title:'Synthetic task',type:'task',section:'in_focus',priority:'normal',revision:'v1'},onClose(){},onSave(){}}))
  const formId=html.match(/<form id="([^"]+)"/)[1]
  const submitForm=html.match(/type="submit" form="([^"]+)"/)[1]
  assert.equal(submitForm,formId)
  assert.match(html,/<footer class="form-actions item-editor-actions"/)
  assert.match(html,/Cancel/);assert.match(html,/Save changes/)
})
