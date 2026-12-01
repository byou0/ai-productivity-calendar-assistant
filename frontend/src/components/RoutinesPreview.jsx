import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { recurrenceLabel } from '../utils/recurrence'
import Icon from './Icon'

export default function RoutinesPreview({ onOpen }) {
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let controller
    function refresh() {
      controller?.abort(); controller = new AbortController()
      api.routines(controller.signal).then((result) => { setRows(result.filter((row) => row.show_in_overview && !row.paused)); setError('') }).catch((failure) => { if (failure.name !== 'AbortError') setError(failure.message) })
    }
    refresh()
    window.addEventListener('dehaze:routines-changed', refresh)
    window.addEventListener('focus', refresh)
    return () => { controller?.abort(); window.removeEventListener('dehaze:routines-changed', refresh); window.removeEventListener('focus', refresh) }
  }, [])
  return <section className="section-box routine-preview" aria-label="Routines in view">
    <header className="section-heading"><span className="section-icon"><Icon name="clock" size={19} /></span><div><h2>Routines in view</h2><p>A quiet nudge for the rhythms you choose.</p></div></header>
    {error && <p className="inline-error" role="alert">{error}</p>}
    {rows === null ? <p role="status" className="routine-preview-empty">{error ? 'Open Routines to retry.' : 'Loading routines…'}</p> : rows.length ? <ul className="routine-preview-list">{[...rows].sort((a, b) => Number(Boolean(b.outstanding?.overdue)) - Number(Boolean(a.outstanding?.overdue))).slice(0, 4).map((row) => <li key={row.id}><button className="routine-preview-link" onClick={onOpen}><strong>{row.title}</strong><span className={row.outstanding?.overdue ? 'routine-overdue' : ''}>{recurrenceLabel(row)}</span><Icon name="arrow" size={15} /></button></li>)}</ul> : <p className="routine-preview-empty">Keep a few routines in sight. Choose “Show on Overview” on their cards.</p>}
    <footer className="section-footer"><button className="text-button" onClick={onOpen}>{rows?.length ? 'View routines' : 'Choose routines'}<Icon name="arrow" size={14} /></button></footer>
  </section>
}
