import assert from 'node:assert/strict'
import { suggestionDraft, taskPayload } from '../frontend/src/utils/screenshotImport.js'
process.env.TZ='America/New_York'
const source={kind:'task',title:' Lab ',description:null,due_date:'2026-12-04',due_time:null,timezone:null,warnings:[]}
const draft=suggestionDraft(source)
assert.equal(draft.selected,true)
assert.equal(draft.status,'draft')
assert.equal('reviewed' in draft,false)
assert.deepEqual(taskPayload(draft),{type:'task',title:'Lab',description:null,due_date:'2026-12-04'})
assert.throws(()=>taskPayload({...draft,dueDate:'2026-02-30'}))
assert.throws(()=>taskPayload({...draft,dueDate:'',dueTime:'13:00'}))
assert.throws(()=>taskPayload({...draft,dueDate:'2026-03-08',dueTime:'02:30'}))
const foreign=suggestionDraft({...source,timezone:'Asia/Tokyo',due_time:'13:00'})
assert.equal(foreign.dueTime,'')
assert.ok(foreign.warnings.length)
const event=suggestionDraft({...source,kind:'event',start_date:'2026-12-04',start_time:null,end_date:null,end_time:null,all_day:false})
assert.equal(event.eventForm.start,'')
assert.equal(event.eventForm.end,'')
console.log('Screenshot draft/date/DST checks passed')
