import { wrapModalFocus } from '../utils/focus'
import { useConfirmation } from '../utils/confirmAction'
import { features } from '../auth/config.js'
import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import RecurrenceFields from './RecurrenceFields'
import ReminderChoice from './ReminderChoice'
import SourceReminderSettings from './SourceReminderSettings'
import { localDay, markPayload, recurrenceLabel, elapsedLabel } from '../utils/recurrence'
import './RoutinesPage.css'

function RoutineEditor({ routine, onClose, onSaved }) {
  const dialog = useRef(null)
  const lock = useRef(false)
  const [title, setTitle] = useState(routine?.title || '')
  const [description, setDescription] = useState(routine?.description || '')
  const [schedule, setSchedule] = useState(routine?.schedule || null)
  const [notification, setNotification] = useState({ enabled: false, offset_minutes: 0, date_hour: 9, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' })
  const [busy, setBusy] = useState(false)
  const [persisted, setPersisted] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { const opener = document.activeElement; const node = dialog.current; if (!node.open) node.showModal(); return () => { node.close(); if (opener?.isConnected) opener.focus() } }, [])
  async function save(event) {
    event.preventDefault()
    if (lock.current) return
    lock.current = true; setBusy(true); setError('')
    try {
      if (persisted) { await onSaved(); onClose(); return }
      if (schedule?.frequency === 'weekdays' && !schedule.weekdays.length) throw new Error('Choose at least one weekday.')
      const body = { title: title.trim(), description: description || null, schedule,
        ...(!routine && schedule && notification.enabled ? { notification: { ...notification, timezone: schedule.timezone } } : {}) }
      if (routine) await api.updateRoutine(routine.id, { ...body, expected_revision: routine.revision })
      else await api.createRoutine(body)
      setPersisted(true)
      await onSaved(); onClose()
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setBusy(false) }
  }
  return <dialog ref={dialog} className="item-dialog" onKeyDown={(event) => wrapModalFocus(event, dialog.current)} aria-labelledby="routine-editor-title" onCancel={(event) => { event.preventDefault(); if (!lock.current) onClose() }}>
    <header className="dialog-header"><h2 id="routine-editor-title">{routine ? 'Edit routine' : 'New routine'}</h2></header>
    <form className="dialog-content editor-fields" onSubmit={save}><fieldset disabled={busy || persisted} className="plain-fieldset editor-fields">
      <label>Title<input autoFocus required maxLength={500} value={title} onChange={(event) => setTitle(event.target.value)} /></label>
      <label>Description<textarea value={description} onChange={(event) => setDescription(event.target.value)} /></label>
      <RecurrenceFields value={schedule} onChange={setSchedule} />
      {features.notifications && !routine && schedule && <ReminderChoice value={{ ...notification, timezone: schedule.timezone }} onChange={setNotification} dateOnly={!schedule.scheduled_time} />}
      {!schedule && <p className="muted">A passive routine tracks time since your last mark, without deadlines.</p>}
      {error && <p role="alert" className="inline-error">{error}</p>}
    </fieldset><div className="form-actions"><button type="button" className="button secondary" disabled={busy} onClick={onClose}>{persisted ? 'Close' : 'Cancel'}</button><button className="button primary" disabled={!title.trim() || busy}>{busy ? 'Saving…' : persisted ? 'Refresh saved routine' : 'Save routine'}</button></div></form>
    {features.notifications && routine?.schedule && <div className="dialog-content"><SourceReminderSettings kind="routine" id={routine.id} revision={routine.revision} sourceTimezone={routine.schedule.timezone} dateOnly={!routine.schedule.scheduled_time} /></div>}
  </dialog>
}

function History({ routine, onClose, onChanged }) {
  const dialog = useRef(null)
  const lock = useRef(false)
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [edit, setEdit] = useState(null)
  const [stamp, setStamp] = useState('')
  const end = localDay()
  const start = `${Number(end.slice(0, 4)) - 1}${end.slice(4)}`.replace(/-02-29$/, '-02-28')
  useEffect(() => {
    const opener = document.activeElement
    const node = dialog.current
    if (!node.open) node.showModal()
    const controller = new AbortController()
    api.routineHistory(routine.id, start, end, controller.signal).then(setRows).catch((failure) => { if (failure.name !== 'AbortError') setError(failure.message) })
    return () => { controller.abort(); node.close(); if (opener?.isConnected) opener.focus() }
  }, [routine.id, start, end])
  async function change(row, remove = false) {
    if (lock.current) return
    lock.current = true; setBusy(true); setError('')
    try {
      if (remove) await api.deleteRoutineMark(routine.id, row.id, row.marked_at)
      else await api.editRoutineMark(routine.id, row.id, { expected_marked_at: row.marked_at, marked_at: new Date(stamp).toISOString() })
      setRows(await api.routineHistory(routine.id, start, end)); setEdit(null); await onChanged()
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setBusy(false) }
  }
  return <dialog className="item-dialog" ref={dialog} onKeyDown={(event) => wrapModalFocus(event, dialog.current)} aria-labelledby="routine-history-title" onCancel={(event) => { event.preventDefault(); if (!lock.current) onClose() }}>
    <header className="dialog-header"><h2 id="routine-history-title">{routine.title} history</h2><button className="button secondary" disabled={busy} onClick={onClose}>Close</button></header>
    <div className="dialog-content"><p className="muted">Past year · earlier missed occurrences stay in history.</p>{error && <p role="alert" className="inline-error">{error}</p>}
      {!rows ? <p role="status">{error ? 'Close and reopen history to retry.' : 'Loading history…'}</p> : !rows.length ? <p>No marks or scheduled occurrences in this period.</p> : <ul className="routine-history">{rows.map((row) => <li key={row.id || `${row.rule_id}:${row.occurrence_date}`}>
        <div><strong>{row.occurrence_date || new Date(row.marked_at).toLocaleString()}</strong><span>{row.status}</span></div>
        {row.id && (edit === row.id ? <form onSubmit={(event) => { event.preventDefault(); change(row) }}><label>Completion time<input type="datetime-local" required value={stamp} onChange={(event) => setStamp(event.target.value)} disabled={busy} /></label><button className="button primary" disabled={busy}>Save mark</button><button type="button" className="button secondary" disabled={busy} onClick={() => setEdit(null)}>Cancel</button></form> : <div className="routine-actions"><button className="text-button" disabled={busy} onClick={() => { setEdit(row.id); const date = new Date(row.marked_at); setStamp(new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)) }}>Edit mark</button>{!row.rule_id && <button className="text-button danger" disabled={busy} onClick={() => change(row, true)}>Delete mark</button>}</div>)}
      </li>)}</ul>}
    </div>
  </dialog>
}

