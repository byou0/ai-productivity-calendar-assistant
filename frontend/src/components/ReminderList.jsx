import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { scheduleForm, scheduleLabel, schedulePayload } from '../utils/dates'
import ScheduleFields from './ScheduleFields'
import Icon from './Icon'

export default function ReminderList({ item }) {
  const [reminders, setReminders] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(null)
  const [schedule, setSchedule] = useState({ ...scheduleForm(), mode: 'text' })
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    api.reminders(item.id, controller.signal).then(setReminders).catch((error) => {
      if (error.name !== 'AbortError') setError(error.message)
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [item.id])

  function edit(reminder) {
    setEditing(reminder || { id: null }); setError('')
    setSchedule(reminder ? scheduleForm(reminder, 'remind') : { ...scheduleForm(), mode: 'text' })
  }

  async function save(event) {
    event.preventDefault(); setBusy(true); setError('')
    try {
      const body = schedulePayload(schedule, 'remind')
      const saved = editing.id ? await api.updateReminder(editing.id, body) : await api.createReminder(item.id, body)
      setReminders((current) => editing.id ? current.map((entry) => entry.id === saved.id ? saved : entry) : [...current, saved])
      setEditing(null)
    } catch (error) { setError(error.message) }
    finally { setBusy(false) }
  }

  async function change(reminder, remove = false) {
    if (remove && !window.confirm('Delete this reminder?')) return
    setBusy(true); setError('')
    try {
      if (remove) {
        await api.deleteReminder(reminder.id)
        setReminders((current) => current.filter((entry) => entry.id !== reminder.id))
      } else {
        const saved = await api.updateReminder(reminder.id, { status: reminder.status === 'dismissed' ? 'pending' : 'dismissed' })
        setReminders((current) => current.map((entry) => entry.id === saved.id ? saved : entry))
      }
    } catch (error) { setError(error.message) }
    finally { setBusy(false) }
  }

  return <section className="detail-section">
    <div className="detail-section-heading"><h3><Icon name="clock" size={16} />Reminders<span className="section-count">{reminders.length}</span></h3><button className="text-button" disabled={busy || loading} onClick={() => edit(null)}><Icon name="plus" size={14} />Add</button></div>
    <p className="field-hint">Saved instructions for later. Notifications aren’t sent yet.</p>
    {(item.completed_at || item.archived_at) && <p className="field-hint">This item is {item.archived_at ? 'archived' : 'completed'}. Its reminder instructions are retained.</p>}
    {loading ? <p className="muted">Loading reminders…</p> : !reminders.length && !editing ? <p className="muted small">No reminders. Add one whenever you need it.</p> : null}
    {reminders.map((reminder) => <div className={`reminder-row ${reminder.status !== 'pending' ? 'muted' : ''}`} key={reminder.id}><div><strong>{scheduleLabel(reminder, 'remind')}</strong><small>{reminder.status}{reminder.remind_at ? ' · Exact time' : ' · No exact time'}</small></div><div className="reminder-actions"><button disabled={busy} className="text-button" onClick={() => edit(reminder)}>Edit</button>{reminder.status !== 'delivered' && <button disabled={busy} className="text-button" onClick={() => change(reminder)}>{reminder.status === 'dismissed' ? 'Restore' : 'Dismiss'}</button>}<button disabled={busy} className="text-button danger" onClick={() => change(reminder, true)}>Delete</button></div></div>)}
    {editing && <form onSubmit={save} className="reminder-form"><fieldset disabled={busy} className="plain-fieldset"><ScheduleFields value={schedule} onChange={setSchedule} reminder id="reminder" /><div className="form-actions"><button className="button secondary" type="button" onClick={() => setEditing(null)}>Cancel</button><button className="button primary" type="submit">{busy ? 'Saving…' : 'Save reminder'}</button></div></fieldset></form>}
    {error && <p role="alert" className="inline-error">{error}</p>}
  </section>
}
