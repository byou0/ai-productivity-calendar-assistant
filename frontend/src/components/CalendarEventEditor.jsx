import { useConfirmation } from '../utils/confirmAction'
import { features } from '../auth/config.js'
import { useEffect, useRef, useState } from 'react'
import { calendarApi } from '../api/client'
import { browserZone, calendarError, eventForm, eventPayload, localCandidates, shouldRetainOperation } from '../utils/calendar'
import Icon from './Icon'
import SourceReminderSettings from './SourceReminderSettings'
import { wrapModalFocus } from '../utils/focus'

export default function CalendarEventEditor({ initialForm, accountId, calendar, calendars, event, day, pending, onPending, onClose, onSaved, onAuthorizationError, onAsk }) {
  const confirm = useConfirmation()
  const dialog = useRef(null)
  const busyRef = useRef(false)
  const [current, setCurrent] = useState(event)
  const [form, setForm] = useState(() => pending?.form || initialForm || eventForm(event, day))
  const [calendarId, setCalendarId] = useState(pending?.calendarId || calendar.id)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [stale, setStale] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [retryAfter, setRetryAfter] = useState(0)
  const [clock, setClock] = useState(Date.now)
  const writable = ['owner', 'writer'].includes(calendar.access_role)
  const editable = writable && (!current || current.organizer_self)

  useEffect(() => { const opener = document.activeElement; const node = dialog.current; if (!node.open) node.showModal(); return () => { node.close(); if (opener?.isConnected) opener.focus() } }, [])
  useEffect(() => {
    if (!retryAfter) return
    const timer = window.setInterval(() => setClock(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [retryAfter])

  async function close() {
    if (busyRef.current) return
    if (pending) {
      if (!await confirm('This request may already have completed. It will be kept so you can resume with the same request key. Close for now?')) return
    } else if (dirty && !await confirm('Close without saving your event changes?')) return
    onClose()
  }

  function change(name, value) {
    setDirty(true)
    setForm((before) => ({ ...before, [name]: value }))
  }

  function allDay(value) {
    setDirty(true)
    setForm((before) => ({ ...before, allDay: value,
      start: value ? before.start.slice(0, 10) : `${before.start}T09:00:00`,
      end: value ? before.end.slice(0, 10) : `${before.end}T10:00:00`,
    }))
  }

  async function execute(operation) {
    if (busyRef.current || Date.now() < retryAfter) return
    busyRef.current = true; setBusy(true); setError('')
    // Save intent before HTTP, retaining the exact key/body/ETag through lost replies and reloads.
    try {
      onPending(operation)
      const result = await calendarApi.write(accountId, operation)
      onPending(null)
      onSaved(result, operation.kind)
    } catch (failure) {
      setError(calendarError(failure))
      if (!shouldRetainOperation(failure)) onPending(null)
      if (failure.status === 412 || failure.code === 'stale_event') setStale(true)
      if (failure.retryAfter && Number.isFinite(Number(failure.retryAfter))) {
        setRetryAfter(Date.now() + Number(failure.retryAfter) * 1000)
      }
      if (failure.status === 401 || failure.code === 'calendar_disconnected') onAuthorizationError()
    } finally {
      busyRef.current = false; setBusy(false)
    }
  }

  function submit(e) {
    e.preventDefault()
    if (busyRef.current || pending || stale) return
    try {
      if (!calendarId) throw new Error('Choose a target calendar.')
      const payload = eventPayload(form, current)
      if (current && Object.keys(payload).length === 0) { onClose(); return }
      execute({ kind: current ? 'update' : 'create', key: crypto.randomUUID(), calendarId,
        event: current || null, payload, form })
    } catch (failure) { setError(failure.message) }
  }

  async function remove() {
    if (busyRef.current || pending || stale || !await confirm(`Delete “${current.title || 'Untitled event'}” from Google Calendar? This cannot be undone here.`)) return
    execute({ kind: 'delete', key: crypto.randomUUID(), calendarId, event: current, payload: null, form })
  }

  async function reload() {
    if (busyRef.current) return
    if (dirty && !await confirm('Reload the latest event and discard unsaved changes?')) return
    busyRef.current = true; setBusy(true)
    try {
      const fresh = await calendarApi.event(accountId, calendarId, current.id)
      setCurrent(fresh); setForm(eventForm(fresh)); setStale(false); setDirty(false); setError('')
    } catch (failure) { setError(calendarError(failure)) }
    finally { busyRef.current = false; setBusy(false) }
  }

  const googleAlerts = current?.google_alerts_configured ?? Boolean(current?.google_reminders?.useDefault || current?.google_reminders?.overrides?.length)
  return <dialog className="item-dialog calendar-event-dialog" ref={dialog} aria-labelledby="calendar-event-heading" onCancel={(e) => { e.preventDefault(); close() }} onKeyDown={(event) => { wrapModalFocus(event, dialog.current); if (event.key === 'Escape') { event.preventDefault(); close() } }}>
    <header className="dialog-header"><h2 id="calendar-event-heading">{current ? 'Event details' : 'New event'}</h2><button className="icon-button" type="button" onClick={close} disabled={busy} aria-label="Close event"><Icon name="close" /></button></header>
    <div className="dialog-content">
      {current && onAsk && <button className="button secondary" disabled={busy || Boolean(pending)} onClick={async () => { if (dirty && !await confirm('Discuss the saved event without saving these edits?')) return; onClose(); onAsk(current) }}>Ask AI about this event</button>}
      {!editable && <p>This event is read-only here. Changes require a writable calendar and an event organized on that calendar.</p>}
      <p className="muted">Times use {browserZone()}.</p>
      <form onSubmit={submit} className="editor-fields">
        <fieldset className="plain-fieldset editor-fields" disabled={busy || Boolean(pending) || !editable || stale}>
          <label>Title<input value={form.title} maxLength={1024} onChange={(e) => change('title', e.target.value)} required /></label>
          {current || pending ? <p>Calendar: {calendars.find((entry) => entry.id === calendarId)?.title || calendarId}</p> : <label>Calendar<select value={calendarId} onChange={(e) => { setCalendarId(e.target.value); setDirty(true) }} required>
            {calendars.filter((entry) => ['owner', 'writer'].includes(entry.access_role)).map((entry) => <option key={entry.id} value={entry.id}>{entry.title}</option>)}
          </select></label>}
          <label className="checkbox-label"><input type="checkbox" checked={form.allDay} onChange={(e) => allDay(e.target.checked)} />All day</label>
          <div className="field-pair">{['start', 'end'].map((name) => <label key={name}>{form.allDay ? name === 'start' ? 'First day' : 'Last day' : name === 'start' ? 'Start' : 'End'}
            <input type={form.allDay ? 'date' : 'datetime-local'} step={form.allDay ? undefined : form[name].length > 16 ? '0.001' : '60'} value={form[name]} onChange={(e) => change(name, e.target.value)} required />
            {!form.allDay && localCandidates(form[name]).length > 1 && <select aria-label={`${name} repeated time`} value={form[`${name}Occurrence`]} onChange={(e) => change(`${name}Occurrence`, e.target.value)}>
              <option value="earlier">First occurrence (before clocks change)</option><option value="later">Second occurrence (after clocks change)</option>
            </select>}
          </label>)}</div>
          <label>Description<textarea rows={3} maxLength={20000} value={form.description} onChange={(e) => change('description', e.target.value)} /></label>
          <label>Location<input maxLength={2048} value={form.location} onChange={(e) => change('location', e.target.value)} /></label>
        </fieldset>
        {error && <p className="inline-error" role="alert">{error}</p>}
        {pending && <div className="calendar-recovery"><p>This {pending.kind} request is unfinished. Retry the same request to recover its result safely.</p><button className="button secondary" type="button" disabled={busy || clock < retryAfter} onClick={() => execute(pending)}>{busy ? 'Working…' : 'Retry same request'}</button></div>}
        {stale && <button className="button secondary" type="button" onClick={reload} disabled={busy}>Reload latest event</button>}
        <div className="form-actions">
          {current && editable && <button className="text-button danger" type="button" onClick={remove} disabled={busy || Boolean(pending) || stale}>Delete event</button>}
          {editable && <button className="button primary" type="submit" disabled={busy || Boolean(pending) || stale || !form.title.trim()}>{busy ? 'Saving…' : current ? 'Save changes' : 'Create event'}</button>}
          {!editable && <button className="button secondary" type="button" onClick={close}>Close</button>}
        </div>
      </form>
      {features.notifications && current && !googleAlerts && <SourceReminderSettings kind="calendar_event" id={current.id} calendarId={current.calendar_id} revision={current.etag} dateOnly={Boolean(current.start.date)} />}
      {current && googleAlerts && <p className="field-hint">Google Calendar already manages reminders for this event. App alerts are not duplicated.</p>}
    </div>
  </dialog>
}
