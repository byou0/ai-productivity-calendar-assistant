import { useConfirmation } from '../utils/confirmAction'
import { useRef, useState } from 'react'
import { ItemRow } from './ItemList'
import Icon from './Icon'
import { archiveDeletionPrompt, deleteArchivedItems, selectedArchivedItems } from '../utils/archive'
import './ArchiveList.css'

export default function ArchiveList({ items, onSelect, onRestore, onDelete, busyIds, query = '', hasArchivedItems = items.length > 0, onNavigate, onClearSearch }) {
  const confirm = useConfirmation()
  const [type, setType] = useState('all')
  const [selection, setSelection] = useState({ scope: '', ids: new Set() })
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const running = useRef(false)
  const scope = `${query}:${type}`
  const selected = selection.scope === scope ? selection.ids : new Set()
  const setSelected = (next) => setSelection((current) => ({ scope, ids: typeof next === 'function' ? next(current.scope === scope ? current.ids : new Set()) : next }))
  const shown = items.filter((item) => item.archived_at && (type === 'all' || item.type === type))
  const chosen = selectedArchivedItems(shown, selected)
  const allSelected = shown.length > 0 && chosen.length === shown.length

  function select(id, checked) {
    setSelected((current) => { const next = new Set(current); if (checked) next.add(id); else next.delete(id); return next })
  }

  async function remove(records) {
    if (running.current || !records.length) return
    running.current = true
    try {
      if (!await confirm(archiveDeletionPrompt(records))) return
      setBusy(true); setResult(null)
      const outcomes = await deleteArchivedItems(records, onDelete)
      setSelected(new Set(outcomes.failed.map((item) => item.id)))
      setResult(outcomes)
    } finally { running.current = false; setBusy(false) }
  }

  async function restore(item) {
    if (running.current) return
    running.current = true; setBusy(true); setResult(null)
    try {
      await onRestore(item)
      select(item.id, false)
      setResult({ restored: item.title, succeeded: [], failed: [] })
    } catch (error) { setResult({ restoreFailed: true, succeeded: [], failed: [{ id: item.id, title: item.title, message: error.message }] }) }
    finally { running.current = false; setBusy(false) }
  }

  return <section className="section-box archive-list" aria-busy={busy}>
    <header className="section-heading"><span className="section-icon"><Icon name="archive" size={19} /></span><div><h2>Your archive<span className="section-count">{shown.length}</span></h2><p>Restore items to your workspace, or permanently delete what you no longer need.</p></div></header>
    {(shown.length > 0 || type !== 'all') && <div className="archive-toolbar">
      <label className="checkbox-label"><input type="checkbox" checked={allSelected} ref={(node) => { if (node) node.indeterminate = chosen.length > 0 && !allSelected }} disabled={busy || !shown.length} onChange={(event) => setSelected(event.target.checked ? new Set(shown.map((item) => item.id)) : new Set())} />Select all {shown.length} matching items</label>
      <label>Show <select value={type} disabled={busy} onChange={(event) => { setType(event.target.value); setSelected(new Set()) }}><option value="all">Tasks & notes</option><option value="task">Tasks</option><option value="note">Notes</option></select></label>
      <span role="status">{chosen.length} selected</span>
      <button className="button secondary danger" disabled={busy || !chosen.length} onClick={() => remove(chosen)}>{busy ? 'Working…' : `Delete selected${chosen.length ? ` (${chosen.length})` : ''}`}</button>
    </div>}
    {result && <div className="archive-result" role={result.failed.length ? 'alert' : 'status'}>
      {result.restored ? <p>Restored “{result.restored}” to its saved section.</p> : result.restoreFailed ? <p>Could not restore this item.</p> : <p>{result.succeeded.length} item{result.succeeded.length === 1 ? '' : 's'} permanently deleted.{result.failed.length ? ` ${result.failed.length} could not be deleted and were not removed from the list.` : ''}</p>}
      {result.failed.length > 0 && <ul>{result.failed.map((item) => <li key={item.id}><strong>{item.title}</strong>: {item.message}</li>)}</ul>}
    </div>}
    <div className="section-items">{shown.length ? shown.map((item) => <ItemRow key={item.id} item={item} onSelect={onSelect} busy={busy || busyIds.has(item.id)} showSection selected={selected.has(item.id)} onSelection={(checked) => select(item.id, checked)} onRestore={() => restore(item)} onDelete={() => remove([item])} />) : <div className="empty-section archive-empty"><h3>{query || type !== 'all' ? 'No matching archived items' : 'Nothing archived yet'}</h3><p>{query || type !== 'all' ? 'Try a different search or show all item types.' : 'Archive keeps tasks and notes out of your active workspace without deleting them. You can restore them here whenever you need them.'}</p>{query || type !== 'all' ? <button className="button secondary" onClick={() => { setType('all'); setSelected(new Set()); onClearSearch?.() }}>{type !== 'all' ? 'Clear filters' : 'Clear search'}</button> : !hasArchivedItems && <a className="button secondary" href="#tasks" onClick={onNavigate ? (event) => { event.preventDefault(); onNavigate() } : undefined}>Tasks &amp; notes<Icon name="arrow" size={14} /></a>}</div>}</div>
  </section>
}
