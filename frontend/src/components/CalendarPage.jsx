import { useConfirmation } from '../utils/confirmAction'
import { workspaceScope } from '../auth/workspace.js'
import { useCallback, useEffect, useRef, useState } from 'react'
import { baseUrl, calendarApi } from '../api/client'
import { agendaDays, agendaRange, browserZone, calendarError, connectionLabel, eventLabel, operationStorage } from '../utils/calendar'
import { displayDate, localDateKey, shiftDate } from '../utils/dates'
import CalendarEventEditor from './CalendarEventEditor'
import CalendarWeek from './CalendarWeek'
import { readCalendarView, saveCalendarView } from '../utils/calendarWeek'
import './CalendarPage.css'

export default function CalendarPage({ initialDay, initialTarget, onTargetHandled, onAsk, settingsOnly = false } = {}) {
  const confirm = useConfirmation()
  const [ownerScope] = useState(workspaceScope)
  const [config, setConfig] = useState(null)
  const [status, setStatus] = useState(null)
  const [checkedAt,setCheckedAt] = useState('')
  const [calendars, setCalendars] = useState([])
  const [calendarPage, setCalendarPage] = useState(null)
  const [calendarId, setCalendarId] = useState(initialTarget?.calendarId || '')
  const [eventResult, setEventResult] = useState({ query: null, events: [], page: null })
  const [day, setDay] = useState(() => initialDay || localDateKey())
  const [view, setView] = useState(readCalendarView)
  const [refresh, setRefresh] = useState(0)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [editor, setEditor] = useState(null)
  const [pending, setPending] = useState(null)
  const [canonicalUrl, setCanonicalUrl] = useState('')
  const popup = useRef(null)
  const authorization = useRef(null)
  const oauthBridge = useRef(null)
  const mounted = useRef(true)
  const requestVersion = useRef(0)
  const busyRef = useRef(false)
  const storage = useRef(null)
  const selected = calendars.find((entry) => entry.id === calendarId)
  const writable = ['owner', 'writer'].includes(selected?.access_role)
  const accountId = config?.account_id
  const eventScope = JSON.stringify([accountId, calendarId, day])
  const eventQuery = JSON.stringify([eventScope, refresh])
  const events = status?.connected && eventResult.scope === eventScope ? eventResult.events : []
  const eventPage = eventResult.query === eventQuery ? eventResult.page : null
  const eventLoading = Boolean(!settingsOnly && status?.connected && calendarId && eventResult.query !== eventQuery)
  const handleError = useCallback((failure) => {
    setError(calendarError(failure))
    if (failure.status === 401 || failure.code === 'calendar_disconnected') setStatus((before) => before && ({ ...before, connected: false, requires_reauthorization: true }))
  }, [])

  useEffect(() => {
    const changed = () => setRefresh((value) => value + 1)
    window.addEventListener('dehaze:calendar-changed', changed)
    return () => window.removeEventListener('dehaze:calendar-changed', changed)
  }, [])

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false; clearInterval(authorization.current); oauthBridge.current?.()
      if (!ownerScope.active()) { try { popup.current?.close() } catch { /* Browser isolation may prevent closing the old popup. */ } }
    }
  }, [ownerScope])

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const settings = await calendarApi.config(controller.signal)
        const connection = await calendarApi.status(settings.account_id, controller.signal)
        if (controller.signal.aborted) return
        setConfig((before) => before?.account_id === settings.account_id && before?.oauth_callback_uri === settings.oauth_callback_uri ? before : settings)
        setStatus(connection);setCheckedAt(new Date().toISOString())
        storage.current = operationStorage(settings.account_id)
        setPending(storage.current.load())
        if (connection.connected) {
          const page = await calendarApi.calendars(settings.account_id, null, controller.signal)
          if (controller.signal.aborted) return
          setCalendars(page.calendars); setCalendarPage(page.next_page_token)
          setCalendarId((before) => settingsOnly ? connection.preferred_calendar_id || '' : before || connection.preferred_calendar_id || '')
        } else { setCalendars([]); setCalendarId(''); setEventResult({ query: null, events: [], page: null }) }
      } catch (failure) {
        if (failure.name !== 'AbortError') { setError(calendarError(failure)); if (failure.status === 401) setStatus((before) => before && ({ ...before, connected: false, requires_reauthorization: true })) }
      } finally { if (!controller.signal.aborted) setLoading(false) }
    }
    load()
    return () => controller.abort()
  }, [refresh, settingsOnly])

  useEffect(() => {
    const controller = new AbortController()
    const version = ++requestVersion.current
    if (settingsOnly || !accountId || !status?.connected || !calendarId) return () => controller.abort()
    calendarApi.events(accountId, { calendarId, ...agendaRange(day) }, controller.signal)
      .then((page) => { if (version === requestVersion.current && !controller.signal.aborted) setEventResult({ query: eventQuery, scope: eventScope, events: page.events, page: page.next_page_token }) })
      .catch((failure) => {
        if (failure.name !== 'AbortError' && !controller.signal.aborted) {
          handleError(failure); setEventResult((before) => ({ query: eventQuery, scope: eventScope, events: before.scope === eventScope ? before.events : [], page: null }))
        }
      })
    return () => controller.abort()
  }, [accountId, status?.connected, calendarId, day, eventScope, eventQuery, handleError, settingsOnly])

  useEffect(() => {
    if (!accountId || loading || !status?.connected || !initialTarget || pending) return
    const controller = new AbortController()
    calendarApi.event(accountId, initialTarget.calendarId, initialTarget.id, controller.signal)
      .then((fresh) => {
        if (controller.signal.aborted) return
        const destination = calendars.find((entry) => entry.id === initialTarget.calendarId)
          || { id: initialTarget.calendarId, title: 'Selected calendar', access_role: 'reader' }
        setCalendarId(fresh.calendar_id)
        setDay(fresh.start.date || localDateKey(new Date(fresh.start.dateTime)))
        setEditor({ event: fresh, calendar: destination }); onTargetHandled?.(null)
      })
      .catch((failure) => {
        if (!controller.signal.aborted) { handleError(failure); onTargetHandled?.(null) }
      })
    return () => controller.abort()
  }, [accountId, loading, status?.connected, initialTarget, pending, calendars, onTargetHandled, handleError])

  async function act(work) {
    if (busyRef.current) return
    busyRef.current = true; setBusy(true); setError(''); setNotice('')
    try { await work() } catch (failure) { if (mounted.current) handleError(failure) }
    finally { busyRef.current = false; if (mounted.current) setBusy(false) }
  }

  function connect() {
    if (busyRef.current) return
    const callbackHost = new URL(config.oauth_callback_uri).hostname
    const apiHost = new URL(baseUrl, window.location.href).hostname
    if (config.local_development_only !== false && window.location.hostname !== callbackHost) {
      const canonical = new URL(window.location.href); canonical.hostname = callbackHost
      setError(`Open the app on ${callbackHost} before connecting so the authorization cookie matches.`)
      setNotice(''); setCanonicalUrl(canonical.href)
      return
    }
    if (config.local_development_only !== false && apiHost !== callbackHost) { setError('The app API address must use the same hostname as the Google callback. Use the development proxy or a matching API hostname.'); return }
    oauthBridge.current?.()
    // Open synchronously so browsers recognize the user's click, before awaiting fetch.
    popup.current = window.open('', 'dehaze-calendar-oauth', 'popup,width=620,height=720')
    if (!popup.current) { setError('Allow popups for this app, then try connecting again.'); return }
    act(async () => {
      try {
        const result = await calendarApi.connect(config.account_id)
        if (result.browser_challenge) {
          const target = popup.current
          const backendOrigin = new URL(config.oauth_callback_uri).origin
          const onReady = (event) => {
            if (event.source !== target || event.origin !== backendOrigin || event.data?.type !== 'dehaze-calendar-ready') return
            target.postMessage({ type: 'dehaze-calendar-browser', challenge: result.browser_challenge }, backendOrigin)
            oauthBridge.current?.()
          }
          window.addEventListener('message', onReady)
          const timeout = window.setTimeout(() => oauthBridge.current?.(), 600000)
          oauthBridge.current = () => { window.removeEventListener('message', onReady); clearTimeout(timeout); oauthBridge.current = null }
        }
        popup.current.location = result.authorization_url
        setStatus((before) => ({ ...before, connected: false }))
        setNotice('Complete authorization in the Google window. This page will check for the connection.')
        const started = Date.now()
        let checking = false
        clearInterval(authorization.current)
        authorization.current = window.setInterval(async () => {
          if (checking) return
          if (Date.now() - started > 600000) { clearInterval(authorization.current); if (mounted.current) setError('Authorization was not completed. Connect again when ready.'); return }
          checking = true
          try {
            const connection = await calendarApi.status(config.account_id)
            if (mounted.current && connection.connected) {
              clearInterval(authorization.current)
              try { popup.current?.close() } catch { /* Google/browser isolation may retain the completed window. */ }
              setStatus(connection); setNotice('Google Calendar connected.'); setRefresh((value) => value + 1)
            }
          } catch { /* A temporary status failure does not restart or replay OAuth. */ }
          finally { checking = false }
        }, 2000)
      } catch (failure) { oauthBridge.current?.(); try { popup.current?.close() } catch { /* The window may be isolated. */ } throw failure }
    })
  }

  async function disconnect() {
    if (pending) { setError('Resume the unfinished event request before disconnecting.'); return }
    if (!await confirm('Disconnect Google Calendar from this app? Your Google events will be kept.')) return
    act(async () => {
      clearInterval(authorization.current)
      const result = await calendarApi.disconnect(config.account_id)
      setStatus((before) => ({ ...before, connected: false, requires_reauthorization: false, preferred_calendar_id: null }))
      setCalendarId(''); setCalendars([]); setEventResult({ query: null, events: [], page: null })
      setNotice(result.revocation_confirmed ? 'Google Calendar disconnected.' : 'Disconnected locally. Google revocation could not be confirmed; you can remove app access in your Google account.')
    })
  }

  function choose(id) {
    if(busyRef.current) return
    const previous=calendarId
    setCalendarId(id);setError('');setNotice('')
    if (['owner','writer'].includes(calendars.find(entry=>entry.id===id)?.access_role)) {
      act(async()=>{
        try {
          await calendarApi.select(config.account_id,id)
          if(mounted.current) {setStatus(before=>({...before,preferred_calendar_id:id}));setNotice('Preferred calendar saved.')}
        } catch(failure) {if(mounted.current)setCalendarId(previous);throw failure}
      })
    } else if(id) setNotice('Viewing this calendar only. Your saved write destination is unchanged.')
  }

  function moreCalendars() {
    act(async () => {
      const page = await calendarApi.calendars(config.account_id, calendarPage)
      setCalendars((before) => [...new Map([...before, ...page.calendars].map((entry) => [entry.id, entry])).values()])
      setCalendarPage(page.next_page_token)
    })
  }

  function moreEvents() {
    const version = requestVersion.current
    act(async () => {
      const page = await calendarApi.events(config.account_id, { calendarId, ...agendaRange(day), pageToken: eventPage })
      if (requestVersion.current !== version) return
      setEventResult((before) => ({ ...before, events: [...new Map([...before.events, ...page.events].map((entry) => [entry.id, entry])).values()], page: page.next_page_token }))
    })
  }

  function detail(event) {
    if (pending) { setEditor({ event: pending.event, calendar: calendars.find((entry) => entry.id === pending.calendarId) || { id: pending.calendarId, title: 'Saved calendar', access_role: 'writer' } }); return }
    const destination = selected
    act(async () => {
      const fresh = await calendarApi.event(config.account_id, calendarId, event.id)
      if (mounted.current) setEditor({ event: fresh, calendar: destination })
    })
  }

  function savePending(operation) {
    setPending(operation)
    if (operation) storage.current.save(operation)
    else storage.current.clear()
  }

  function navigateDate(value) {
    try { agendaRange(value); setDay(value); setError('') }
    catch (failure) { setError(failure.message) }
  }

  return <section className={`google-calendar ${status?.connected ? 'is-connected' : ''}`} aria-label="Google Calendar" aria-busy={loading || eventLoading || busy}>
    <div className="calendar-connection"><div><strong>{connectionLabel(status)}</strong><p className="muted">Google events stay separate from your tasks and reminders.</p></div>
      <div className="calendar-buttons"><button className="button secondary" disabled={loading || busy} onClick={() => { setLoading(true); setError(''); setRefresh((value) => value + 1) }}>Refresh</button>
        {status?.connected ? <button className="text-button" disabled={busy || loading} onClick={disconnect}>Disconnect</button>
          : <button className="button primary" disabled={loading || busy || !status?.configured} onClick={connect}>Connect Google Calendar</button>}</div>
    </div>
    {loading && !events.length && <p role="status">Loading Calendar…</p>}
    {error && <p className="inline-error" role="alert">{error}</p>}
    {canonicalUrl && <a className="button secondary" href={canonicalUrl}>Open app on {new URL(canonicalUrl).hostname}</a>}
    {notice && <p role="status">{notice}</p>}
    {pending && status?.connected && <div className="calendar-recovery"><p>An event request needs recovery. Resume it before starting another write.</p><button className="button secondary" disabled={busy} onClick={() => detail(null)}>Resume request</button></div>}
    {settingsOnly && <p className="field-hint">{checkedAt ? `Connection checked at ${new Date(checkedAt).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'})}. ` : ''}Events load on Calendar refresh; Calendar push updates are not configured here. Connection and preferred-calendar changes save separately from personal defaults.</p>}
    {settingsOnly && status?.connected && <label className="editor-fields">Preferred writable calendar<select value={calendarId} disabled={busy || loading} onChange={event=>choose(event.target.value)}><option value="">Choose a calendar</option>{calendarId && !calendars.some(entry=>entry.id===calendarId && ['owner','writer'].includes(entry.access_role)) && <option value={calendarId}>{selected?.title || 'Saved preferred calendar'}</option>}{calendars.filter(entry=>['owner','writer'].includes(entry.access_role)).map(entry=><option key={entry.id} value={entry.id}>{entry.title}</option>)}</select>{calendarPage && <button className="button secondary" onClick={moreCalendars}>More calendars</button>}</label>}
    {status?.connected && !settingsOnly && <>
      <div className="calendar-controls">
      <div className="calendar-toolbar"><label>Calendar<select value={calendarId} disabled={busy || loading} onChange={(e) => choose(e.target.value)}>
        <option value="">Choose a calendar</option>
        {calendarId && !selected && <option value={calendarId}>Preferred calendar</option>}
        {calendars.map((entry) => <option key={entry.id} value={entry.id} disabled={!['owner', 'writer', 'reader'].includes(entry.access_role)}>{entry.title}{entry.access_role === 'reader' ? ' (read-only)' : entry.access_role === 'freeBusyReader' ? ' (availability only)' : ''}</option>)}
      </select></label>{calendarPage && <button className="text-button" disabled={busy} onClick={moreCalendars}>More calendars</button>}
        <button className="button primary" disabled={!writable || loading || busy || Boolean(pending)} onClick={() => setEditor({ event: null, calendar: selected })}>New event</button>
      </div>
      <div className="calendar-view-tabs" role="tablist" aria-label="Calendar view">{[['schedule', 'Schedule'], ['week', '7 days']].map(([id, label]) => <button type="button" key={id}
        id={`calendar-${id}-tab`} role="tab" aria-selected={view === id} aria-controls={`calendar-${id}-panel`} tabIndex={view === id ? 0 : -1}
        onKeyDown={(event) => {
          if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
          event.preventDefault()
          const next = event.key === 'Home' ? 'schedule' : event.key === 'End' ? 'week' : view === 'schedule' ? 'week' : 'schedule'
          setView(next); saveCalendarView(next)
          event.currentTarget.parentElement.querySelector(`#calendar-${next}-tab`).focus()
        }}
        onClick={() => { setView(id); saveCalendarView(id) }}>{label}</button>)}</div>
      <div className="calendar-toolbar"><div className="calendar-buttons"><button className="button secondary" disabled={busy} onClick={() => navigateDate(shiftDate(day, -7))} aria-label="Previous seven days">←</button><button className="button secondary" disabled={busy} onClick={() => navigateDate(localDateKey())}>Today</button><button className="button secondary" disabled={busy} onClick={() => navigateDate(shiftDate(day, 7))} aria-label="Next seven days">→</button></div><label>Starting<input type="date" value={day} onChange={(e) => { if (e.target.value) navigateDate(e.target.value) }} /></label><small>Times shown in {browserZone()}</small>{onAsk && <button className="button secondary" onClick={() => onAsk({ kind: 'date', label: `Calendar date: ${day} (${browserZone()}); calendar: ${selected?.title || calendarId || 'not selected'}` })}>Ask AI about this date</button>}</div>
      </div>
      {eventLoading && events.length > 0 && <p role="status">Updating events. Your current view is kept.</p>}
      {!calendarId ? <p>Choose a calendar to see its events.</p> : eventLoading && !events.length ? <p role="status">Loading events…</p> : <>
        {!events.length && !error && <p>No events in these seven days.</p>}
        {view === 'week' ? <div id="calendar-week-panel" role="tabpanel" aria-labelledby="calendar-week-tab"><CalendarWeek events={events} day={day} busy={busy} onSelect={detail} /></div> : <div id="calendar-schedule-panel" role="tabpanel" aria-labelledby="calendar-schedule-tab" className="calendar-agenda">{agendaDays(events, day).map((group) => <section key={group.date} className="calendar-agenda-day"><h2>{displayDate(group.date, { weekday: 'short', month: 'short', day: 'numeric' })}</h2>
          <div>{group.events.length ? group.events.map((event) => <AgendaEvent key={event.id} event={event} busy={busy} onClick={() => detail(event)} />) : <p className="muted">No events</p>}</div>
        </section>)}</div>}
        {eventPage && <button className="button secondary" disabled={busy} onClick={moreEvents}>Load more events</button>}
      </>}
    </>}
    {editor && <CalendarEventEditor accountId={config.account_id} calendar={editor.calendar} calendars={calendars}
      event={editor.event} onAsk={onAsk} day={day} pending={pending} onPending={savePending} onClose={() => setEditor(null)}
      onAuthorizationError={() => setStatus((before) => ({ ...before, connected: false, requires_reauthorization: true }))}
      onSaved={(_, kind) => { setEditor(null); setNotice(`Event ${kind === 'create' ? 'created' : kind === 'delete' ? 'deleted' : 'updated'}.`); setRefresh((value) => value + 1) }} />}
  </section>
}

export function AgendaEvent({ event, busy, onClick }) {
  return <button className="calendar-event" disabled={busy} onClick={onClick}><strong>{event.title || '(Untitled event)'}</strong><span>{eventLabel(event)}</span>{event.location && <small>{event.location}</small>}</button>
}
