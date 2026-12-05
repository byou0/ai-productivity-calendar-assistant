import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { browserZone, localCandidates } from '../utils/calendar'
import { suggestionDraft, creationProposals } from '../utils/screenshotImport'
import RecurrenceFields from './RecurrenceFields'
import ResponseBlocks from './ResponseBlocks'
import CalendarEventEditor from './CalendarEventEditor'
import './ScreenshotImport.css'

const STORAGE = 'dehaze-screenshot-drafts-v1'
function restore() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORAGE) || 'null')
    return saved?.version === 1 && Array.isArray(saved.rows) ? saved.rows.map((row) => ({ ...row, kind: row.kind || row.suggestion.kind })) : []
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

export default function ScreenshotImport({ onDataChanged, onEditResource }) {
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
  const [legacyEditor, setLegacyEditor] = useState(null)
  const [batchState, setBatchState] = useState(() => { try { return JSON.parse(sessionStorage.getItem(STORAGE + '-batch') || 'null') } catch { return null } })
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
  function rememberBatch(value) {
    sessionStorage.setItem(STORAGE + '-batch', JSON.stringify(value))
    setBatchState(value)
  }
  async function reviewRows(selected) {
    if (lock.current) return
    lock.current = true; setSaving('batch'); setError('')
    try {
      let state = batchState
      if (!state?.request) {
        if (selected.some((row) => row.pending)) throw new Error('Resume the previously started save before reviewing this item again.')
        if (selected.length > 20) throw new Error('Review at most 20 items together. Exclude the others or review items individually.')
        if (!selected.length || selected.some((row) => !row.reviewed)) throw new Error('Review each included item before continuing.')
        const proposals = selected.flatMap((row) => {
          try { return creationProposals(row) }
          catch (failure) { return [{ operation: 'create_item', item: { action_key: row.id.replaceAll('-', '_'), item: { title: row.title } }, source_text: row.suggestion.source_text || '', review_error: failure.message }] }
        })
        if (proposals.length > 20) throw new Error('A review supports 20 actions including attached reminders. Exclude some items or review them individually.')
        const request = { conversation_id: crypto.randomUUID(), request_id: crypto.randomUUID(), batch: { proposals } }
        state = { request, rowIds: selected.map((row) => row.id) }
        rememberBatch(state)
      }
      const result = await api.reviewScreenshotBatch(state.request, browserZone())
      const preview = result.assistant_message.envelope?.blocks.find((block) => block.type === 'interaction')?.preview || []
      rememberBatch({ ...state, result, preview })
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setSaving(null) }
  }
  async function respond(interaction, control, reminderChoices = [], creationChoices = []) {
    if (lock.current) return
    lock.current = true; setSaving('batch'); setError('')
    try {
      const uncertainReply = batchState.reply && batchState.result?.user_message?.client_message_id !== batchState.reply.client_message_id
      const body = (uncertainReply || !control) ? batchState.reply : { client_message_id: crypto.randomUUID(), text: control.label, timezone: browserZone(), interaction_id: interaction.interaction_id, control_id: control.id, reminder_choices: reminderChoices, creation_choices: creationChoices }
      const state = { ...batchState, reply: body }
      rememberBatch(state)
      const result = await api.respondScreenshotBatch(state.request.conversation_id, body)
      rememberBatch({ ...state, result })
      changed(true)
      return result
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setSaving(null) }
  }
  async function undo({ actionId, turnId }) {
    if (lock.current) return
    lock.current = true; setSaving('undo'); setError('')
    try {
      const cid = batchState.request.conversation_id
      if (turnId) await api.undoTurn(cid, turnId, crypto.randomUUID())
      else await api.undoAction(cid, actionId, crypto.randomUUID())
      const restored = await api.conversation(cid)
      const assistant = restored.messages.findLast((message) => message.role === 'assistant')
      rememberBatch({ ...batchState, result: { ...batchState.result, assistant_message: assistant } }); changed(true)
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setSaving(null) }
  }
  async function retry() {
    if (lock.current) return
    lock.current = true; setSaving('retry'); setError('')
    try {
      const retry = batchState.retry || { retry_request_id: crypto.randomUUID() }
      const state = { ...batchState, retry }
      rememberBatch(state)
      const result = await api.retryScreenshotBatch(state.request.conversation_id, state.result.assistant_message.turn_id, retry)
      rememberBatch({ ...state, result, retry: null }); changed(true)
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setSaving(null) }
  }
  const included = rows.filter((row) => row.status === 'draft')
  const frozen = Boolean(batchState?.request)
  const resultBlocks = batchState?.result?.assistant_message?.envelope?.blocks || []
  const pendingReview = resultBlocks.find((block) => block.type === 'interaction' && block.status === 'pending')
  const savedCount = resultBlocks.filter((block) => block.type === 'action_result' && block.status === 'succeeded' && !block.undone).length
  const unfinishedResults = resultBlocks.some((block) => block.type === 'action_result' && ['failed', 'processing'].includes(block.status))
  function returnToDrafts() {
    const previews = batchState.preview || resultBlocks.filter((block) => block.type === 'interaction').flatMap((block) => block.preview || [])
    const byKey = new Map(previews.map((entry) => [entry.arguments?.action_key, entry.action_id]))
    const outcomes = new Map(resultBlocks.filter((block) => block.type === 'action_result').map((block) => [block.action_id, block]))
    store(rows.map((row) => {
      const outcome = outcomes.get(byKey.get(row.id.replaceAll('-', '_')))
      if (!outcome) return row
      return { ...row, status: outcome.undone ? 'draft' : outcome.status === 'succeeded' ? 'saved' : outcome.status === 'cancelled' ? 'skipped' : row.status }
    }))
    rememberBatch(null)
  }
  async function revise() {
    const cancel = pendingReview?.controls.find((control) => control.kind === 'cancel')
    if (!cancel) return
    const result = await respond(pendingReview, cancel)
    if (result?.status === 'succeeded') rememberBatch(null)
  }
  async function editResource(block) {
    try { await onEditResource?.(block) } catch (failure) { setError(failure.message) }
  }
  async function recoverLegacy(row) {
    if (lock.current) return
    if (!row.pending?.item) {
      if (row.eventContext) setLegacyEditor(row.id)
      else setError('This older event save needs its original calendar context. Keep this draft and check Calendar before attempting a new save.')
      return
    }
    lock.current = true; setSaving(row.id)
    try {
      const { timezone, ...body } = row.pending
      const result = await api.importTask(body, timezone || browserZone())
      update(row.id, { pending: null, status: 'saved', savedId: result.id }); changed()
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setSaving(null) }
  }
  const legacyRow = rows.find((row) => row.id === legacyEditor)
  return <section className="screenshot-import" aria-label="Screenshot import" aria-busy={busy}>
    <h3>Import a screenshot</h3>
    <p>Read a schedule, assignment list, or event flyer. Review each suggestion before saving.</p>
    <form onSubmit={extract} className="editor-fields">
      <fieldset className="plain-fieldset editor-fields" disabled={busy || saving !== null || frozen}>
        <label>Screenshot<input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => { setFile(e.target.files?.[0] || null); setError(''); setPreview('') }} required /></label>
        <label>Context (optional)<input maxLength={2000} value={context} onChange={(e) => setContext(e.target.value)} placeholder="For example: Spring semester 2027" /></label>
        <p className="muted">PNG, JPEG, or WebP, up to 5 MB. Clicking Extract details sends this image to OpenAI for processing.</p>
        <button type="submit" className="button secondary" disabled={!file}>{busy ? 'Reading screenshot…' : 'Extract details'}</button>
      </fieldset>
    </form>
    {error && <p className="inline-error" role="alert">{error}</p>}
    {preview && <details><summary>View source screenshot</summary><img className="screenshot-preview" src={preview} alt="Screenshot selected for extraction" width="600" height="400" /></details>}
    {warnings.map((warning, i) => <p className="screenshot-warning" key={i}>{warning}</p>)}
    <p role="status">{busy ? 'Reading the image. Nothing is saved yet.' : savedCount ? `${savedCount} actions saved. See individual outcomes below.` : extracted && !rows.length ? 'No activities found. Try a clearer crop or add context.' : rows.length ? `${included.length} items included for review. Nothing is created until you confirm.` : ''}</p>
    {rows.length > 0 && <p className="muted">Review dates and missing details. Times entered below use {browserZone()}. Review individually or confirm the included items together. Calendar writes can have separate outcomes.</p>}
    {rows.length > 0 && !frozen && <button type="button" className="button primary" disabled={busy || saving !== null || !included.length || included.some((row) => !row.reviewed)} onClick={() => reviewRows(included)}>Review included items ({included.length})</button>}
    {batchState && <section aria-label="Import confirmation">{batchState.result ? <ResponseBlocks envelope={batchState.result.assistant_message.envelope} onControl={respond} onRetry={retry} onUndo={undo} onEdit={onEditResource ? editResource : undefined} busy={saving !== null} /> : <button className="button secondary" onClick={() => reviewRows(included)} disabled={saving !== null}>Retry saved review</button>}{batchState.reply && <button className="button secondary" disabled={saving !== null} onClick={() => respond(null, null)}>Check saved confirmation</button>}<button className="text-button" disabled={saving !== null || Boolean(pendingReview) || unfinishedResults || !batchState.result} onClick={returnToDrafts}>Return to extracted items</button></section>}
    {pendingReview && !savedCount && <button className="text-button" disabled={saving !== null} onClick={revise}>Revise extracted details</button>}
    {rows.length > 0 && <details open={!frozen}><summary>Extracted items ({rows.length})</summary>{rows.map((row) => <ScreenshotSuggestion key={row.id} row={row} update={update} reviewRows={reviewRows} recoverLegacy={recoverLegacy} busy={busy} saving={saving} frozen={frozen} />)}</details>}
    {legacyRow?.eventContext && <CalendarEventEditor {...legacyRow.eventContext} event={null} initialForm={legacyRow.eventForm} pending={legacyRow.pending}
      onPending={(pending) => update(legacyRow.id, { pending }, Boolean(pending))} onClose={() => setLegacyEditor(null)}
      onSaved={(event) => { update(legacyRow.id, { status: 'saved', pending: null, savedId: event.id }); setLegacyEditor(null); changed(true) }}
      onAuthorizationError={() => setError('Reconnect Google Calendar before resuming this older save.')} />}
  </section>
}

