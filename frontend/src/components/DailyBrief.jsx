import SettingSwitch from './SettingSwitch'
import { organizationZone } from '../settings/state.js'
import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { bindChatState } from '../utils/chat'
import { dailyBrief } from '../utils/dailyBrief'

export default function DailyBrief({ items, loading, incomplete, onOpen, onReference, revision = 0, aiEnabled = false }) {
  const brief = dailyBrief(items)
  const [reply, setReply] = useState(null)
  const [busy, setBusy] = useState(false)
  const [storage] = useState(bindChatState)
  const [calendar, setCalendar] = useState(() => storage.read('daily-brief.calendar', false))
  const [attempt, setAttempt] = useState(0)
  const [day, setDay] = useState(() => new Date().toLocaleDateString())
  useEffect(() => { const timer = setInterval(() => setDay(new Date().toLocaleDateString()), 60000); return () => clearInterval(timer) }, [])
  const force = useRef(false)
  const signature = JSON.stringify(items.map(item => [item.id, item.revision, item.section, item.recurrence?.outstanding]))
  const requestKey = JSON.stringify([signature, calendar, revision, day, organizationZone(), aiEnabled])
  const result = reply?.key === requestKey ? reply.value : null
  useEffect(() => {
    if (loading || incomplete) return
    const controller = new AbortController()
    let current = true
    const refresh = force.current
    force.current = false
    Promise.resolve().then(() => { if (!current) return null; setBusy(true); return api.dailyBrief({ refresh: aiEnabled && refresh, include_calendar: calendar }, controller.signal) })
      .then(value => { if (current) setReply({ key: requestKey, value }) })
      .catch(() => { if (current) setReply(null) })
      .finally(() => { if (current) setBusy(false) })
    return () => { current = false; controller.abort() }
  }, [requestKey, calendar, attempt, loading, incomplete, aiEnabled])
  return <section className="daily-brief" aria-labelledby="daily-brief-title">
    <div><h2 id="daily-brief-title">Daily brief</h2>
      <p role="status">{loading ? 'Checking your day…' : incomplete ? 'Showing available tasks while your workspace reconnects.' : result?.summary || (brief.overdue + brief.dueToday + brief.upcoming
        ? `${brief.overdue} overdue · ${brief.dueToday} due today · ${brief.upcoming} due in the next 7 days.`
        : 'No dated tasks need attention in the next 7 days.')}</p>
      <div className="brief-meta"><small>{result?.updated_at ? `Updated ${new Date(result.updated_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}` : 'From your saved deadlines'}{result?.mode === 'assisted' ? ' · AI-assisted' : ''}{result?.stale ? ' · Updates available' : ''}{result?.processing ? ' · Preparing your brief' : ''}</small><button type="button" className="text-button" disabled={busy || loading || incomplete} onClick={() => { force.current = true; setAttempt(value => value + 1) }}>{busy ? 'Checking...' : aiEnabled ? 'Refresh with AI' : 'Refresh'}</button></div>
      {!aiEnabled && <small>AI assistance is off. <a href="#settings" onClick={()=>storage.write('settings.category','assistant')}>Manage in AI settings</a></small>}
      {result?.refresh_available_at && <small role="status">Recently updated. You can refresh again shortly.</small>}
      {result?.items?.length > 0 && <details className="brief-details"><summary>A few things to keep in mind</summary><ul>{result.items.map(item => <li key={item.key}><button className="text-button" type="button" onClick={() => onReference?.(item)}>{item.title}</button><span>{item.observation}</span></li>)}</ul></details>}
      <details className="brief-options"><summary>Brief preferences</summary><SettingSwitch label="Include my connected Calendar" checked={calendar} onChange={enabled=>{setCalendar(enabled);storage.write('daily-brief.calendar',enabled)}} descriptionId="daily-brief-calendar-help" /><p className="field-hint" id="daily-brief-calendar-help">When enabled, titles and dates from your selected Calendar may be sent to OpenAI for this brief. No events are changed.</p></details>
    </div><button className="button secondary" type="button" onClick={onOpen}>Open tasks</button>
  </section>
}
