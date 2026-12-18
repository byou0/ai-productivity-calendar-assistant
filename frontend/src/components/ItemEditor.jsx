import { useConfirmation } from '../utils/confirmAction'
import { wrapModalFocus, revealInvalidField } from '../utils/focus'
import { features } from '../auth/config.js'
import { useEffect, useId, useRef, useState } from 'react'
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
import { expectedPlacement, scheduleErrors, manualCreateBody } from '../utils/itemEditor'

export default function ItemEditor({ item, initialType, onClose, onSave, onCreate, onRecurrenceSaved, onDelete, onAsk, onCapture }) {
  const confirm = useConfirmation()
  const formId = useId()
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
  const [section, setSection] = useState(item.section_mode === 'automatic' && !initialType ? item.stored_section || initial.section : initial.section)
  const [sectionTouched, setSectionTouched] = useState(initial.section !== item.section)
  const [sectionMode, setSectionMode] = useState(initial.section !== item.section ? 'manual' : item.section_mode || (creating ? 'automatic' : 'manual'))
  const [sectionModeTouched, setSectionModeTouched] = useState(false)
  const [schedule, setSchedule] = useState(() => scheduleForm(item))
  const [recurrence, setRecurrence] = useState(item.recurrence?.schedule || null)
  const [recurrenceDraft, setRecurrenceDraft] = useState(item.recurrence?.schedule || null)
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
  const [submitted, setSubmitted] = useState(false)
  const [policy, setPolicy] = useState(null)
  const [source, setSource] = useState(null)
  const [sourceError, setSourceError] = useState('')
  const formRef = useRef(null)

  useEffect(() => {
    const trigger = document.activeElement
    const node = dialog.current
    if (!node.open) node.showModal()
    formRef.current?.querySelector('textarea')?.focus()
    return () => {
      node.close()
      requestAnimationFrame(() => {
        const target = trigger?.isConnected ? trigger : document.querySelector('[data-open-saved-item]') || document.getElementById('workspace-title')
        target?.focus()
      })
    }
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    api.placementPolicy(controller.signal).then((value) => { if (!controller.signal.aborted) setPolicy(value) }).catch(() => { /* Saving still uses authoritative server routing. */ })
    return () => controller.abort()
  }, [])
  useEffect(() => {
    if (!item.capture_id) return
    const controller = new AbortController()
    api.getCapture(item.capture_id, controller.signal).then((result) => setSource(result.capture.text)).catch((error) => {
      if (error.name !== 'AbortError') setSourceError(error.message)
    })
    return () => controller.abort()
  }, [item.capture_id])

  async function close() {
    if (busy || submitting.current) return
    if (formRef.current?.dataset.dirty && !await confirm('Close without saving your item changes?')) return
    onClose()
  }

  useEffect(() => {
    const node = dialog.current
    const cancel = (event) => { event.preventDefault(); close() }
    node.addEventListener('cancel', cancel)
    return () => node.removeEventListener('cancel', cancel)
  })

  async function save(event) {
    event.preventDefault()
    if (submitting.current) return
    setSubmitted(true)
    const issues = !recurrence && !originalRecurrence.current ? scheduleErrors(schedule) : {}
    const invalid = formRef.current.querySelector('input:invalid, select:invalid, textarea:invalid')
    if (!title.trim() || Object.keys(issues).length || invalid) {
      setError(!title.trim() ? 'Enter a title.' : Object.values(issues)[0] || invalid.validationMessage)
      const target = !title.trim() ? formRef.current.querySelector('textarea') : invalid || document.getElementById(`due-${Object.keys(issues)[0]}`)
      revealInvalidField(target)
      return
    }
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
        await onCreate(manualCreateBody({ title, description, type, section, sectionMode, priority, schedule, recurrence,
          notification: features.notifications ? notification : null }))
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
    } catch (error) {
      setError(error.message)
      if (recurrence?.frequency === 'weekdays' && !recurrence.weekdays.length) revealInvalidField(formRef.current.querySelector('.weekday-options input'))
    }
    finally { submitting.current = false; setBusy(false) }
  }

  async function remove() {
    if (submitting.current) return
    if (!await confirm(`Permanently delete "${item.title}"? This cannot be undone. Its reminders and any recurrence history will also be deleted. Original capture text will be kept.`)) return
    submitting.current = true; setBusy(true); setError('')
    try { await onDelete(item.id); onClose() }
    catch (error) { setError(error.message) }
    finally { submitting.current = false; setBusy(false) }
  }

  const expected = expectedPlacement({ section, type, mode: sectionMode, schedule, recurrence, item, policy })
  const fieldErrors = submitted && !recurrence && !item.recurrence?.schedule ? scheduleErrors(schedule) : {}
  return <dialog className="item-dialog item-editor-dialog" ref={dialog} aria-labelledby="item-detail-title" onKeyDown={(event) => {
    wrapModalFocus(event, dialog.current)
    if (event.key === 'Escape' && !event.defaultPrevented) { event.preventDefault(); event.stopPropagation(); close() }
  }}>
    <header className="dialog-header"><div><span className="eyebrow">MAKE IT YOURS</span><h2 id="item-detail-title">{creating ? type === 'note' ? 'Create note' : 'Create Task' : 'Item details'}</h2></div><button className="icon-button" onClick={close} disabled={busy} aria-label={creating ? 'Close Create Task' : 'Close item details'}><Icon name="close" /></button></header>
    <div className="dialog-content">
      {item.section === 'inbox' && <div className="inbox-guidance"><Icon name="inbox" /><p>{initialType ? 'Review the suggested destination below. Nothing changes until you save.' : 'A thought can become a task, or a note worth keeping. You decide where it goes next.'}</p></div>}
      <form id={formId} ref={formRef} noValidate onSubmit={save} onChange={() => { formRef.current.dataset.dirty = 'true'; setError('') }}>
        <fieldset disabled={busy} className="plain-fieldset editor-fields">
          <label>Title (required)<textarea rows={2} value={title} aria-invalid={submitted && !title.trim() || undefined} aria-describedby={submitted && !title.trim() ? `${formId}-title-error` : undefined} onChange={(e) => setTitle(e.target.value)} required />{submitted && !title.trim() && <span id={`${formId}-title-error`} className="inline-error">Enter a title.</span>}</label>
          <label>Description<textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="A little more context, if you need it…" /></label>
          <label>Placement<select value={sectionMode === 'automatic' ? 'automatic' : section} onChange={(event) => {
            const value = event.target.value
            if (value === 'automatic') { setSectionMode('automatic'); setSectionModeTouched(true) }
            else { setSection(value); setSectionTouched(true); setSectionMode('manual'); setSectionModeTouched(true) }
          }}><option value="automatic">Automatic placement</option>{Object.entries(sections).map(([key, label]) => <option key={key} value={key} disabled={key === 'cleared' && (type === 'note' || creating || recurrence)}>{label}</option>)}</select></label>
          <p className="field-hint placement-explanation" role="status">{sectionMode === 'automatic' ? `Automatic placement${expected ? ` · Expected: ${sections[expected]}` : ' · The next valid deadline or occurrence determines the destination when saved'}.${policy ? ` Tasks due within ${policy.upcoming_window_days} days, including overdue tasks, go to In Focus; later deadlines go to On the Horizon.` : ''}` : `Manually placed in ${sections[section]}. This destination stays selected when deadlines change.`}</p>
          {type === 'note' && section === 'cleared' && <p className="inline-error" role="alert">Choose an active section for this note. Notes cannot be completed.</p>}
          {!creating && type === 'task' && sectionMode === 'manual' && <small>Manually placed · <button type="button" className="text-button" onClick={() => {
            setSectionMode('automatic'); setSectionModeTouched(true); formRef.current.dataset.dirty = 'true'
          }}>Reset to automatic</button></small>}
          {type === 'task' && <PriorityField value={priority} onChange={setPriority} />}
          <section className="editor-schedule" aria-label="Schedule"><h3>Schedule</h3><p className="field-hint">A deadline is when work is due. Repeating tasks use their occurrence schedule.</p>
          {recurrence || item.recurrence?.schedule ? <p className="field-hint">{recurrence ? 'Occurrence deadlines come from the repeat schedule below, not a separate parent deadline.' : 'Removing recurrence leaves this task without a deadline. You can add a new deadline afterward.'}</p> : <ScheduleFields value={schedule} onChange={setSchedule} errors={fieldErrors} />}
          {type === 'task' && <><RecurrenceFields value={recurrence} submitted={submitted} onChange={(value) => { setRecurrence(value); if (value) setRecurrenceDraft(value) }} initialSchedule={recurrenceDraft || newScheduleFromDue(recurrenceSeed)} />{dueConflict && <label className="checkbox-label"><input type="checkbox" required checked={replaceDue} onChange={(event) => setReplaceDue(event.target.checked)} />Use recurrence instead of the one-time deadline{scheduleLabel(independentDue) ? ` (${scheduleLabel(independentDue)})` : ''}.{submitted && !replaceDue && <span className="inline-error">Choose which schedule to keep before saving.</span>}</label>}{item.recurrence && <small>{recurrenceLabel(item.recurrence)} · Completing records one occurrence; the task stays active.</small>}</>}
          {features.notifications && creating && type === 'task' && (recurrence || schedule.mode === 'date' || schedule.mode === 'exact') && <ReminderChoice value={{ ...notification, timezone: recurrence?.timezone || notification.timezone }} onChange={setNotification} dateOnly={recurrence ? !recurrence.scheduled_time : schedule.mode === 'date'} label="Schedule an app alert" />}
          {features.notifications && !creating && !item.completed_at && !item.archived_at && (item.recurrence?.schedule || item.due_date || item.due_at) && <SourceReminderSettings embedded kind="item" id={item.id} revision={item.revision} sourceTimezone={item.recurrence?.schedule?.timezone} dateOnly={item.recurrence?.schedule ? !item.recurrence.schedule.scheduled_time : !item.due_at} />}
          </section>
          {!creating && <details className="editor-item-options"><summary>Item options</summary><label>Save as<select value={type} onChange={(event) => setType(event.target.value)}><option value="note">Note</option><option value="task">Task</option></select></label><label className="checkbox-label"><input type="checkbox" checked={archived} onChange={(event) => setArchived(event.target.checked)} />Keep in Archive</label><button className="text-button danger" type="button" disabled={busy} onClick={remove}>Delete item permanently</button></details>}
          {error && <p role="alert" className="inline-error">{error}</p>}
        </fieldset>
      </form>
      {!creating && <><ReminderList item={item} />{!features.notifications && <p className="field-hint">Reminders are saved; notification delivery is not enabled in PostgreSQL mode yet.</p>}</>}
      {item.capture_id && <details className="source-capture"><summary>Original capture</summary>{sourceError ? <p className="inline-error" role="alert">{sourceError}</p> : <p>{source === null ? 'Loading original thought…' : source}</p>}</details>}
    </div>
    <footer className="form-actions item-editor-actions">{onCapture && <button className="button secondary" type="button" disabled={busy} onClick={onCapture}>Quick Capture</button>}{!creating && onAsk && <button className="button secondary" type="button" disabled={busy} onClick={async () => { if (formRef.current?.dataset.dirty && !await confirm('Close without saving before discussing the saved item?')) return; onClose(); onAsk(item) }}>Ask AI</button>}<button className="button secondary" type="button" disabled={busy} onClick={close}>Cancel</button><button className="button primary" type="submit" form={formId} disabled={busy || type === 'note' && section === 'cleared'}>{busy ? 'Saving…' : creating ? type === 'note' ? 'Create note' : 'Create task' : 'Save changes'}<Icon name="check" size={15} /></button></footer>
  </dialog>
}
