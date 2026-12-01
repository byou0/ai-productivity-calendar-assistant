import { useEffect, useState } from 'react'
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

function CompletionHistory({ item }) {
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
        <span>Scheduled <time dateTime={row.scheduled_at || row.occurrence_date}>{row.scheduled_at
          ? `${new Date(row.scheduled_at).toLocaleString(undefined, { timeZone: row.timezone, month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' })} (${row.timezone})`
          : displayDate(row.occurrence_date, { month: 'short', day: 'numeric', year: 'numeric' })}</time></span>
        <span>Completed <time dateTime={row.completed_at} title={new Date(row.completed_at).toLocaleString()}>{new Date(row.completed_at).toLocaleString()}</time></span>
      </li>)}</ul>
      {!state.data.records.length && !loading && <p>No completed occurrences on this page.</p>}
      {(offset > 0 || state.data.has_more) && <nav className="cleared-pagination" aria-label={`${item.title} history pages`}>
        <button className="button secondary" disabled={loading || offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))}>Previous occurrences</button>
        <button className="button secondary" disabled={loading || Boolean(state.error) || !state.data.has_more || offset >= 5000} onClick={() => setOffset(offset + 20)}>Next occurrences</button>
      </nav>}
    </>}
  </div>
}

export default function ClearedRecurringTask({ item, onSelect }) {
  const [expanded, setExpanded] = useState(false)
  return <div className="item-row recurring-task-row">
    <span className="task-check checked" role="img" aria-label="Recurring task with completed history"><Icon name="check" size={13} /></span>
    <div className="recurring-task-content">
      <strong className="item-title">{item.title}<PriorityBadge priority={item.priority} /></strong>
      <span className="item-meta">{cadence(item.recurrence_schedule, item.recurrence_active)}</span>
      <span className="item-meta"><span>{item.completed_count} completed {item.completed_count === 1 ? 'occurrence' : 'occurrences'}</span><span>Last completed <time dateTime={item.completed_at} title={new Date(item.completed_at).toLocaleString()}>{new Date(item.completed_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}</time></span></span>
      <button className="text-button" onClick={() => onSelect(item)}>View task</button>
      <details onToggle={(event) => setExpanded(event.currentTarget.open)}>
        <summary aria-label={`Completed history for ${item.title}`}>Completed history</summary>
        {expanded && <CompletionHistory item={item} />}
      </details>
    </div>
  </div>
}
