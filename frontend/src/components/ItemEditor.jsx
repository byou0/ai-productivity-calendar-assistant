import { features } from '../auth/config.js'
import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { sections, scheduleForm, schedulePayload, scheduleLabel } from '../utils/dates'
import Icon from './Icon'
import ScheduleFields from './ScheduleFields'
import ReminderList from './ReminderList'
import RecurrenceFields from './RecurrenceFields'
import PriorityField from './PriorityField'
import ReminderChoice from './ReminderChoice'
import SourceReminderSettings from './SourceReminderSettings'
import { recurrenceLabel, newScheduleFromDue, dueConflicts } from '../utils/recurrence'
import './RoutinesPage.css'
import { organizationDraft } from '../utils/items'

export default function ItemEditor({ item, initialType, onClose, onSave, onCreate, onRecurrenceSaved, onDelete }) {
  const creating = item.id == null
  const dialog = useRef(null)
  const editingRevision = useRef(item.revision)
  const submitting = useRef(false)
  const [title, setTitle] = useState(item.title)
  const [description, setDescription] = useState(item.description || '')
  const initial = initialType ? organizationDraft(item, initialType) : item
  const [type, setType] = useState(initial.type)
  const [priority, setPriority] = useState(item.priority || 'normal')
  const [notification, setNotification] = useState({ enabled: false, offset_minutes: 0, date_hour: 9, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' })
  const [section, setSection] = useState(initial.section)
  const [sectionTouched, setSectionTouched] = useState(initial.section !== item.section)
  const [sectionMode, setSectionMode] = useState(initial.section !== item.section ? 'manual' : item.section_mode || 'manual')
  const [sectionModeTouched, setSectionModeTouched] = useState(false)
  const [schedule, setSchedule] = useState(() => scheduleForm(item))
  const [recurrence, setRecurrence] = useState(item.recurrence?.schedule || null)
  const originalRecurrence = useRef(item.recurrence?.schedule || null)
  const [replaceDue, setReplaceDue] = useState(false)
  const [forcedConflict, setForcedConflict] = useState(false)
  const independentDue = item.stored_due || item
  const recurrenceSeed = !creating ? independentDue
    : schedule.mode === 'date' && schedule.date ? { due_date: schedule.date }
      : schedule.mode === 'exact' && schedule.instant && !Number.isNaN(Date.parse(schedule.instant)) ? { due_at: schedule.instant } : {}
  const dueConflict = Boolean(!creating && recurrence && (forcedConflict || dueConflicts(recurrence, independentDue)))
  const [archived, setArchived] = useState(Boolean(item.archived_at))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [source, setSource] = useState(null)
  const [sourceError, setSourceError] = useState('')
  const formRef = useRef(null)

  useEffect(() => { if (!dialog.current.open) dialog.current.showModal() }, [])
  useEffect(() => {
    if (!item.capture_id) return
    const controller = new AbortController()
    api.getCapture(item.capture_id, controller.signal).then((result) => setSource(result.capture.text)).catch((error) => {
      if (error.name !== 'AbortError') setSourceError(error.message)
    })
    return () => controller.abort()
  }, [item.capture_id])

  function close() {
    if (busy || submitting.current) return
    if (formRef.current?.dataset.dirty && !window.confirm('Close without saving your item changes?')) return
    onClose()
  }

  async function save(event) {
    event.preventDefault()
    if (submitting.current) return
    submitting.current = true; setBusy(true); setError('')
    try {
      const scheduleChanged = JSON.stringify(schedule) !== JSON.stringify(scheduleForm(item))
      const recurrenceChanged = JSON.stringify(recurrence) !== JSON.stringify(originalRecurrence.current)
      if (dueConflict && !replaceDue) throw new Error('Choose to use the recurrence schedule, or keep this as a one-time task.')
      if (recurrence?.frequency === 'weekdays' && !recurrence.weekdays.length) throw new Error('Choose at least one weekday.')
      if (recurrence && type !== 'task') throw new Error('Remove recurrence and save before converting this task to a note.')
      if (recurrence && section === 'cleared') throw new Error('Repeating tasks stay active. Complete their occurrence from the task list.')
      if (type === 'note' && section === 'cleared') throw new Error('Choose an active section for this note. Notes cannot be completed.')
      if (creating) {
        await onCreate({ title: title.trim(), description: description || null, type, section,
          section_mode: 'automatic', priority,
          ...(notification.enabled && (recurrence || schedule.mode === 'date' || schedule.mode === 'exact') ? { notification: { ...notification, timezone: recurrence?.timezone || notification.timezone } } : {}),
          ...(recurrence ? { recurrence_schedule: recurrence } : schedulePayload(schedule)) })
        onClose()
        return
      }
      const typeChanged = type !== item.type
      const saved = await onSave(item.id, { title: title.trim(), description: description || null, type, ...(type === 'task' && priority !== (item.priority || 'normal') ? { priority } : {}), ...((sectionTouched || typeChanged) ? { section } : {}),
        ...(typeChanged && section !== 'cleared' && !sectionModeTouched ? { section_mode: 'manual' }
          : (sectionModeTouched || (sectionTouched && section !== 'cleared')) ? { section_mode: sectionMode } : {}),
        expected_revision: editingRevision.current, archived, ...(scheduleChanged && !recurrence && !originalRecurrence.current ? schedulePayload(schedule) : {}) })
      editingRevision.current = saved.revision
      if (recurrenceChanged || (recurrence && replaceDue)) {
        try {
          const result = await api.setTaskRecurrence(item.id, { expected_revision: saved.revision, schedule: recurrence, replace_existing_due: replaceDue })
          editingRevision.current = result.revision
          originalRecurrence.current = recurrence
          onRecurrenceSaved?.(await api.item(item.id))
        } catch (failure) { if (failure.code === 'due_conflict') setForcedConflict(true); throw new Error(`Item details saved, but recurrence could not be saved: ${failure.message}`, { cause: failure }) }
      }
      onClose()
    } catch (error) { setError(error.message) }
    finally { submitting.current = false; setBusy(false) }
  }

  async function remove() {
    if (submitting.current) return
    if (!window.confirm(`Permanently delete "${item.title}"? This cannot be undone. Its reminders and any recurrence history will also be deleted. Original capture text will be kept.`)) return
    submitting.current = true; setBusy(true); setError('')
    try { await onDelete(item.id); onClose() }
    catch (error) { setError(error.message) }
    finally { submitting.current = false; setBusy(false) }
  }

  return <dialog className="item-dialog" ref={dialog} aria-labelledby="item-detail-title" onCancel={(event) => { event.preventDefault(); close() }}>
    <header className="dialog-header"><div><span className="eyebrow">MAKE IT YOURS</span><h2 id="item-detail-title">{creating ? 'Create Task' : 'Item details'}</h2></div><button className="icon-button" onClick={close} disabled={busy} aria-label={creating ? 'Close Create Task' : 'Close item details'}><Icon name="close" /></button></header>
    <div className="dialog-content">
      {item.section === 'inbox' && <div className="inbox-guidance"><Icon name="inbox" /><p>{initialType ? 'Review the suggested destination below. Nothing changes until you save.' : 'A thought can become a task, or a note worth keeping. You decide where it goes next.'}</p></div>}
      <form ref={formRef} onSubmit={save} onChange={() => { formRef.current.dataset.dirty = 'true' }}>
        <fieldset disabled={busy} className="plain-fieldset editor-fields">
          <label>Title<textarea rows={2} value={title} onChange={(e) => setTitle(e.target.value)} required /></label>
          <label>Description<textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="A little more context, if you need it…" /></label>
          <div className="field-pair">{!creating && <label>Save as<select value={type} onChange={(e) => setType(e.target.value)}><option value="note">Note</option><option value="task">Task</option></select></label>}<label>Place in<select value={section} onChange={(e) => { setSection(e.target.value); setSectionTouched(true); if (e.target.value !== 'cleared') setSectionMode('manual') }}>{Object.entries(sections).map(([key, label]) => <option key={key} value={key} disabled={key === 'cleared' && (type === 'note' || creating)}>{label}</option>)}</select></label></div>
          {type === 'note' && section === 'cleared' && <p className="inline-error" role="alert">Choose an active section for this note. Notes cannot be completed.</p>}
          {!creating && type === 'task' && sectionMode === 'manual' && <small>Manually placed · <button type="button" className="text-button" onClick={() => {
            setSectionMode('automatic'); setSectionModeTouched(true); formRef.current.dataset.dirty = 'true'
          }}>Reset to automatic</button></small>}
          {recurrence || item.recurrence?.schedule ? <p className="field-hint">{recurrence ? 'Occurrence deadlines come from the repeat schedule below, not a separate parent deadline.' : 'Removing recurrence leaves this task without a deadline. You can add a new deadline afterward.'}</p> : <ScheduleFields value={schedule} onChange={setSchedule} />}
          {type === 'task' && <PriorityField value={priority} onChange={setPriority} />}
          {features.notifications && creating && type === 'task' && (recurrence || schedule.mode === 'date' || schedule.mode === 'exact') && <ReminderChoice value={{ ...notification, timezone: recurrence?.timezone || notification.timezone }} onChange={setNotification} dateOnly={recurrence ? !recurrence.scheduled_time : schedule.mode === 'date'} />}
          {type === 'task' && <><RecurrenceFields value={recurrence} onChange={setRecurrence} initialSchedule={newScheduleFromDue(recurrenceSeed)} />{dueConflict && <label className="checkbox-label"><input type="checkbox" required checked={replaceDue} onChange={(event) => setReplaceDue(event.target.checked)} />Use recurrence instead of the one-time deadline{scheduleLabel(independentDue) ? ` (${scheduleLabel(independentDue)})` : ''}.</label>}{item.recurrence && <small>{recurrenceLabel(item.recurrence)} · Completing records one occurrence; the task stays active.</small>}</>}
          {!creating && <label className="checkbox-label"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} />Keep in Archive</label>}
          {error && <p role="alert" className="inline-error">{error}</p>}
          <div className="form-actions">{!creating && <button className="text-button danger" type="button" onClick={remove}>Delete item</button>}<button className="button secondary" type="button" onClick={close}>Cancel</button><button className="button primary" type="submit" disabled={!title.trim() || type === 'note' && section === 'cleared'}>{busy ? 'Saving…' : creating ? 'Create Task' : 'Save changes'}<Icon name="check" size={15} /></button></div>
        </fieldset>
      </form>
      {!creating && <><ReminderList item={item} />{!features.notifications && <p className="field-hint">Reminders are saved; notification delivery is not enabled in PostgreSQL mode yet.</p>}</>}
      {features.notifications && !creating && !item.completed_at && !item.archived_at && (item.recurrence?.schedule || item.due_date || item.due_at) && <SourceReminderSettings kind="item" id={item.id} revision={item.revision} sourceTimezone={item.recurrence?.schedule?.timezone} dateOnly={item.recurrence?.schedule ? !item.recurrence.schedule.scheduled_time : !item.due_at} />}
      {item.capture_id && <details className="source-capture"><summary>Original capture</summary>{sourceError ? <p className="inline-error" role="alert">{sourceError}</p> : <p>{source === null ? 'Loading original thought…' : source}</p>}</details>}
    </div>
  </dialog>
}
