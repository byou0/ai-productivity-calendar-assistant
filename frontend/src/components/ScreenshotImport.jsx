import { useEffect, useId, useRef, useState } from 'react'
import { api, calendarApi } from '../api/client'
import { browserZone, localCandidates } from '../utils/calendar'
import { suggestionDraft, creationProposals, draftIssue, allDayForm, restoreDraft, releaseDraft, mergeBatch, projectRows, screenshotSummary } from '../utils/screenshotImport'
import { screenshotSession } from '../utils/screenshotSession'
import { screenshotFileIssue } from '../utils/screenshotFile'
import RecurrenceFields from './RecurrenceFields'
import ResponseBlocks from './ResponseBlocks'
import ConfirmationDialog from './ConfirmationDialog'
import CalendarEventEditor from './CalendarEventEditor'
import './ScreenshotImport.css'

function restore(session) {
  try {
    const saved = session.read()
    return saved?.version === 1 && Array.isArray(saved.rows) ? saved.rows.map(restoreDraft) : []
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

export default function ScreenshotImport({ onDataChanged, onEditResource, onAsk }) {
  const pickerId = useId()
  const [session] = useState(() => screenshotSession())
  const [rows, setRows] = useState(() => restore(session))
  const rowsRef = useRef(rows)
  const [replacement, setReplacement] = useState(null)
  const replacementResolve = useRef(null)
  const [file, setFile] = useState(null)
  const [context, setContext] = useState('')
  const [preview, setPreview] = useState('')
  const [busy, setBusy] = useState(false)
  const [saving, setSaving] = useState(null)
  const [error, setError] = useState('')
  const [warnings, setWarnings] = useState([])
  const [extracted, setExtracted] = useState(false)
  const [legacyEditor, setLegacyEditor] = useState(null)
  const [batchState, setBatchState] = useState(() => session.read('-batch'))
  const batchRef = useRef(batchState)
  const [expanded, setExpanded] = useState(null)
  const [clock, setClock] = useState(() => session.read()?.timeFormat === '24h' ? '24h' : '12h')
  const [calendars, setCalendars] = useState(null)
  const [calendarError, setCalendarError] = useState('')
  const [calendarAttempt, setCalendarAttempt] = useState(0)
  const lock = useRef(false)
  const controller = useRef(null)
  const filePicker = useRef(null)
  useEffect(() => () => controller.current?.abort(), [])
  const expandedKind = rows.find((row) => row.id === expanded)?.kind
  useEffect(() => {
    if (expandedKind !== 'event' || calendars !== null) return
    const abort = new AbortController()
    let active = true
    async function load() {
      try {
        const config = await calendarApi.config(abort.signal)
        const page = await calendarApi.calendars(config.account_id, null, abort.signal)
        session.assertActive()
        if (active) { setCalendars(page); setCalendarError('') }
      } catch (failure) { if (active && failure.name !== 'AbortError') setCalendarError(failure.message) }
    }
    load()
    return () => { active = false; abort.abort() }
  }, [expandedKind, calendars, calendarAttempt, session])

  function store(next, required = false, timeFormat = clock) {
    session.assertActive()
    try { session.write({ version: 1, rows: next, timeFormat }) }
    catch {
      if (required) throw new Error('Enable browser session storage before saving, so unfinished imports can be recovered safely.')
      setError('Drafts could not be retained across reloads. Keep this page open.')
    }
    rowsRef.current = next; setRows(next)
  }
  function update(id, patch, required = false) {
    store(rowsRef.current.map((row) => row.id === id ? { ...row, reviewError: '', ...patch } : row), required)
  }
  function changed(calendarChanged = false) {
    try { onDataChanged?.({ calendarChanged }) } catch { setError('Saved successfully. Refresh the workspace to see the result.') }
  }
  function chooseFile(next) {
    if (busy || saving !== null || frozen) return
    const issue = screenshotFileIssue(next)
    if (issue) { setError(issue); return }
    setFile(next); setError('')
  }
  function receiveImage(event) {
    const next = (event.clipboardData || event.dataTransfer)?.files?.[0]
    if (!next) return
    event.preventDefault(); chooseFile(next)
  }
  function confirmReplacement(message) {
    if (replacementResolve.current) return Promise.resolve(false)
    return new Promise((resolve) => { replacementResolve.current = resolve; setReplacement(message) })
  }
  function resolveReplacement(accepted) {
    const resolve = replacementResolve.current
    replacementResolve.current = null; setReplacement(null); resolve?.(accepted)
  }
  useEffect(() => () => { replacementResolve.current?.(false) }, [])
  async function extract(e) {
    e.preventDefault()
    if (lock.current || !file) return
    if (rowsRef.current.some((row) => row.pending)) { setError('Resolve unfinished saves before reading another screenshot.'); return }
    if (rowsRef.current.some((row) => row.status === 'draft') && !await confirmReplacement('Replace the unsaved suggestions with a new extraction? Previously created records will remain saved.')) return
    lock.current = true; setBusy(true); setError('')
    const abort = new AbortController(); controller.current = abort
    const timeout = setTimeout(() => abort.abort(), 75000)
    try {
      const issue = screenshotFileIssue(file)
      if (issue) throw new Error(issue)
      const data = await readImage(file)
      session.assertActive()
      if (abort.signal.aborted) throw new Error('Image reading timed out. Try a smaller screenshot.')
      const result = await api.extractScreenshot({ image_base64: data.split(',')[1], context }, abort.signal)
      if (abort.signal.aborted) return
      const timeFormat = result.time_format === '24h' ? '24h' : '12h'
      store(result.suggestions.map(suggestionDraft), false, timeFormat); setClock(timeFormat)
      setPreview(data)
      setWarnings(result.warnings); setExtracted(true)
    } catch (failure) { setError(failure.name === 'AbortError' ? 'Extraction timed out. Nothing was saved; try a smaller crop.' : failure.message) }
    finally { clearTimeout(timeout); lock.current = false; setBusy(false) }
  }
  function rememberBatch(value) {
    const next = mergeBatch(batchRef.current, value)
    session.write(next, '-batch')
    batchRef.current = next
    setBatchState(next)
  }
  async function reviewRows(selected) {
    if (lock.current) return
    lock.current = true; setSaving('batch'); setError('')
    try {
      let state = batchRef.current
      if (!state?.request) {
        if (selected.some((row) => row.pending)) throw new Error('Resume the previously started save before reviewing this item again.')
        if (selected.length > 20) throw new Error('Review at most 20 items together. Exclude the others or review items individually.')
        if (!selected.length || selected.some((row) => row.status !== 'draft' || !row.selected)) throw new Error('Select the items you want to review.')
        const invalid = selected.find((row) => draftIssue(row))
        if (invalid) throw new Error(`${invalid.title}: ${draftIssue(invalid)}`)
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
      const preview = result.assistant_message?.envelope?.blocks.find((block) => block.type === 'interaction')?.preview || []
      rememberBatch({ ...state, result, preview })
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setSaving(null) }
  }
  async function respond(interaction, control, reminderChoices = [], creationChoices = []) {
    if (lock.current) return
    lock.current = true; setSaving('batch'); setError('')
    try {
      const current = batchRef.current
      const uncertainReply = current.reply && current.result?.user_message?.client_message_id !== current.reply.client_message_id
      const body = (uncertainReply || !control) ? current.reply : { client_message_id: crypto.randomUUID(), text: control.label, timezone: browserZone(), interaction_id: interaction.interaction_id, control_id: control.id, reminder_choices: reminderChoices, creation_choices: creationChoices }
      const state = { ...current, reply: body }
      rememberBatch(state)
      const result = await api.respondScreenshotBatch(state.request.conversation_id, body)
      rememberBatch({ ...state, result, reply: result.user_message?.client_message_id === body.client_message_id && result.status !== 'processing' ? null : body })
      changed(true)
      return result
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setSaving(null) }
  }
  async function undo({ actionId, turnId, conversationId }) {
    if (lock.current) return
    lock.current = true; setSaving('undo'); setError('')
    try {
      const cid = conversationId || batchRef.current.request.conversation_id
      if (turnId) await api.undoTurn(cid, turnId, crypto.randomUUID())
      else await api.undoAction(cid, actionId, crypto.randomUUID())
      const restored = await api.conversation(cid)
      const assistant = restored.messages.findLast((message) => message.role === 'assistant')
      if (batchRef.current?.request.conversation_id === cid) {
        rememberBatch({ ...batchRef.current, result: { ...batchRef.current.result, assistant_message: assistant } })
      } else {
        store(projectRows(rowsRef.current, { request: { conversation_id: cid },
          preview: rowsRef.current.filter((row) => row.reviewConversationId === cid).flatMap((row) => row.actionPreview || []),
          result: { assistant_message: assistant } }))
      }
      changed(true)
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setSaving(null) }
  }
  async function retry() {
    if (lock.current) return
    lock.current = true; setSaving('retry'); setError('')
    try {
      const current = batchRef.current
      const retry = current.retry || { retry_request_id: crypto.randomUUID() }
      const state = { ...current, retry }
      rememberBatch(state)
      const result = await api.retryScreenshotBatch(state.request.conversation_id, state.result.assistant_message.turn_id, retry)
      rememberBatch({ ...state, result, retry: null }); changed(true)
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setSaving(null) }
  }
  const displayedRows = projectRows(rows, batchState)
  const included = displayedRows.filter((row) => row.status === 'draft' && row.selected && !row.pending)
  const frozen = Boolean(batchState?.request)
  const resultBlocks = batchState?.result?.assistant_message?.envelope?.blocks || []
  const pendingReview = resultBlocks.find((block) => block.type === 'interaction' && block.status === 'pending')
  const savedCount = displayedRows.filter((row) => row.status === 'saved').length
  const batchHasSaved = displayedRows.some((row) => row.status === 'saved' && batchState?.rowIds?.includes(row.id))
  const uncertainReply = batchState?.reply && (batchState.result?.user_message?.client_message_id !== batchState.reply.client_message_id || batchState.result?.status === 'processing')
  const unfinishedResults = displayedRows.some((row) => row.outcomes.some((block) => block.status === 'processing' || block.status === 'failed' && block.error?.retryable !== false))
  const invalidIncluded = included.some((row) => draftIssue(row))
  function returnToDrafts() {
    store(displayedRows.map((row) => row.status === 'failed' ? releaseDraft(row)
      : row.status === 'skipped' ? { ...releaseDraft(row), selected: false } : row))
    rememberBatch(null)
  }
  async function startNewImport() {
    if (busy || saving !== null || pendingReview || uncertainReply || unfinishedResults || batchState?.result?.status === 'processing') return
    if (rowsRef.current.length && !await confirmReplacement('Unsaved suggestions and this review will be replaced. Items already created stay in your workspace and Calendar.')) return
    store([]); rememberBatch(null); setFile(null); setPreview(''); setWarnings([]); setExtracted(false); setError(''); setExpanded(null)
    if (filePicker.current) { filePicker.current.value=''; filePicker.current.focus() }
  }
  async function revise() {
    const cancel = pendingReview?.controls.find((control) => control.kind === 'cancel')
    if (!cancel) return
    const result = await respond(pendingReview, cancel)
    if (result?.status === 'succeeded' && !result.assistant_message?.envelope?.blocks.some((block) => block.type === 'interaction' && block.status === 'pending')) {
      const next = projectRows(rowsRef.current, batchRef.current)
      const selectedIds = new Set(batchRef.current.rowIds)
      store(next.map((row) => selectedIds.has(row.id) && row.status !== 'saved' ? releaseDraft(row) : row))
      rememberBatch(null)
    }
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
  return <section className="screenshot-import" aria-label="Screenshot import" aria-busy={busy} onPaste={receiveImage} onDrop={receiveImage} onDragOver={(event) => event.preventDefault()}>
    <h3>Import a screenshot</h3>{replacement && <ConfirmationDialog title="Replace this import?" message={replacement} confirmLabel="Start new import" onResolve={resolveReplacement} />}
    <p>Read a schedule, assignment list, or event flyer. Select and review items together before saving.</p>
    <form onSubmit={extract} className="editor-fields">
      <fieldset className="plain-fieldset editor-fields" disabled={busy || saving !== null || frozen}>
        <div className="screenshot-picker"><input id={pickerId} ref={filePicker} className="sr-only" tabIndex={-1} aria-label="Screenshot file" type="file" accept="image/png,image/jpeg,image/webp" onChange={(event) => { if (event.target.files?.[0]) chooseFile(event.target.files[0]) }} /><button type="button" className="button secondary" aria-controls={pickerId} aria-describedby={`${pickerId}-help`} onClick={() => filePicker.current?.click()}>Choose screenshot</button><span className="screenshot-file-name">{file ? file.name : 'or drop or paste an image here'}</span><p id={`${pickerId}-help`} className="field-hint">PNG, JPEG, or WebP, up to 5 MB.</p></div>
        <label>Context (optional)<input maxLength={2000} value={context} onChange={(e) => setContext(e.target.value)} placeholder="For example: Spring semester 2027" /></label>
        <p className="field-hint">Extract details sends the selected image to OpenAI for processing. Nothing is saved until you confirm the extracted items.</p>
        <button type="submit" className="button secondary" disabled={!file}>{busy ? 'Reading screenshot…' : 'Extract details'}</button>
      </fieldset>
    </form>
    {error && <p className="inline-error" role="alert">{error}</p>}
    {preview ? <details><summary>View source screenshot</summary><img className="screenshot-preview" src={preview} alt="Screenshot selected for extraction" width="600" height="400" /></details> : rows.length > 0 && <p className="field-hint">Restored suggestions retain their source excerpts. The original image is not stored across reloads; reselect it to inspect the image. Extracting again requires replacing this review.</p>}
    {warnings.map((warning, i) => <p className="screenshot-warning" key={i}>{warning}</p>)}
    <p role="status">{busy ? 'Reading the image. Nothing is saved yet.' : savedCount ? `${savedCount} item${savedCount === 1 ? '' : 's'} created. Results are shown in the list.` : extracted && !rows.length ? 'No activities found. Try a clearer crop or add context.' : rows.length ? `${included.length} items selected. Nothing is created until you confirm.` : ''}</p>
    {rows.length > 0 && <>
      {onAsk && <button type="button" className="button secondary" disabled={busy || saving !== null || !displayedRows.some((row) => row.selected && row.status === 'draft')} onClick={() => onAsk({ context: [{ kind: 'screenshot', label: 'Selected screenshot suggestions' }] })}>Ask AI about selected suggestions</button>}
      {onAsk && <p className="field-hint">Attaches up to 3,000 characters of selected draft text, not the image or approval. Return here to edit and confirm the import.</p>}
      <div className="screenshot-list-heading"><h4>Extracted items ({rows.length})</h4>
        {!frozen && <button type="button" className="text-button" disabled={busy || saving !== null} onClick={() => {
          const eligible = displayedRows.filter((row) => row.status === 'draft' && !row.pending && !draftIssue(row))
          const select = eligible.some((row) => !row.selected)
          const ids = new Set(eligible.map((row) => row.id))
          store(displayedRows.map((row) => ids.has(row.id) ? { ...row, selected: select } : row))
        }}>Select / clear valid items</button>}
      </div>
      <p className="field-hint">Expand an item to edit its details. Items needing attention can be corrected or left unselected.</p>
      <div className="screenshot-items">{displayedRows.map((row) => <ScreenshotSuggestion key={row.id} row={row} update={update}
        recoverLegacy={recoverLegacy} busy={busy} saving={saving} frozen={frozen} clock={clock} expanded={expanded === row.id}
        onToggle={() => setExpanded(expanded === row.id ? null : row.id)} calendars={calendars} calendarError={calendarError}
        onRetryCalendars={() => { setCalendarError(''); setCalendarAttempt((value) => value + 1) }} onUndo={(value) => undo({ ...value, conversationId: row.reviewConversationId })}
        onEdit={onEditResource ? editResource : undefined} />)}</div>
      {!frozen && <div className="screenshot-review-bar"><span>{included.length} selected</span>
        <button type="button" className="button primary" disabled={busy || saving !== null || !included.length || invalidIncluded}
          onClick={() => reviewRows(included)}>{saving === 'batch' ? 'Preparing review...' : `Continue to confirmation (${included.length})`}</button>
        {invalidIncluded && <p className="inline-error">Correct or deselect selected items that need attention.</p>}
      </div>}
    </>}
    {batchState && <section className="screenshot-confirmation" aria-label="Import confirmation" aria-busy={saving !== null}>
      {pendingReview && <p className="field-hint">Review the saved summary below. Confirm authorizes these creations; the list above remains available.</p>}
      {batchState.result ? <ResponseBlocks compactCreationReview envelope={{ ...batchState.result.assistant_message?.envelope,
        blocks: resultBlocks.filter((block) => block.type !== 'action_result' && (block.type !== 'interaction' || block.status === 'pending')) }}
        onControl={respond} onRetry={retry} busy={saving !== null || Boolean(uncertainReply)} /> :
        <button type="button" className="button secondary" onClick={() => reviewRows(included)} disabled={saving !== null}>Retry saved review</button>}
      {uncertainReply && <><p className="field-hint">Your confirmation is saved. Check its result before making another change.</p>
        <button type="button" className="button secondary" disabled={saving !== null} onClick={() => respond(null, null)}>Check saved confirmation</button></>}
      {batchState.result?.status === 'processing' && !batchState.reply && <button type="button" className="button secondary" disabled={saving !== null} onClick={() => reviewRows(included)}>Check saved review</button>}
      {pendingReview && !batchHasSaved && !uncertainReply && <button type="button" className="text-button" disabled={saving !== null} onClick={revise}>Cancel review and edit selection</button>}
      {!pendingReview && batchState.result && <div className="screenshot-result-actions"><button type="button" className="button secondary"
        disabled={saving !== null || unfinishedResults || Boolean(uncertainReply) || batchState.result.status === 'processing'}
        onClick={returnToDrafts}>{displayedRows.some((row) => row.status !== 'saved') ? 'Review remaining items' : 'Finish review'}</button><button type="button" className="button secondary" disabled={busy || saving !== null || Boolean(uncertainReply) || unfinishedResults || batchState.result.status === 'processing'} onClick={startNewImport}>Start new import</button></div>}
    </section>}
    {rows.length > 0 && !batchState?.result && <button type="button" className="button secondary" disabled={busy || saving !== null || Boolean(pendingReview) || Boolean(uncertainReply) || unfinishedResults || batchState?.result?.status === 'processing'} onClick={startNewImport}>Start new import</button>}
    {legacyRow?.eventContext && <CalendarEventEditor {...legacyRow.eventContext} event={null} initialForm={legacyRow.eventForm} pending={legacyRow.pending}
      onPending={(pending) => update(legacyRow.id, { pending }, Boolean(pending))} onClose={() => setLegacyEditor(null)}
      onSaved={(event) => { update(legacyRow.id, { status: 'saved', pending: null, savedId: event.id }); setLegacyEditor(null); changed(true) }}
      onAuthorizationError={() => setError('Reconnect Google Calendar before resuming this older save.')} />}
  </section>
}

function ScreenshotSuggestion({ row, update, recoverLegacy, busy, saving, frozen, clock, expanded, onToggle, calendars, calendarError, onRetryCalendars, onUndo, onEdit }) {
  const issue = row.reviewError || draftIssue(row)
  const inferredAllDay = row.kind === 'event' && row.eventForm.allDay && row.suggestion.time_interpretation === 'inferred_all_day'
  const labels = { task: 'Task', note: 'Note', event: 'Calendar event', scheduled_routine: 'Scheduled routine', passive_routine: 'Passive routine' }
  const status = { saved: 'Created', skipped: 'Skipped', failed: 'Failed', processing: 'Processing' }[row.status]
    || (issue ? 'Needs attention' : row.selected ? 'Selected' : 'Not selected')
  const outcomes = row.outcomes.filter((block) => block.status !== 'pending_confirmation')
  return <article className="screenshot-suggestion" data-state={row.status} aria-label={`Suggestion: ${row.title || 'Untitled'}`}>
    <div className="screenshot-row-heading">
      <input type="checkbox" aria-label={`Select ${row.title || 'untitled item'}`} checked={Boolean(row.selected)}
        aria-describedby={issue && row.status === 'draft' ? `screenshot-issue-${row.id}` : undefined}
        disabled={busy || saving !== null || frozen || Boolean(row.pending) || Boolean(issue) && !row.selected || ['saved', 'processing', 'failed'].includes(row.status)}
        onChange={(event) => update(row.id, { selected: event.target.checked, status: 'draft' })} />
      <div className="screenshot-row-summary"><h4>{row.title || 'Untitled'}</h4><p>{screenshotSummary(row, clock)}</p>
        <div className="screenshot-row-meta"><span>{labels[row.kind]}</span><span className={issue && row.status === 'draft' ? 'screenshot-attention' : ''}>{status}</span>
          {inferredAllDay && <span>All day inferred</span>}
          {row.warnings.length > 0 && !issue && !inferredAllDay && row.status === 'draft' && <span className="screenshot-attention">Check {row.warnings.length} source detail{row.warnings.length === 1 ? '' : 's'}</span>}</div>
      </div>
      <button type="button" className="button secondary screenshot-expand" aria-expanded={expanded} aria-controls={`screenshot-details-${row.id}`} onClick={onToggle}>{expanded ? 'Collapse' : row.status === 'saved' ? 'Details' : 'Expand / Edit'}</button>
    </div>
    {issue && row.status === 'draft' && <p id={`screenshot-issue-${row.id}`} className="field-hint screenshot-row-issue">{issue}</p>}
    {outcomes.filter((block) => block.status === 'failed').map((block) => <p key={block.action_id} className="inline-error" role="alert">{block.error?.message || block.summary}</p>)}
    {expanded && <div id={`screenshot-details-${row.id}`} className="screenshot-details">
      <blockquote>{row.suggestion.source_text}</blockquote>
      {row.warnings.map((warning, i) => <p className="screenshot-warning" key={i}>{warning}</p>)}
      {row.pending && <button type="button" className="button secondary" disabled={saving !== null} onClick={() => recoverLegacy(row)}>Resume unfinished save</button>}
      <fieldset className="plain-fieldset editor-fields" disabled={busy || saving !== null || frozen || Boolean(row.pending) || row.status === 'saved'}>
            <label>Classification<select value={row.kind || row.suggestion.kind} onChange={(e) => update(row.id, { kind: e.target.value })}><option value="task">Task / recurring obligation</option><option value="note">Note</option><option value="event">Calendar event</option><option value="scheduled_routine">Scheduled routine</option><option value="passive_routine">Passive routine</option></select></label>
            <label>Title<input maxLength={1024} value={row.title} onChange={(e) => update(row.id, { title: e.target.value })} required /></label>
            <label>Description<textarea value={row.description} onChange={(e) => update(row.id, { description: e.target.value })} /></label>
            {row.kind !== 'event' && (row.suggestion.start_date || row.suggestion.end_date) && <><p className="field-hint">This is completion/activity tracking, not a blocked Calendar event. The scheduled window is preserved in the description.</p><div className="field-pair">{['start', 'end'].map((endpoint) => <label key={endpoint}>Scheduled {endpoint}<input type={row.eventForm.allDay ? 'date' : 'datetime-local'} value={row.eventForm[endpoint]} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, [endpoint]: e.target.value } })} /></label>)}</div></>}
            {row.kind === 'task' && <div className="field-pair"><label>Deadline date (optional)<input type="date" value={row.dueDate} onChange={(e) => update(row.id, { dueDate: e.target.value })} /></label>
              <label>Due time (optional)<input type="time" value={row.dueTime} onChange={(e) => update(row.id, { dueTime: e.target.value })} /></label></div>}
            {row.dueDate && row.dueTime && localCandidates(`${row.dueDate}T${row.dueTime}`).length > 1 && <label>Repeated deadline time<select value={row.dueOccurrence} onChange={(e) => update(row.id, { dueOccurrence: e.target.value })}><option value="earlier">First occurrence</option><option value="later">Second occurrence</option></select></label>}
            {(row.kind === 'task' || row.kind === 'scheduled_routine' || row.kind === 'event') && <RecurrenceFields value={row.recurrence} onChange={(recurrence) => update(row.id, { recurrence })} />}
            {row.kind === 'event' && <><label className="checkbox-label"><input type="checkbox" checked={row.eventForm.allDay} onChange={(e) => update(row.id, { eventForm: allDayForm(row, e.target.checked) })} />All-day event</label><div className="field-pair"><label>Start<input type={row.eventForm.allDay ? 'date' : 'datetime-local'} value={row.eventForm.start} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, start: e.target.value } })} /></label><label>End<input type={row.eventForm.allDay ? 'date' : 'datetime-local'} value={row.eventForm.end} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, end: e.target.value } })} /></label></div><label>Location<input value={row.eventForm.location} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, location: e.target.value } })} /></label></>}
            {row.kind === 'event' && <>
              <label>Time zone<input value={browserZone()} readOnly /><small>Times use your browser time zone. Source timezone details are preserved above.</small></label>
              <label>Target calendar<select value={row.calendarId || ''} onChange={(event) => update(row.id, { calendarId: event.target.value })}>
                <option value="">Preferred calendar</option>
                {row.calendarId && !calendars?.calendars?.some((calendar) => calendar.id === row.calendarId) && <option value={row.calendarId}>{row.calendarId}</option>}
                {(calendars?.calendars || []).map((calendar) => <option key={calendar.id} value={calendar.id} disabled={!['owner', 'writer'].includes(calendar.access_role)}>{calendar.title}</option>)}
              </select></label>
              {calendarError ? <p className="inline-error" role="alert">{calendarError} <button type="button" className="text-button" onClick={onRetryCalendars}>Retry calendars</button> <a href="#calendar">Open Calendar</a></p> : calendars === null ? <p className="field-hint" role="status">Loading calendars...</p> : null}
              {calendars?.next_page_token && <p className="field-hint">Showing the first 100 calendars. Your preferred calendar is also available.</p>}
            </>}
            {!row.eventForm.allDay && ['start', 'end'].map((endpoint) => localCandidates(row.eventForm[endpoint]).length > 1 && <label key={endpoint}>Repeated {endpoint} time<select value={row.eventForm[`${endpoint}Occurrence`]} onChange={(e) => update(row.id, { eventForm: { ...row.eventForm, [`${endpoint}Occurrence`]: e.target.value } })}><option value="earlier">First occurrence</option><option value="later">Second occurrence</option></select></label>)}
            {row.suggestion.reminder && <><label className="checkbox-label"><input type="checkbox" checked={Boolean(row.includeReminder)} onChange={(e) => update(row.id, { includeReminder: e.target.checked })} />Include extracted reminder</label>{row.includeReminder && <><div className="field-pair"><label>Reminder date<input type="date" required value={row.reminderDate} onChange={(e) => update(row.id, { reminderDate: e.target.value })} /></label><label>Reminder time (optional)<input type="time" value={row.reminderTime} onChange={(e) => update(row.id, { reminderTime: e.target.value })} /></label></div><small>Without a time this is a date-only reminder. Timed entries use {browserZone()}.</small>{row.reminderTime && localCandidates(`${row.reminderDate}T${row.reminderTime}`).length > 1 && <label>Repeated reminder time<select value={row.reminderOccurrence} onChange={(e) => update(row.id, { reminderOccurrence: e.target.value })}><option value="earlier">First occurrence</option><option value="later">Second occurrence</option></select></label>}</>}</>}
      </fieldset>
      {outcomes.length > 0 && <ResponseBlocks envelope={{ blocks: outcomes }} onUndo={onUndo} onEdit={onEdit} busy={saving !== null} />}
    </div>}
  </article>
}
