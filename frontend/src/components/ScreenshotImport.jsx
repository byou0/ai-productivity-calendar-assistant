import { useEffect, useRef, useState } from 'react'
import { api, calendarApi } from '../api/client'
import { browserZone, localCandidates, shouldRetainOperation } from '../utils/calendar'
import { suggestionDraft, taskPayload } from '../utils/screenshotImport'
import CalendarEventEditor from './CalendarEventEditor'
import './ScreenshotImport.css'

const STORAGE = 'dehaze-screenshot-drafts-v1'
function restore() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORAGE) || 'null')
    return saved?.version === 1 && Array.isArray(saved.rows) ? saved.rows : []
  } catch { return [] }
}
function readImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result)
    reader.onerror = () => reject(new Error('Could not read this image. Choose it again.'))
    reader.readAsDataURL(file)
  })
}

export default function ScreenshotImport({ onDataChanged }) {
  const [rows, setRows] = useState(restore)
  const rowsRef = useRef(rows)
  const [file, setFile] = useState(null)
  const [context, setContext] = useState('')
  const [preview, setPreview] = useState('')
  const [busy, setBusy] = useState(false)
  const [saving, setSaving] = useState(null)
  const [error, setError] = useState('')
  const [warnings, setWarnings] = useState([])
  const [extracted, setExtracted] = useState(false)
  const [editorId, setEditorId] = useState(null)
  const lock = useRef(false)
  const controller = useRef(null)
  useEffect(() => () => controller.current?.abort(), [])

  function store(next, required = false) {
    try { sessionStorage.setItem(STORAGE, JSON.stringify({ version: 1, rows: next })) }
    catch {
      if (required) throw new Error('Enable browser session storage before saving, so unfinished imports can be recovered safely.')
      setError('Drafts could not be retained across reloads. Keep this page open.')
    }
    rowsRef.current = next; setRows(next)
  }
  function update(id, patch, required = false) {
    store(rowsRef.current.map((row) => row.id === id ? { ...row, ...patch } : row), required)
  }
  function changed(calendarChanged = false) {
    try { onDataChanged?.({ calendarChanged }) } catch { setError('Saved successfully. Refresh the workspace to see the result.') }
  }
  async function extract(e) {
    e.preventDefault()
    if (lock.current || !file) return
    if (rowsRef.current.some((row) => row.pending)) { setError('Resolve unfinished saves before reading another screenshot.'); return }
    if (rowsRef.current.some((row) => row.status === 'draft') && !window.confirm('Replace the unsaved suggestions with a new extraction?')) return
    lock.current = true; setBusy(true); setError('')
    const abort = new AbortController(); controller.current = abort
    const timeout = setTimeout(() => abort.abort(), 75000)
    try {
      if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 5 * 1024 * 1024) throw new Error('Choose a PNG, JPEG, or WebP image under 5 MB.')
      const data = await readImage(file)
      if (abort.signal.aborted) throw new Error('Image reading timed out. Try a smaller screenshot.')
      setPreview(data)
      const result = await api.extractScreenshot({ image_base64: data.split(',')[1], context }, abort.signal)
      if (abort.signal.aborted) return
      store(result.suggestions.map(suggestionDraft)); setWarnings(result.warnings); setExtracted(true)
    } catch (failure) { setError(failure.name === 'AbortError' ? 'Extraction timed out. Nothing was saved; try a smaller crop.' : failure.message) }
    finally { clearTimeout(timeout); lock.current = false; setBusy(false) }
  }
  async function saveTask(row) {
    if (lock.current || row.status === 'saved') return
    lock.current = true; setSaving(row.id)
    try {
      let pending = row.pending
      if (!pending) {
        if (!row.reviewed) throw new Error('Review the details and check the confirmation box first.')
        pending = { request_id: crypto.randomUUID(), item: taskPayload(row), timezone: browserZone() }
      }
      update(row.id, { pending, error: '' }, true)
      const { timezone, ...body } = pending
      const result = await api.importTask(body, timezone)
      update(row.id, { pending: null, status: 'saved', savedId: result.id, error: '' })
      changed()
    } catch (failure) {
      update(row.id, { error: failure.message, ...(!shouldRetainOperation(failure) ? { pending: null } : {}) })
    } finally { lock.current = false; setSaving(null) }
  }
  async function openEvent(row) {
    if (lock.current) return
    if (row.eventContext) { setEditorId(row.id); return }
    lock.current = true; setSaving(row.id)
    try {
      const config = await calendarApi.config()
      const status = await calendarApi.status(config.account_id)
      if (!status.connected) throw new Error('Connect Google Calendar on the Calendar page, then return to review this event.')
      const calendars = []; let token = null
      do {
        const page = await calendarApi.calendars(config.account_id, token)
        calendars.push(...page.calendars); token = page.next_page_token
        if (calendars.length > 1000) throw new Error('Too many calendars to list. Select a calendar on the Calendar page first.')
      } while (token)
      const writable = calendars.filter((entry) => ['owner', 'writer'].includes(entry.access_role))
      const calendar = writable.find((entry) => entry.id === status.preferred_calendar_id) || writable[0]
      if (!calendar) throw new Error('No writable Google calendar is available.')
      update(row.id, { eventContext: { accountId: config.account_id, calendar, calendars: writable }, error: '' }, true)
      setEditorId(row.id)
    } catch (failure) { update(row.id, { error: failure.message }) }
    finally { lock.current = false; setSaving(null) }
  }
  const editing = rows.find((row) => row.id === editorId)
  return <section className="screenshot-import" aria-label="Screenshot import" aria-busy={busy}>
    <h3>Import a screenshot</h3>
    <p>Read a schedule, assignment list, or event flyer. Review each suggestion before saving.</p>
    <form onSubmit={extract} className="editor-fields">
      <fieldset className="plain-fieldset editor-fields" disabled={busy || saving !== null || Boolean(editing)}>
        <label>Screenshot<input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => { setFile(e.target.files?.[0] || null); setError(''); setPreview('') }} required /></label>
        <label>Context (optional)<input maxLength={2000} value={context} onChange={(e) => setContext(e.target.value)} placeholder="For example: Spring semester 2027" /></label>
        <p className="muted">PNG, JPEG, or WebP, up to 5 MB. Clicking Extract details sends this image to OpenAI for processing.</p>
        <button type="submit" className="button secondary" disabled={!file}>{busy ? 'Reading screenshot…' : 'Extract details'}</button>
      </fieldset>
    </form>
    {error && <p className="inline-error" role="alert">{error}</p>}
    {preview && <details><summary>View source screenshot</summary><img className="screenshot-preview" src={preview} alt="Screenshot selected for extraction" width="600" height="400" /></details>}
    {warnings.map((warning, i) => <p className="screenshot-warning" key={i}>{warning}</p>)}
    <p role="status">{busy ? 'Reading the image. Nothing is saved yet.' : extracted && !rows.length ? 'No tasks or events found. Try a clearer crop or add context.' : rows.length ? `${rows.filter((row) => row.status === 'saved').length} of ${rows.length} suggestions saved.` : ''}</p>
    {rows.length > 0 && <p className="muted">Review dates and missing details. Times entered below use {browserZone()}. Each save is separate.</p>}
    {rows.map((row) => <article className="screenshot-suggestion" key={row.id} aria-label={`Suggestion: ${row.suggestion.title}`}>
      <h4>{row.suggestion.kind === 'task' ? 'Task' : 'Calendar event'}: {row.suggestion.title}</h4>
      <blockquote>{row.suggestion.source_text}</blockquote>
      {row.warnings.map((warning, i) => <p className="screenshot-warning" key={i}>{warning}</p>)}
      {row.status === 'saved' ? <p role="status">Saved successfully.</p> : row.status === 'skipped' ? <p>Skipped.</p> : <>
        {row.suggestion.kind === 'task' ? <form onSubmit={(e) => { e.preventDefault(); saveTask(row) }} className="editor-fields">
          <fieldset className="plain-fieldset editor-fields" disabled={busy || saving !== null || Boolean(row.pending)}>
            <label>Task title<input maxLength={1024} value={row.title} onChange={(e) => update(row.id, { title: e.target.value, reviewed: false })} required /></label>
            <label>Description<textarea value={row.description} onChange={(e) => update(row.id, { description: e.target.value, reviewed: false })} /></label>
            <div className="field-pair"><label>Due date (optional)<input type="date" value={row.dueDate} onChange={(e) => update(row.id, { dueDate: e.target.value, reviewed: false })} /></label>
              <label>Due time (optional)<input type="time" value={row.dueTime} onChange={(e) => update(row.id, { dueTime: e.target.value, reviewed: false })} /></label></div>
            {row.dueDate && row.dueTime && localCandidates(`${row.dueDate}T${row.dueTime}`).length > 1 && <label>Repeated deadline time<select value={row.dueOccurrence} onChange={(e) => update(row.id, { dueOccurrence: e.target.value, reviewed: false })}><option value="earlier">First occurrence</option><option value="later">Second occurrence</option></select></label>}
            <label className="checkbox-label"><input type="checkbox" checked={row.reviewed} onChange={(e) => update(row.id, { reviewed: e.target.checked })} />I reviewed the title, date, and time.</label>
          </fieldset>
          {row.pending && <p>This save is unfinished. Retry to recover the same result without creating a duplicate.</p>}
          <button className="button primary" type="submit" disabled={busy || saving !== null || (!row.pending && !row.reviewed)}>{saving === row.id ? 'Saving…' : row.pending ? 'Retry task save' : 'Save reviewed task'}</button>
        </form> : <button className="button secondary" type="button" disabled={busy || saving !== null} onClick={() => openEvent(row)}>{saving === row.id ? 'Loading calendars…' : row.pending ? 'Resume event save' : 'Review calendar event'}</button>}
        {row.error && <p className="inline-error" role="alert">{row.error}</p>}
        {!row.pending && <button className="text-button" type="button" disabled={busy || saving !== null} onClick={() => update(row.id, { status: 'skipped' })}>Skip suggestion</button>}
      </>}
    </article>)}
    {editing?.eventContext && <CalendarEventEditor key={editing.id} {...editing.eventContext} initialForm={editing.eventForm} event={null} pending={editing.pending}
      onPending={(pending) => update(editing.id, { pending }, Boolean(pending))}
      onClose={() => setEditorId(null)}
      onSaved={(event) => { update(editing.id, { status: 'saved', pending: null, savedId: event.id, error: '' }); setEditorId(null); changed(true) }}
      onAuthorizationError={() => update(editing.id, { error: 'Reconnect Google Calendar before retrying this event.' })} />}
  </section>
}
