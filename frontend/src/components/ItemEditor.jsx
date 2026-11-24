import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { sections, scheduleForm, schedulePayload } from '../utils/dates'
import Icon from './Icon'
import ScheduleFields from './ScheduleFields'
import ReminderList from './ReminderList'

export default function ItemEditor({ item, onClose, onSave, onDelete }) {
  const dialog = useRef(null)
  const editingRevision = useRef(item.revision)
  const [title, setTitle] = useState(item.title)
  const [description, setDescription] = useState(item.description || '')
  const [type, setType] = useState(item.type)
  const [section, setSection] = useState(item.section)
  const [sectionTouched, setSectionTouched] = useState(false)
  const [sectionMode, setSectionMode] = useState(item.section_mode || 'manual')
  const [sectionModeTouched, setSectionModeTouched] = useState(false)
  const [schedule, setSchedule] = useState(() => scheduleForm(item))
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
    if (busy) return
    if (formRef.current?.dataset.dirty && !window.confirm('Close without saving your item changes?')) return
    onClose()
  }

  async function save(event) {
    event.preventDefault(); setBusy(true); setError('')
    try {
      const scheduleChanged = JSON.stringify(schedule) !== JSON.stringify(scheduleForm(item))
      await onSave(item.id, { title: title.trim(), description: description || null, type, ...(sectionTouched ? { section } : {}),
        ...((sectionModeTouched || (sectionTouched && section !== 'cleared')) ? { section_mode: sectionMode } : {}),
        expected_revision: editingRevision.current, archived, ...(scheduleChanged ? schedulePayload(schedule) : {}) })
      onClose()
    } catch (error) { setError(error.message) }
    finally { setBusy(false) }
  }

  async function remove() {
    if (!window.confirm('Delete this item and its reminders? Original capture text will be kept.')) return
    setBusy(true); setError('')
    try { await onDelete(item.id); onClose() }
    catch (error) { setError(error.message) }
    finally { setBusy(false) }
  }

  return <dialog className="item-dialog" ref={dialog} aria-labelledby="item-detail-title" onCancel={(event) => { event.preventDefault(); close() }}>
    <header className="dialog-header"><div><span className="eyebrow">MAKE IT YOURS</span><h2 id="item-detail-title">Item details</h2></div><button className="icon-button" onClick={close} disabled={busy} aria-label="Close item details"><Icon name="close" /></button></header>
    <div className="dialog-content">
      {item.section === 'inbox' && <div className="inbox-guidance"><Icon name="inbox" /><p>A thought can become a task, or a note worth keeping. You decide where it goes next.</p></div>}
      <form ref={formRef} onSubmit={save} onChange={() => { formRef.current.dataset.dirty = 'true' }}>
        <fieldset disabled={busy} className="plain-fieldset editor-fields">
          <label>Title<textarea rows={2} value={title} onChange={(e) => setTitle(e.target.value)} required /></label>
          <label>Description<textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="A little more context, if you need it…" /></label>
          <div className="field-pair"><label>Save as<select value={type} onChange={(e) => { setType(e.target.value); if (e.target.value === 'note' && section === 'cleared') { setSection('inbox'); setSectionTouched(true) } }}><option value="note">Note</option><option value="task">Task</option></select></label><label>Place in<select value={sectionTouched ? section : item.section} onChange={(e) => { setSection(e.target.value); setSectionTouched(true); if (e.target.value !== 'cleared') setSectionMode('manual') }}>{Object.entries(sections).filter(([key]) => type === 'task' || key !== 'cleared').map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label></div>
          {type === 'task' && sectionMode === 'manual' && <small>Manually placed · <button type="button" className="text-button" onClick={() => {
            setSectionMode('automatic'); setSectionModeTouched(true); formRef.current.dataset.dirty = 'true'
          }}>Reset to automatic</button></small>}
          <ScheduleFields value={schedule} onChange={setSchedule} />
          <label className="checkbox-label"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} />Keep in Archive</label>
          {error && <p role="alert" className="inline-error">{error}</p>}
          <div className="form-actions"><button className="text-button danger" type="button" onClick={remove}>Delete item</button><button className="button primary" type="submit" disabled={!title.trim()}>{busy ? 'Saving…' : 'Save changes'}<Icon name="check" size={15} /></button></div>
        </fieldset>
      </form>
      <ReminderList item={item} />
      {item.capture_id && <details className="source-capture"><summary>Original capture</summary>{sourceError ? <p className="inline-error" role="alert">{sourceError}</p> : <p>{source === null ? 'Loading original thought…' : source}</p>}</details>}
      <div className="future-actions"><span><Icon name="chat" size={15} />Organize with AI <small>Coming later</small></span><span><Icon name="calendar" size={15} />Create calendar event <small>Coming later</small></span></div>
    </div>
  </dialog>
}