export default function RoutinesPage({ initialTarget, onTargetHandled, showCreateButton = true, onAsk } = {}) {
  const confirm = useConfirmation()
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busyId, setBusyId] = useState(null)
  const [editor, setEditor] = useState(null)
  const [history, setHistory] = useState(null)
  const lock = useRef(false)
  const requests = useRef(new Map())
  const loadVersion = useRef(0)
  useEffect(() => {
    const create = () => setEditor({})
    window.addEventListener('dehaze:new-routine', create)
    return () => window.removeEventListener('dehaze:new-routine', create)
  }, [])
  async function refresh(signal) {
    const version = ++loadVersion.current
    try {
      const result = await api.routines(signal)
      if (version === loadVersion.current) setRows(result)
    } catch (failure) { if (version === loadVersion.current) throw failure }
  }
  useEffect(() => {
    if (!initialTarget) return
    const controller = new AbortController()
    api.routine(initialTarget, controller.signal).then((row) => { setEditor(row); onTargetHandled?.(null) }).catch((failure) => { if (failure.name !== 'AbortError') { setError(failure.message); onTargetHandled?.(null) } })
    return () => controller.abort()
  }, [initialTarget, onTargetHandled])
  useEffect(() => {
    const controller = new AbortController()
    const version = ++loadVersion.current
    api.routines(controller.signal).then((result) => { if (version === loadVersion.current) setRows(result) }).catch((failure) => { if (version === loadVersion.current && failure.name !== 'AbortError') setError(failure.message) })
    return () => { loadVersion.current += 1; controller.abort() }
  }, [])
  useEffect(() => {
    const refreshFromAgent = () => { refresh().catch((failure) => setError(failure.message)) }
    window.addEventListener('dehaze:routines-changed', refreshFromAgent)
    window.addEventListener('focus', refreshFromAgent)
    return () => { window.removeEventListener('dehaze:routines-changed', refreshFromAgent); window.removeEventListener('focus', refreshFromAgent) }
  }, [])
  async function act(row, action) {
    if (lock.current) return
    if (action === 'delete' && !await confirm(`Delete ${row.title} and its routine history?`)) return
    lock.current = true; setBusyId(row.id); setError(''); setNotice('')
    let operationKey
    try {
      if (action === 'delete') await api.deleteRoutine(row.id, row.revision)
      else if (action === 'pause') await api.updateRoutine(row.id, { expected_revision: row.revision, paused: !row.paused })
      else if (action === 'overview') await api.updateRoutine(row.id, { expected_revision: row.revision, show_in_overview: !row.show_in_overview })
      else {
        const key = `${row.id}:${row.outstanding?.rule_id || 'passive'}:${row.outstanding?.occurrence_date || ''}:${action}`
        operationKey = key
        if (!requests.current.has(key)) requests.current.set(key, markPayload(row, action))
        await api.markRoutine(row.id, requests.current.get(key))
      }
      await refresh(); if (operationKey) requests.current.delete(operationKey)
      setNotice(action === 'completed' ? 'Completion recorded.' : action === 'skipped' ? 'Occurrence skipped.' : 'Routine updated.')
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setBusyId(null) }
  }
  return <section className="routines-page" aria-label="Routines">
    {showCreateButton && <div className="routine-toolbar"><button className="button primary" onClick={() => setEditor({})}>New routine</button></div>}
    {error && <div role="alert" className="inline-error">{error} <button className="text-button" onClick={() => refresh().then(() => setError('')).catch((failure) => setError(failure.message))}>Refresh routines</button></div>}
    <p role="status">{notice}</p>
    {!rows ? <p role="status">{error ? 'Routines could not be loaded.' : 'Loading routines…'}</p> : !rows.length ? <div className="section-box empty-section">No routines yet. Create a schedule, or track an activity without a deadline.</div> : <div className="routine-grid">{rows.map((row) => <article className="section-box routine-card" key={row.id} aria-busy={busyId === row.id}>
      <div className="routine-card-top"><span className="eyebrow">{row.paused ? 'PAUSED' : row.schedule ? 'SCHEDULED' : 'AS NEEDED'}</span><label className="routine-overview-control"><input type="checkbox" checked={row.show_in_overview} disabled={busyId !== null} onChange={() => act(row, 'overview')} aria-label={`Show ${row.title} on Overview`} />Overview</label></div>
      <h2>{row.title}</h2>{row.description && <p>{row.description}</p>}
      {row.schedule && <p className="routine-cadence">{row.schedule.frequency === 'monthly' ? `Monthly · Day ${row.schedule.day_of_month}` : row.schedule.frequency === 'weekdays' ? row.schedule.weekdays.map((day) => ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][day]).join(' · ') : row.schedule.frequency === 'weekly' ? 'Weekly' : 'Daily'}{row.schedule.scheduled_time ? ` · ${row.schedule.scheduled_time.slice(0, 5)} (${row.schedule.timezone})` : ' · No set time'}</p>}
      <p className={row.outstanding?.overdue ? 'routine-state routine-overdue' : 'routine-state'}>{row.schedule ? recurrenceLabel(row) : elapsedLabel(row.last_completed_at)}</p>
      <div className="routine-actions"><button className="button primary" disabled={busyId !== null || row.paused || Boolean(row.schedule && !row.outstanding)} onClick={() => act(row, 'completed')}>{!row.schedule ? 'Mark done now' : 'Complete'}</button>
        {row.schedule && <button className="button secondary" disabled={busyId !== null || !row.outstanding || row.paused} onClick={() => act(row, 'skipped')}>Skip</button>}
        <div className="routine-management"><button className="button secondary" disabled={busyId !== null} onClick={() => setEditor(row)}>Edit</button><button className="button secondary" onClick={() => setHistory(row)}>History</button><details className="routine-more"><summary aria-label={`More actions for ${row.title}`} title="More actions">More</summary><div>{onAsk && <button className="text-button" onClick={() => onAsk(row)}>Ask AI about series</button>}{onAsk && row.outstanding && <button className="text-button" onClick={() => onAsk(row, row.outstanding)}>Ask AI about occurrence</button>}<button className="text-button" disabled={busyId !== null} onClick={() => act(row, 'pause')}>{row.paused ? 'Resume' : 'Pause'}</button><button className="text-button danger" disabled={busyId !== null} onClick={() => act(row, 'delete')}>Delete</button></div></details></div>
      </div>
    </article>)}</div>}
    {editor && <RoutineEditor routine={editor.id ? editor : null} onClose={() => setEditor(null)} onSaved={refresh} />}
    {history && <History routine={history} onClose={() => setHistory(null)} onChanged={refresh} />}
  </section>
}
