import { newReminderTiming } from '../settings/state.js'
import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import ReminderChoice from './ReminderChoice'
import { browserSupport } from '../utils/notifications'

export default function SourceReminderSettings({ kind, id, revision, calendarId = null, sourceTimezone, timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', dateOnly = true, embedded = false }) {
  const [rule, setRule] = useState(null)
  const [timing, setTiming] = useState(() => newReminderTiming(timezone))
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const request = useRef(crypto.randomUUID())
  const lock = useRef(false)
  useEffect(() => {
    const controller = new AbortController()
    api.sourceNotificationRules(kind, String(id), calendarId, controller.signal).then((data) => {
      if (controller.signal.aborted) return
      const found = data.records[0]
      if (found) { setRule(found); setTiming({ ...found.timing, timezone: found.effective_timezone || found.timing.timezone, enabled: Boolean(found.enabled) }) }
      setReady(true)
    }).catch((failure) => { if (!controller.signal.aborted && failure.name !== 'AbortError') setError(failure.message) })
    return () => controller.abort()
  }, [kind, id, calendarId])
  async function save(event) {
    event.preventDefault()
    if (lock.current) return
    lock.current = true; setBusy(true); setError(''); setSaved(false)
    try {
      const settings = { ...timing, timezone: sourceTimezone || timing.timezone }
      const result = rule
        ? await api.saveNotificationRule(rule.id, { ...settings, expected_revision: rule.revision })
        : await api.createNotificationRule({ ...settings, source_kind: kind, source_id: String(id), calendar_id: calendarId, expected_revision: revision, request_id: request.current })
      setRule(result); setSaved(true)
      try {
        const fresh=await api.sourceNotificationRules(kind,String(id),calendarId)
        setRule(fresh.records.find((entry) => entry.id===result.id) || result)
      } catch { setError('Reminder saved. Reload this item to check its next scheduled alert.') }
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setBusy(false) }
  }
  const Container = embedded ? 'section' : 'form'
  return <Container className="source-reminder-settings" onSubmit={embedded ? undefined : save} onChange={embedded ? (event) => event.stopPropagation() : undefined}>
    <h3>App reminder</h3>
    <p className="field-hint">Uses the currently saved schedule; save task schedule changes first. Scheduled in-app alerts appear in Notifications. Browser pop-ups are optional while Dehaze is open.</p>
    {rule && <p className="field-hint">Saved rule: {rule.enabled ? `enabled · ${rule.timing.offset_minutes} minutes before · ${rule.effective_timezone || rule.timing.timezone}` : 'disabled'}.{rule.next_scheduled_at ? ` Scheduled for ${new Date(rule.next_scheduled_at).toLocaleString()}.` : rule.enabled ? ' No upcoming alert is currently scheduled; the source may be completed, paused, or awaiting reconciliation.' : ''}</p>}
    <p className="field-hint">Browser alerts: {!browserSupport() ? 'unavailable in this browser' : Notification.permission === 'denied' ? 'blocked; in-app alerts are still available' : Notification.permission === 'granted' ? 'permission granted; enable delivery in Notifications' : 'not enabled; allow them in Notifications if wanted'}.</p>
    {!ready && !error && <p role="status" className="field-hint">Loading reminder settings…</p>}
    {ready && <><ReminderChoice value={{ ...timing, timezone: sourceTimezone || timing.timezone }} onChange={(value) => { setTiming(value); setSaved(false) }} disabled={busy} dateOnly={dateOnly} label="Reminder enabled" /><button type={embedded ? 'button' : 'submit'} onClick={embedded ? save : undefined} className="button secondary" disabled={busy || !rule && !timing.enabled}>{busy ? 'Saving…' : 'Save reminder'}</button></>}
    {saved && <p role="status" className="field-hint">Reminder settings saved.</p>}
    {error && <p role="alert" className="inline-error">{error}</p>}
  </Container>
}
