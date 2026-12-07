import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import Icon from './Icon'
import { displayDate } from '../utils/dates'
import { PriorityBadge } from './PriorityField'

function cadence(schedule, active = true) {
  const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
  const label = schedule.frequency === 'monthly' ? `Monthly · Day ${schedule.day_of_month}`
    : schedule.frequency === 'weekdays' ? schedule.weekdays.map((day) => days[day]).join(' · ')
      : schedule.frequency === 'weekly' ? `Weekly · ${displayDate(schedule.start_date, { weekday: 'long' })}` : 'Daily'
  return `${label}${schedule.scheduled_time ? ` · ${schedule.scheduled_time.slice(0, 5)} (${schedule.timezone})` : ''}${active ? '' : ' · Recurrence removed'}`
}

function CompletionHistory({ item, onReopenOccurrence, busy }) {
  const [offset, setOffset] = useState(0)
  const [retry, setRetry] = useState(0)
  const [state, setState] = useState({ item: null, offset: -1, retry: -1, data: null, error: '' })
  const loading = state.item !== item || state.offset !== offset || state.retry !== retry
  useEffect(() => {
    const controller = new AbortController()
    api.taskCompletions(item.parent_item_id, offset, controller.signal).then((data) => {
      if (!controller.signal.aborted) setState({ item, offset, retry, data, error: '' })
    }).catch((failure) => {
      if (!controller.signal.aborted && failure.name !== 'AbortError') setState((previous) => ({ item, offset, retry, data: previous.data, error: failure.message }))
    })
    return () => controller.abort()
  }, [item, offset, retry])
  return <div className="completed-history" aria-busy={loading}>
    {loading && <p className="field-hint" role="status">Loading completed occurrences…</p>}
    {state.error && <p className="inline-error" role="alert">{state.error} <button className="text-button" onClick={() => setRetry((value) => value + 1)}>Retry history</button></p>}
    {state.data && <>
      <ul>{state.data.records.map((row) => <li key={row.id}>
        {(row.can_reopen || !row.parent_revision) && onReopenOccurrence && <button type="button" className="task-check checked" aria-pressed="true"
          aria-label={`Reopen ${item.title} occurrence scheduled ${row.occurrence_date}`} disabled={busy || loading}
          title="Reopen this occurrence only" onClick={() => onReopenOccurrence(row)}><Icon name="check" size={13} /></button>}
        <span>Scheduled <time dateTime={row.scheduled_at || row.occurrence_date}>{row.scheduled_at
          ? `${new Date(row.scheduled_at).toLocaleString(undefined, { timeZone: row.timezone, month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' })} (${row.timezone})`
          : displayDate(row.occurrence_date, { month: 'short', day: 'numeric', year: 'numeric' })}</time></span>
        <span>Completed <time dateTime={row.completed_at} title={new Date(row.completed_at).toLocaleString()}>{new Date(row.completed_at).toLocaleString()}</time></span>
      </li>)}</ul>
      {state.data.records.some(row => !row.can_reopen) && <p className="field-hint">Completions from an inactive or replaced schedule are read-only.</p>}
      {!state.data.records.length && !loading && <p>No completed occurrences on this page.</p>}
      {(offset > 0 || state.data.has_more) && <nav className="cleared-pagination" aria-label={`${item.title} history pages`}>
        <button className="button secondary" disabled={loading || offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))}>Previous occurrences</button>
        <button className="button secondary" disabled={loading || Boolean(state.error) || !state.data.has_more || offset >= 5000} onClick={() => setOffset(offset + 20)}>Next occurrences</button>
      </nav>}
    </>}
  </div>
}

export default function ClearedRecurringTask({ item, onSelect, onReopenOccurrence, busy = false }) {
  const [expanded, setExpanded] = useState(false)
  const [feedback, setFeedback] = useState(null)
  const actionLock = useRef(false)
  async function reopen(row) {
    if (busy || actionLock.current) return
    actionLock.current = true; setFeedback(null)
    try {
      const result = await onReopenOccurrence(row)
      if (result?.ok) setFeedback({ message: `Reopened occurrence scheduled ${result.occurrence_date}. Other completions were kept.` })
      else if (result?.message) setFeedback({ message: result.message, error: true })
    } catch (failure) { setFeedback({ message: failure.message, error: true }) }
    finally { actionLock.current = false }
  }
  const restricted = item.recurrence_active === false || item.can_reopen === false && Boolean(item.latest_mark_id)
  const reason = 'This completion belongs to an inactive or replaced schedule. Its history is read-only.'
  return <div className="item-row recurring-task-row">
    {onReopenOccurrence ? <button type="button" className="task-check checked" aria-pressed="true" disabled={busy || restricted}
      aria-label={`Reopen latest completed occurrence of ${item.title}`} aria-describedby={restricted ? `reopen-reason-${item.id}` : undefined}
      title={restricted ? reason : item.latest_occurrence_date ? `Reopen only the occurrence scheduled ${item.latest_occurrence_date}` : 'Reopen the latest completion shown on this card'}
      onClick={() => reopen({ ...item, mark_id: item.latest_mark_id, occurrence_date: item.latest_occurrence_date })}><Icon name="check" size={13} /></button>
      : <span className="task-check checked" role="img" aria-label="Recurring task with completed history"><Icon name="check" size={13} /></span>}
    <div className="recurring-task-content">
      <strong className="item-title">{item.title}<PriorityBadge priority={item.priority} /></strong>
      {restricted && <small id={`reopen-reason-${item.id}`} className="field-hint">{reason}</small>}
      {busy && <p className="field-hint" role="status">Reopening occurrence…</p>}
      {feedback && <p className={feedback.error ? 'inline-error' : 'field-hint'} role={feedback.error ? 'alert' : 'status'}>{feedback.message}</p>}
      <span className="item-meta">{cadence(item.recurrence_schedule, item.recurrence_active)}</span>
      <span className="item-meta"><span>{item.completed_count} completed {item.completed_count === 1 ? 'occurrence' : 'occurrences'}</span><span>Last completed <time dateTime={item.completed_at} title={new Date(item.completed_at).toLocaleString()}>{new Date(item.completed_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}</time></span></span>
      <button className="text-button" onClick={() => onSelect(item)}>View task</button>
      <details onToggle={(event) => setExpanded(event.currentTarget.open)}>
        <summary aria-label={`Completed history for ${item.title}`}>Completed history</summary>
        {expanded && <CompletionHistory item={item} onReopenOccurrence={onReopenOccurrence ? reopen : undefined} busy={busy} />}
      </details>
    </div>
  </div>
}
