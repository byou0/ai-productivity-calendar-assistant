import { useState, useRef } from 'react'
import { useConfirmation } from '../utils/confirmAction'
import CalendarPage from '../components/CalendarPage'
import Icon from '../components/Icon'
import SettingSwitch from '../components/SettingSwitch'
import NotificationCenter from '../components/NotificationCenter'
import './settings.css'
import { bindChatState } from '../utils/chat'

const categories=[['appearance','Appearance'],['organization','Tasks & Organization'],['notifications','Notifications & Reminders'],['calendar','Calendar & Scheduling'],['assistant','AI Assistant'],['account','Account & Data']]
export default function SettingsPage({preferences,account,onLogout,onOpenNotification}) {
  const {saved,loading,available,error,reload,save}=preferences
  const [storage]=useState(bindChatState)
  const [category,setCategory]=useState(()=>{const value=storage.read('settings.category','appearance');return categories.some(([key])=>key===value)?value:'appearance'})
  const [editState,setEditState]=useState(()=>storage.read('settings.draft'))
  const edits=editState?.values || null
  const setDraft=(value)=>{
    const values=typeof value==='function'?value(edits):value
    const next=values?{values,revision:editState?.revision ?? saved.revision}:null
    setEditState(next);storage.write('settings.draft',next)
  }
  const draft={...saved.values,...edits}
  const dirty=edits!==null && Object.keys(saved.values).some(key=>draft[key]!==saved.values[key])
  const [busy,setBusy]=useState(false)
  const [reloading,setReloading]=useState(false)
  const [message,setMessage]=useState('')
  const [failure,setFailure]=useState('')
  const confirm=useConfirmation(), lock=useRef(false)
  const change=(key,value)=>{setDraft(before=>({...before || saved.values,[key]:value}));setMessage('');setFailure('')}
  async function submit(event){
    event.preventDefault();if(lock.current||!dirty||!available)return;lock.current=true;setBusy(true);setFailure('')
    try{const result=await save(draft,editState?.revision ?? saved.revision);if(result){setDraft(null);setMessage('Preferences saved.')}}
    catch(error){setFailure(error.message)}finally{lock.current=false;setBusy(false)}
  }
  async function loadLatest(){
    if(dirty&&!await confirm('Discard unsaved settings and load the latest preferences?'))return
    setBusy(true);setReloading(true)
    try{const result=await reload();if(result){setDraft(null);setFailure('');setMessage('Latest settings loaded.')}}catch(error){setFailure(error.message)}finally{setBusy(false);setReloading(false)}
  }
  return <section className="settings-layout" aria-label="Settings">
    <nav className="settings-nav" aria-label="Settings categories">{categories.map(([key,label])=><button className="button secondary" type="button" key={key} aria-current={category===key?'page':undefined} onClick={()=>{setCategory(key);storage.write('settings.category',key)}}>{label}</button>)}</nav>
    <div className="settings-content">
      <header className="settings-heading">
        <div><h2>{categories.find(([key])=>key===category)[1]}</h2>
        <p className="settings-save-state" role="status" aria-live="polite" data-state={failure||error?'error':dirty?'unsaved':'saved'}>{loading||reloading?'Loading preferences...':busy?'Saving preferences...':failure?'Changes not saved':error?'Preferences unavailable':dirty?'Unsaved changes':message||'All changes saved'}</p></div>
        <button type="button" className="text-button settings-reload" disabled={busy||loading} onClick={loadLatest}><Icon name="refresh" size={16} />Reload settings</button>
      </header>
      {error&&<p className="inline-error" role="alert">{error}</p>}
      <form onSubmit={submit} className="editor-fields">
      <fieldset className="plain-fieldset editor-fields" disabled={loading||busy||!available}>
      {category==='appearance'&&<>
        <label>Appearance<select value={draft.appearance} onChange={e=>change('appearance',e.target.value)}><optgroup label="Original Dehaze"><option value="light">Original Dehaze - Light</option><option value="dark">Original Dehaze - Dark</option><option value="system">Follow device appearance</option></optgroup><optgroup label="Optional appearances"><option value="editorial">Calm Editorial</option><option value="precision">Precision Workspace</option><option value="ambient">Ambient Intelligence</option></optgroup></select></label>
        <p className="field-hint">Keep Dehaze's original layout and green identity. Dark uses neutral charcoal with restrained sage accents; System follows your device. Optional appearances change colors, typography and corner treatments only; all keep the same workspace and controls.</p>
        <label>Motion<select value={draft.motion} onChange={e=>change('motion',e.target.value)}><option value="system">Respect device reduced-motion setting</option><option value="reduce">Reduce motion</option></select></label>
      </>}
      {category==='organization'&&<>
        <label>Default placement for new tasks<select value={draft.default_placement} onChange={e=>change('default_placement',e.target.value)}><option value="automatic">Automatic</option><option value="in_focus">In Focus</option><option value="on_horizon">On the Horizon</option><option value="inbox">Thought Inbox</option></select></label>
        <label>Upcoming window (1-21 days)<input type="number" required min="1" max="21" value={draft.upcoming_window_days} onChange={e=>change('upcoming_window_days',e.target.value===''?'':Number(e.target.value))} /></label>
        <p className="field-hint">Automatic tasks enter In Focus when their deadline is within this window, including overdue work. Only automatic tasks move as dates change. Existing manual placements stay put. New-task defaults never override an explicit AI request or an Inbox triage choice. Reset to Automatic is available in the item editor.</p>
        <p className="field-hint">Undated tasks keep their stored destination. Flexible windows are not converted into exact deadlines. Inbox entries stay available for triage; ambiguous notes and save-for-later thoughts can stay there.</p>
        <label>Default task ordering<select value={draft.task_sort} onChange={e=>change('task_sort',e.target.value)}><option value="default">Existing order</option><option value="deadline">Deadline</option><option value="priority">Priority, then deadline</option></select></label><p className="field-hint">Applies to task lists and Overview Focus/Horizon. A view's explicit sort choice takes precedence. Deadline order puts overdue and dated work first, followed by undated items; priority order groups Urgent, High, Normal and Low, then deadlines.</p>
      </>}
      {category==='notifications'&&<>
        <h3>Defaults for new app reminders</h3>
        <label>Remind me before a timed activity<select value={draft.reminder_offset_minutes} onChange={e=>change('reminder_offset_minutes',Number(e.target.value))}>
          {![0,5,15,30,60,1440].includes(draft.reminder_offset_minutes)&&<option value={draft.reminder_offset_minutes}>{draft.reminder_offset_minutes} minutes before</option>}
          <option value={0}>At the scheduled time</option><option value={5}>5 minutes before</option><option value={15}>15 minutes before</option><option value={30}>30 minutes before</option><option value={60}>1 hour before</option><option value={1440}>1 day before</option>
        </select></label>
        <label>Local hour for date-only reminders<select value={draft.reminder_date_hour} onChange={e=>change('reminder_date_hour',Number(e.target.value))}>{Array.from({length:24},(_,hour)=><option value={hour} key={hour}>{hour%12||12}:00 {hour<12?'AM':'PM'}</option>)}</select></label>
        <p className="field-hint">Seeds new reminder editors and AI reminder suggestions. Reminders stay off until you choose to enable them. Existing rules keep their saved timing. Relative offsets apply before the date-only hour too.</p>
      </>}
      {category==='calendar'&&<><label>Default new event duration (minutes)<input type="number" required min="5" max="480" step="5" value={draft.event_duration_minutes} onChange={e=>change('event_duration_minutes',e.target.value===''?'':Number(e.target.value))} /></label><p className="field-hint">Used when opening a new manual event form. Existing events, AI proposals and extracted time windows are never stretched or shortened.</p><label>Task organization timezone<input placeholder={Intl.DateTimeFormat().resolvedOptions().timeZone} value={draft.organization_timezone||''} onChange={e=>change('organization_timezone',e.target.value||null)} /></label><p className="field-hint">Leave blank to use your device timezone. Controls task date boundaries and automatic placement; existing event/routine timezones are unchanged. Calendar editing and display continue to use your device's local time.</p></>}
      {category==='assistant'&&<><SettingSwitch label="AI-assisted Daily Brief" checked={draft.daily_brief_ai_enabled} onChange={enabled=>change('daily_brief_ai_enabled',enabled)} descriptionId="daily-brief-ai-help" /><p className="field-hint" id="daily-brief-ai-help">Off by default. Your daily summary still works without AI. Enabling this allows model requests when first opened each day and when you refresh with AI, which may use API credits. Cached results are reused. Requests already in progress may finish.</p><label>Communication tone<select value={draft.assistant_tone} onChange={e=>change('assistant_tone',e.target.value)}><option value="calm">Calm and nonjudgmental</option><option value="direct">Direct and matter-of-fact</option><option value="supportive">Warm and supportive</option></select></label><label>Response detail<select value={draft.response_style} onChange={e=>change('response_style',e.target.value)}><option value="balanced">Balanced</option><option value="concise">Concise</option><option value="detailed">Detailed</option></select></label><p className="field-hint">Applied to new AI Chat and temporary Quick Capture replies. Approval, ownership and deletion restrictions always apply. Daily Brief stays compact and read-only.</p></>}
      {category==='account'&&<><p>{account?.email?<>Signed in as <strong>{account.email}</strong></>:'Local workspace'}</p><p className="field-hint">Archive keeps work out of active lists and lets you restore or manually delete selected items. Cleared contains completion history. Deleting a conversation does not delete its saved tasks or events. Account deletion and data export are not available.</p><div className="form-actions"><a className="button secondary" href="#tasks">Tasks &amp; notes</a><a className="button secondary" href="#inbox">Thought Inbox</a><a className="button secondary" href="#archive">Open Archive</a><a className="button secondary" href="#tasks/cleared">Open Cleared</a></div></>}
      </fieldset>
      {failure&&<p className="inline-error" role="alert">{failure} <button type="button" className="text-button" onClick={loadLatest}>Load latest settings</button></p>}
      {['appearance','organization','notifications','calendar','assistant'].includes(category)&&<div className="form-actions"><button type="button" className="button secondary" disabled={busy||!dirty} onClick={()=>{setDraft(null);setFailure('')}}>Reset changes</button><button type="submit" className="button primary" disabled={loading||busy||!dirty||!available}>{busy?'Saving...':'Save preferences'}</button></div>}
      </form>
      {category==='notifications'&&<><p className="field-hint">App reminders persist in Notifications. Browser pop-ups require permission and an open Dehaze tab; Web Push is not available. Edit timing on existing rules below or configure an alert in an item's Schedule.</p><NotificationCenter embedded onOpen={onOpenNotification} /></>}
      {category==='calendar'&&<CalendarPage settingsOnly />}
      {category==='account'&&<p className="field-hint"><a href="/privacy">Privacy Policy</a> | <a href="/terms">Terms of Service</a></p>}
      {category==='account'&&onLogout&&<button className="button secondary" onClick={onLogout}>Sign out</button>}
      {dirty&&<p className="field-hint" role="status">You have unsaved preferences. Your draft is kept on this device when you leave. Save to apply it across devices.</p>}
    </div>
  </section>
}
