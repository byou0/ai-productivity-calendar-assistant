import { useRef, useState } from 'react'
import Icon from './Icon'
import { bindChatState, shouldSubmitChatKey } from '../utils/chat'
import RecurrenceFields from './RecurrenceFields'
import PriorityField from './PriorityField'
import { newScheduleFromDue } from '../utils/recurrence'

export default function QuickCapture({ onCreate, disabled, embedded = false, onOpen, defaultPlacement = 'automatic' }) {
  const [chatStorage] = useState(bindChatState)
  const { read: readChatState, write: writeChatState } = chatStorage
  const [text, setText] = useState(() => readChatState('manual.text', ''))
  const [taskMode, setTaskMode] = useState(() => readChatState('manual.taskMode', false))
  const [section, setSection] = useState(() => readChatState('manual.section', null))
  const placement=section ?? defaultPlacement
  const [dueDate, setDueDate] = useState(() => readChatState('manual.dueDate', ''))
  const [recurrence, setRecurrence] = useState(() => readChatState('manual.recurrence', null))
  const [priority, setPriority] = useState(() => readChatState('manual.priority', 'normal'))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [savedItem, setSavedItem] = useState(null)
  const submitting = useRef(false)

  async function submit(event) {
    event.preventDefault()
    if (!text.trim() || busy || disabled || submitting.current) return
    submitting.current = true
    setBusy(true); setError(''); setMessage('')
    try {
      if (taskMode && recurrence?.frequency === 'weekdays' && !recurrence.weekdays.length) throw new Error('Choose at least one weekday.')
      const saved = await onCreate(text, taskMode ? { section: placement === 'automatic' ? 'in_focus' : placement, section_mode: placement === 'automatic' ? 'automatic' : 'manual', priority, due_date: recurrence ? null : dueDate || null, ...(recurrence ? { recurrence_schedule: recurrence } : {}) } : null)
      setPriority('normal'); writeChatState('manual.priority', null)
      setSection(null);writeChatState('manual.section',null)
      setRecurrence(null); writeChatState('manual.recurrence', null)
      setText(''); setDueDate(''); writeChatState('manual.text', null); writeChatState('manual.dueDate', null)
      setSavedItem(saved || null)
      setMessage(saved ? `Saved ${saved.title}${taskMode ? '' : ' to Thought Inbox'}.` : taskMode ? 'Task added to your workspace.' : 'Thought saved to your inbox.')
    } catch (error) { setError(error.message) }
    finally { submitting.current = false; setBusy(false) }
  }

  return <form className="capture-box" onSubmit={submit}>
    {!embedded && <div className="capture-heading"><span className="capture-icon"><Icon name="plus" size={19} /></span><label htmlFor="quick-capture">Quick Capture</label><span className="muted">Capture now. Organize later.</span></div>}
    {embedded && <label className="sr-only" htmlFor="quick-capture">Manual capture text</label>}
    <fieldset disabled={busy || disabled} className="plain-fieldset">
      <textarea id="quick-capture" rows={2} value={text} onChange={(event) => { setText(event.target.value); writeChatState('manual.text', event.target.value); setMessage('') }} onKeyDown={(event) => {
        if (shouldSubmitChatKey(event)) {
          event.preventDefault()
          if (!busy && !disabled && text.trim()) event.currentTarget.form.requestSubmit()
        }
      }} aria-describedby="capture-keyboard-hint" placeholder={taskMode ? 'What would you like to get done?' : 'A thought, a task, something to come back to…'} required />
      <p id="capture-keyboard-hint" className="capture-keyboard-hint">Enter to save · Shift+Enter for a new line</p>
      {taskMode && <div className="capture-options"><label>Place in<select value={placement} onChange={(e) => { setSection(e.target.value); writeChatState('manual.section', e.target.value) }}><option value="automatic">Automatic placement</option><option value="in_focus">In Focus</option><option value="on_horizon">On the Horizon</option><option value="inbox">Thought Inbox</option></select>{section!==null&&<button className="text-button" type="button" onClick={()=>{setSection(null);writeChatState('manual.section',null)}}>Use saved default</button>}</label>{!recurrence && <label>Due date <span className="muted">(optional)</span><input type="date" value={dueDate} onChange={(e) => { setDueDate(e.target.value); writeChatState('manual.dueDate', e.target.value) }} /></label>}{recurrence && <p className="field-hint">Dates follow the repeat schedule.</p>}</div>}
      {taskMode && <RecurrenceFields value={recurrence} initialSchedule={newScheduleFromDue({ due_date: dueDate })} onChange={(value) => { setRecurrence(value); writeChatState('manual.recurrence', value) }} />}
      {taskMode && <PriorityField value={priority} onChange={(value) => { setPriority(value); writeChatState('manual.priority', value) }} />}
      <div className="capture-footer"><label className="checkbox-label"><input type="checkbox" checked={taskMode} onChange={(e) => { setTaskMode(e.target.checked); writeChatState('manual.taskMode', e.target.checked) }} />Add as a task</label><button className="button primary" disabled={!text.trim()} type="submit">{busy ? 'Saving…' : taskMode ? 'Add task' : 'Capture thought'}<Icon name="arrow" size={16} /></button></div>
    </fieldset>
    {error && <p className="inline-error" role="alert">{error}</p>}
    <p className="capture-message" role="status">{message}{savedItem && onOpen && <button className="button secondary" type="button" onClick={() => onOpen(savedItem)}>Open {savedItem.type === 'task' ? 'task' : 'note'}</button>}</p>
  </form>
}