function ScreenshotSuggestion({ row, update, reviewRows, recoverLegacy, busy, saving, frozen }) {
  return <article className="screenshot-suggestion" key={row.id} aria-label={`Suggestion: ${row.suggestion.title}`}>
      <h4>{row.title}</h4>
      <blockquote>{row.suggestion.source_text}</blockquote>
      {row.warnings.map((warning, i) => <p className="screenshot-warning" key={i}>{warning}</p>)}
      {row.status === 'saved' ? <p role="status">Saved successfully.</p> : row.status === 'skipped' ? <><p>Skipped.</p><button className="text-button" disabled={frozen || saving !== null} onClick={() => update(row.id, { status: 'draft' })}>Include in review</button></> : <>
        {row.pending && <button className="button secondary" disabled={saving !== null} onClick={() => recoverLegacy(row)}>Resume unfinished save</button>}
        {<form onSubmit={(e) => { e.preventDefault(); reviewRows([row]) }} className="editor-fields">
          <fieldset className="plain-fieldset editor-fields" disabled={busy || saving !== null || frozen || Boolean(row.pending)}>
            <label>Classification<select value={row.kind || row.suggestion.kind} onChange={(e) => update(row.id, { kind: e.target.value, reviewed: false })}><option value="task">Task / recurring obligation</option><option value="event">Calendar event</option><option value="scheduled_routine">Scheduled routine</option><option value="passive_routine">Passive routine</option></select></label>
            <label>Title<input maxLength={1024} value={row.title} onChange={(e) => update(row.id, { title: e.target.value, reviewed: false })} required /></label>
            <label>Description<textarea value={row.description} onChange={(e) => update(row.id, { description: e.target.value, reviewed: false })} /></label>
            {row.kind !== 'event' && (row.suggestion.start_date || row.suggestion.end_date) && <><p className="field-hint">This is completion/activity tracking, not a blocked Calendar event. The scheduled window is preserved in the description.</p><div className="field-pair">{['start', 'end'].map((endpoint) => <label key={endpoint}>Scheduled {endpoint}<input type={row.eventForm.allDay ? 'date' : 'datetime-local'} value={row.eventForm[endpoint]} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, [endpoint]: e.target.value }, reviewed: false })} /></label>)}</div></>}
            {row.kind === 'task' && <div className="field-pair"><label>Deadline date (optional)<input type="date" value={row.dueDate} onChange={(e) => update(row.id, { dueDate: e.target.value, reviewed: false })} /></label>
              <label>Due time (optional)<input type="time" value={row.dueTime} onChange={(e) => update(row.id, { dueTime: e.target.value, reviewed: false })} /></label></div>}
            {row.dueDate && row.dueTime && localCandidates(`${row.dueDate}T${row.dueTime}`).length > 1 && <label>Repeated deadline time<select value={row.dueOccurrence} onChange={(e) => update(row.id, { dueOccurrence: e.target.value, reviewed: false })}><option value="earlier">First occurrence</option><option value="later">Second occurrence</option></select></label>}
            {(row.kind === 'task' || row.kind === 'scheduled_routine' || row.kind === 'event') && <RecurrenceFields value={row.recurrence} onChange={(recurrence) => update(row.id, { recurrence, reviewed: false })} />}
            {row.kind === 'event' && <><label className="checkbox-label"><input type="checkbox" checked={row.eventForm.allDay} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, allDay: e.target.checked, start: '', end: '' }, reviewed: false })} />All-day event</label><div className="field-pair"><label>Start<input type={row.eventForm.allDay ? 'date' : 'datetime-local'} value={row.eventForm.start} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, start: e.target.value }, reviewed: false })} /></label><label>End<input type={row.eventForm.allDay ? 'date' : 'datetime-local'} value={row.eventForm.end} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, end: e.target.value }, reviewed: false })} /></label></div><label>Location<input value={row.eventForm.location} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, location: e.target.value }, reviewed: false })} /></label></>}
            {!row.eventForm.allDay && ['start', 'end'].map((endpoint) => localCandidates(row.eventForm[endpoint]).length > 1 && <label key={endpoint}>Repeated {endpoint} time<select value={row.eventForm[`${endpoint}Occurrence`]} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, [`${endpoint}Occurrence`]: e.target.value }, reviewed: false })}><option value="earlier">First occurrence</option><option value="later">Second occurrence</option></select></label>)}
            {row.suggestion.reminder && <><label className="checkbox-label"><input type="checkbox" checked={Boolean(row.includeReminder)} onChange={(e) => update(row.id, { includeReminder: e.target.checked, reviewed: false })} />Include extracted reminder</label>{row.includeReminder && <><div className="field-pair"><label>Reminder date<input type="date" required value={row.reminderDate} onChange={(e) => update(row.id, { reminderDate: e.target.value, reviewed: false })} /></label><label>Reminder time (optional)<input type="time" value={row.reminderTime} onChange={(e) => update(row.id, { reminderTime: e.target.value, reviewed: false })} /></label></div><small>Without a time this is a date-only reminder. Timed entries use {browserZone()}.</small>{row.reminderTime && localCandidates(`${row.reminderDate}T${row.reminderTime}`).length > 1 && <label>Repeated reminder time<select value={row.reminderOccurrence} onChange={(e) => update(row.id, { reminderOccurrence: e.target.value, reviewed: false })}><option value="earlier">First occurrence</option><option value="later">Second occurrence</option></select></label>}</>}</>}
            <label className="checkbox-label"><input type="checkbox" checked={row.reviewed} onChange={(e) => update(row.id, { reviewed: e.target.checked })} />I reviewed the title, date, and time.</label>
          </fieldset>
          <button className="button secondary" type="submit" disabled={busy || saving !== null || frozen || !row.reviewed || Boolean(row.pending)}>Review this item</button>
        </form>}
        {row.error && <p className="inline-error" role="alert">{row.error}</p>}
        {!row.pending && <button className="text-button" type="button" disabled={busy || saving !== null || frozen} onClick={() => update(row.id, { status: 'skipped' })}>Skip suggestion</button>}
      </>}
    </article>
}
