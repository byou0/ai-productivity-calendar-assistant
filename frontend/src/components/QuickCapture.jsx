import { useState } from 'react'
import Icon from './Icon'

export default function QuickCapture({ onCreate, disabled, embedded = false }) {
  const [text, setText] = useState('')
  const [taskMode, setTaskMode] = useState(false)
  const [section, setSection] = useState('inbox')
  const [dueDate, setDueDate] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  async function submit(event) {
    event.preventDefault()
    if (!text.trim() || busy || disabled) return
    setBusy(true); setError(''); setMessage('')
    try {
      await onCreate(text, taskMode ? { section, due_date: dueDate || null } : null)
      setText(''); setDueDate('')
      setMessage(taskMode ? 'Task added to your workspace.' : 'Thought saved to your inbox.')
    } catch (error) { setError(error.message) }
    finally { setBusy(false) }
  }

  return <form className="capture-box" onSubmit={submit}>
    {!embedded && <div className="capture-heading"><span className="capture-icon"><Icon name="plus" size={19} /></span><label htmlFor="quick-capture">Quick Capture</label><span className="muted">Capture now. Organize later.</span></div>}
    {embedded && <label className="sr-only" htmlFor="quick-capture">Manual capture text</label>}
    <fieldset disabled={busy || disabled} className="plain-fieldset">
      <textarea id="quick-capture" rows={2} value={text} onChange={(event) => { setText(event.target.value); setMessage('') }} onKeyDown={(event) => {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && !event.repeat && !event.nativeEvent.isComposing) {
          event.preventDefault()
          if (!busy && !disabled && text.trim()) event.currentTarget.form.requestSubmit()
        }
      }} aria-describedby="capture-keyboard-hint" placeholder={taskMode ? 'What would you like to get done?' : 'A thought, a task, something to come back to…'} required />
      <p id="capture-keyboard-hint" className="capture-keyboard-hint">Enter for a new line · Ctrl+Enter or ⌘+Enter to save</p>
      {taskMode && <div className="capture-options"><label>Place in<select value={section} onChange={(e) => setSection(e.target.value)}><option value="in_focus">In Focus</option><option value="on_horizon">On the Horizon</option><option value="inbox">Thought Inbox</option></select></label><label>Due date <span className="muted">(optional)</span><input type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} /></label></div>}
      <div className="capture-footer"><label className="checkbox-label"><input type="checkbox" checked={taskMode} onChange={(e) => setTaskMode(e.target.checked)} />Add as a task</label><button className="button primary" disabled={!text.trim()} type="submit">{busy ? 'Saving…' : taskMode ? 'Add task' : 'Capture thought'}<Icon name="arrow" size={16} /></button></div>
    </fieldset>
    {error && <p className="inline-error" role="alert">{error}</p>}
    <p className="capture-message" role="status">{message}</p>
  </form>
}
