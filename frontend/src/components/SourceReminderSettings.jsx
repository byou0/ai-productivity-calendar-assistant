import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import ReminderChoice from './ReminderChoice'

export default function SourceReminderSettings({ kind, id, revision, calendarId = null, sourceTimezone, timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', dateOnly = true }) {
  const [rule, setRule] = useState(null)
  const [timing, setTiming] = useState({ enabled: false, offset_minutes: 0, date_hour: 9, timezone })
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
    } catch (failure) { setError(failure.message) }
    finally { lock.current = false; setBusy(false) }
  }
  return <form className="source-reminder-settings" onSubmit={save}>
    <h3>App reminder</h3>
    <p className="field-hint">Reminders use the currently saved schedule.</p>
    {!ready && !error && <p role="status" className="field-hint">Loading reminder settings…</p>}
    {ready && <><ReminderChoice value={{ ...timing, timezone: sourceTimezone || timing.timezone }} onChange={(value) => { setTiming(value); setSaved(false) }} disabled={busy} dateOnly={dateOnly} label="Reminder enabled" /><button className="button secondary" disabled={busy || !rule && !timing.enabled}>{busy ? 'Saving…' : 'Save reminder'}</button></>}
    {saved && <p role="status" className="field-hint">Reminder settings saved.</p>}
    {error && <p role="alert" className="inline-error">{error}</p>}
  </form>
}
