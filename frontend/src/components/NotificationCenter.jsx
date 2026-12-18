import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { bindChatState } from '../utils/chat'
import { workspaceScope } from '../auth/workspace'
import { browserSupport, notificationDevice, showBrowserNotification } from '../utils/notifications'
import ReminderChoice from './ReminderChoice'
import Icon from './Icon'
import './NotificationCenter.css'

function RuleSettings({ rule, onSaved }) {
  const [timing, setTiming] = useState({ ...rule.timing, enabled: Boolean(rule.enabled) })
  const [revision, setRevision] = useState(rule.revision)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const lock = useRef(false)
  async function save(event) {
    event.preventDefault()
    if (lock.current) return
    lock.current = true; setBusy(true); setError('')
    try { const saved = await api.saveNotificationRule(rule.id, { ...timing, timezone: rule.effective_timezone || timing.timezone, expected_revision: revision }); setRevision(saved.revision); onSaved() }
    catch (failure) { setError(failure.message) }
    finally { lock.current = false; setBusy(false) }
  }
  return <form className="notification-rule" onSubmit={save}>
    <strong>{rule.title}</strong>
    <p className="field-hint">{rule.next_scheduled_at ? `Scheduled for ${new Date(rule.next_scheduled_at).toLocaleString()}` : rule.enabled ? 'No upcoming alert currently scheduled.' : 'Reminder disabled.'}</p>
    <ReminderChoice value={{ ...timing, timezone: rule.effective_timezone || timing.timezone }} onChange={setTiming} disabled={busy} label="Reminder enabled" />
    {rule.last_error && <p className="field-hint">This reminder's source is unavailable or inactive.</p>}
    {error && <p role="alert" className="inline-error">{error} <button type="button" className="text-button" onClick={() => { setTiming({ ...rule.timing, enabled: Boolean(rule.enabled) }); setRevision(rule.revision); setError('') }}>Reload reminder</button></p>}
    <button className="button secondary" disabled={busy}>{busy ? 'Saving…' : 'Save reminder'}</button>
  </form>
}

export default function NotificationCenter({ onOpen, embedded = false }) {
  const [boundary] = useState(workspaceScope)
  const [storage] = useState(bindChatState)
  const [open, setOpen] = useState(embedded)
  const [manage, setManage] = useState(embedded)
  const [offset, setOffset] = useState(0)
  const [refresh, setRefresh] = useState(0)
  const [state, setState] = useState({ key: '', data: null, rules: null, error: '' })
  const [permission, setPermission] = useState(() => browserSupport() ? Notification.permission : 'unsupported')
  const [alerts, setAlerts] = useState(() => storage.read('notifications.alerts', false))
  const shown = useRef(new Set())
  const [actionError, setActionError] = useState('')
  const [reading, setReading] = useState(new Set())
  const panel = useRef(null)
  const bell = useRef(null)
  const start = useRef(new Date().toISOString())
  const device = useRef(null)
  const readLock = useRef(new Set())
  const permissionLock = useRef(false)
  const key = `${manage}:${offset}:${refresh}`
  const loading = state.key !== key

  async function visit(record) {
    if (!boundary.active()) return
    try { const resolved = await api.notificationTarget(record.id); await onOpen(resolved.target); await api.notificationRead(record.id, true); setOpen(false); setRefresh((value) => value + 1) }
    catch (failure) { setActionError(failure.message); setOpen(true) }
  }

  useEffect(() => {
    const close = () => { for (const alert of shown.current) alert.close(); shown.current.clear() }
    boundary.signal.addEventListener('abort', close)
    return () => { boundary.signal.removeEventListener('abort', close); close() }
  }, [boundary])

  useEffect(() => {
    const tick = () => { if (!document.hidden || alerts) setRefresh((value) => value + 1) }
    const timer = window.setInterval(tick, 15000)
    document.addEventListener('visibilitychange', tick)
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', tick) }
  }, [alerts])

  useEffect(() => {
    const controller = new AbortController()
    Promise.allSettled([api.notifications(manage ? 0 : offset, controller.signal), manage ? api.notificationRules(offset, controller.signal) : Promise.resolve(null)]).then(async (results) => {
      if (controller.signal.aborted) return
      const failure = results.find((result) => result.status === 'rejected')?.reason
      const mismatch = failure?.code === 'notification_profile_mismatch'
      setState((previous) => ({ key, data: mismatch ? null : results[0].status === 'fulfilled' ? results[0].value : previous.data,
        rules: mismatch ? null : results[1].status === 'fulfilled' ? results[1].value : previous.rules, error: failure?.message || '' }))
      if (browserSupport()) setPermission(Notification.permission)
      if (!mismatch && results[0].status === 'fulfilled' && alerts && browserSupport() && Notification.permission === 'granted') {
        device.current ||= notificationDevice(storage)
        const claims = await api.claimBrowserNotifications({ device_id: device.current, since: start.current }, controller.signal)
        if (controller.signal.aborted) return
        for (const record of claims.records) {
          try {
            if (boundary.active()) {
              const alert = showBrowserNotification(record, visit)
              shown.current.add(alert)
              alert.onclose = () => shown.current.delete(alert)
            }
          }
          catch { setActionError('Browser alerts are unavailable here. Your reminders remain in Notifications.') }
        }
      }
    }).catch((failure) => {
      if (!controller.signal.aborted && failure.name !== 'AbortError') setState((previous) => ({ key,
        data: failure.code === 'notification_profile_mismatch' ? null : previous.data,
        rules: failure.code === 'notification_profile_mismatch' ? null : previous.rules, error: failure.message }))
    })
    return () => controller.abort()
  // visit uses current navigation callbacks; polling is driven only by these keys.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, manage, offset, alerts])

  useEffect(() => {
    if (!open || embedded) return
    panel.current?.querySelector('.notification-panel button')?.focus()
    const outside = (event) => { if (!panel.current?.contains(event.target)) setOpen(false) }
    const escape = (event) => { if (event.key === 'Escape') { setOpen(false); bell.current?.focus() } }
    document.addEventListener('pointerdown', outside); document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', escape) }
  }, [open, embedded])

  async function browserAlerts() {
    if (alerts) { setAlerts(false); storage.write('notifications.alerts', false); return }
    if (!browserSupport() || Notification.permission === 'denied' || permissionLock.current) return
    permissionLock.current = true
    try {
      const result = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission()
      if (!boundary.active()) return
      setPermission(result)
      if (result === 'granted') { setAlerts(true); storage.write('notifications.alerts', true) }
    } catch { setActionError('Browser permission could not be requested. In-app notifications still work.') }
    finally { permissionLock.current = false }
  }

  async function read(record) {
    if (readLock.current.has(record.id)) return
    readLock.current.add(record.id)
    setReading((current) => new Set(current).add(record.id))
    try { await api.notificationRead(record.id, !record.read_at); setRefresh((value) => value + 1) }
    catch (failure) { setActionError(failure.message) }
    finally { readLock.current.delete(record.id); setReading((current) => { const next = new Set(current); next.delete(record.id); return next }) }
  }

  async function dismiss(record) {
    if (readLock.current.has(record.id)) return
    readLock.current.add(record.id); setReading((current) => new Set(current).add(record.id))
    try { await api.dismissNotification(record.id); setRefresh((value) => value + 1) }
    catch (failure) { setActionError(failure.message) }
    finally { readLock.current.delete(record.id); setReading((current) => { const next = new Set(current); next.delete(record.id); return next }) }
  }

  const unread = state.data?.unread_count || 0
  const more = manage ? state.rules?.has_more : state.data?.has_more
  return <div className={`notification-center ${embedded ? 'settings-notifications' : ''}`} ref={panel}>
    {!embedded && <button ref={bell} className="icon-button notification-bell" aria-label={`Notifications, ${unread} unread`} aria-expanded={open} aria-controls="notification-panel" onClick={() => setOpen(!open)}><Icon name="bell" />{unread > 0 && <span className="notification-count">{unread > 99 ? '99+' : unread}</span>}</button>}
    <section id="notification-panel" className="notification-panel motion-popover" hidden={!open} inert={!open} aria-hidden={!open} data-open={open || undefined} aria-label="Notifications">
      <header><h2>Notifications</h2><button className="text-button" onClick={() => { setManage(!manage); setOffset(0); setActionError('') }}>{manage ? 'Back to notifications' : 'Manage reminders'}</button>{!embedded && <button className="icon-button notification-close" aria-label="Close notifications" onClick={() => { setOpen(false); bell.current?.focus() }}><Icon name="close" /></button>}</header>
      {manage && <div className="notification-delivery-guidance"><h3>Delivery settings</h3><p className="field-hint">Scheduled app alerts are saved in Notifications. Each date-only rule uses its chosen local hour. Browser pop-ups are optional and only appear while Dehaze is open.</p>
      {permission === 'unsupported' ? <p className="field-hint">Browser alerts are unavailable here. In-app notifications still work.</p>
        : permission === 'denied' ? <p className="field-hint">Browser alerts are blocked. You can change this in browser settings.</p>
          : <button className="button secondary" onClick={browserAlerts}>{alerts ? 'Turn off browser alerts' : 'Enable browser alerts'}</button>}</div>}
      {loading && <p className="field-hint" role="status">{state.data ? 'Refreshing…' : 'Loading notifications…'}</p>}
      {(state.error || actionError) && <p className="inline-error" role="alert">{actionError || state.error} <button className="text-button" onClick={() => { setActionError(''); setRefresh((value) => value + 1) }}>Retry</button></p>}
      {manage ? state.rules && (state.rules.records.length ? state.rules.records.map((rule) => <RuleSettings key={rule.id} rule={rule} onSaved={() => setRefresh((value) => value + 1)} />) : <p>No reminder rules yet. You can add one when creating a dated task or confirming an eligible action.</p>)
        : state.data && (state.data.records.length ? <ul className="notification-list">{state.data.records.map((record) => <li key={record.id} className={record.read_at ? 'is-read' : 'is-unread'}>
          <button className="notification-open" onClick={() => visit(record)}><strong>{record.title}</strong><time dateTime={record.scheduled_at}>{new Date(record.scheduled_at).toLocaleString()}</time></button>
          <div className="action-controls"><button className="text-button" disabled={reading.has(record.id)} aria-busy={reading.has(record.id)} onClick={() => read(record)}>{reading.has(record.id) ? 'Saving…' : record.read_at ? 'Mark unread' : 'Mark read'}</button>
          <button className="text-button" disabled={reading.has(record.id)} aria-label={`Dismiss ${record.title}`} onClick={() => dismiss(record)}>Dismiss</button></div>
        </li>)}</ul> : <p>No notifications yet. Saved reminders appear here when they become due.</p>)}
      {(offset > 0 || more) && <nav className="cleared-pagination" aria-label="Notification pages">
        <button className="button secondary" disabled={loading || offset === 0} onClick={() => setOffset(Math.max(0, offset - (manage ? 50 : 30)))}>Previous</button>
        <button className="button secondary" disabled={loading || !more || offset >= 5000} onClick={() => setOffset(offset + (manage ? 50 : 30))}>Next</button>
      </nav>}
      {!manage && <p className="field-hint notification-delivery-status">{permission === 'denied' ? 'Browser pop-ups blocked. In-app alerts remain available.' : permission === 'granted' && alerts ? 'Browser pop-ups enabled while Dehaze is open.' : 'In-app alerts are available here. Optional browser delivery is in Manage reminders.'}</p>}
    </section>
  </div>
}
