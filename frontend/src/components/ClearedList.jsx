import { useEffect, useState } from 'react'
import { api } from '../api/client'
import ItemList from './ItemList'
import './ClearedList.css'

export default function ClearedList({ query = '', type = 'all', refreshKey = '', listProps }) {
  const [offset, setOffset] = useState(0)
  const [retry, setRetry] = useState(0)
  const [state, setState] = useState({ key: null, data: null, error: '' })
  const key = `${offset}:${query}:${type}:${refreshKey}:${retry}`
  const loading = state.key !== key
  useEffect(() => {
    const controller = new AbortController()
    api.cleared(query, type, offset, controller.signal).then((data) => { if (!controller.signal.aborted) setState({ key, data, error: '' }) }).catch((failure) => {
      if (!controller.signal.aborted && failure.name !== 'AbortError') setState((previous) => ({ key, data: previous.data, error: failure.message }))
    })
    return () => controller.abort()
  }, [offset, query, type, key])
  return <div className="cleared-list" aria-busy={loading}>
    {state.data && <div className="progress-summary"><strong>{state.data.completed_this_week} completed this week</strong><p>Tasks and recurring occurrences. Week starts Monday.</p></div>}
    {state.error && <p className="inline-error" role="alert">{state.error} <button className="text-button" onClick={() => setRetry((value) => value + 1)}>Retry completed work</button></p>}
    {loading && <p role="status" className="field-hint">{state.data ? 'Refreshing completed work…' : 'Loading completed work…'}</p>}
    {state.data && <ItemList {...listProps} title="Cleared" subtitle="Completed tasks, with recurring work grouped by task." items={state.data.records} showSection emptyText={query ? 'No matching completed work.' : 'Completed work will appear here.'} />}
    {state.data && (offset > 0 || state.data.has_more) && <nav className="cleared-pagination" aria-label="Completed work pages">
      <button className="button secondary" disabled={loading || offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>Previous</button>
      <span className="field-hint">{state.data.records.length ? `${state.data.offset + 1}–${state.data.offset + state.data.records.length}` : 'No entries on this page'}</span>
      <button className="button secondary" disabled={loading || Boolean(state.error) || !state.data.has_more || offset >= 5000} onClick={() => setOffset(offset + 50)}>Next</button>
      {offset >= 5000 && state.data.has_more && <span className="field-hint">Refine your search to reach older work.</span>}
    </nav>}
  </div>
}
