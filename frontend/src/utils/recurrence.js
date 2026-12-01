export const localDay = () => {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}
export const newSchedule = () => ({ frequency: 'daily', start_date: localDay(), weekdays: [], scheduled_time: null, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' })
export function markPayload(record, status = 'completed', requestId = crypto.randomUUID()) {
  return { request_id: requestId, expected_revision: record.revision, status,
    ...(record.outstanding ? { rule_id: record.outstanding.rule_id, occurrence_date: record.outstanding.occurrence_date } : {}) }
}
export function recurrenceLabel(record) {
  if (record.paused) return 'Paused'
  if (record.outstanding) return `${record.outstanding.overdue ? 'Overdue · ' : 'Due · '}${record.outstanding.occurrence_date}`
  if (record.next_occurrence) return `Next · ${record.next_occurrence.occurrence_date}`
  if (record.schedule) return 'No occurrence due'
  if (!record.last_completed_at) return 'Not marked yet'
  const days = Math.floor(Math.max(0, Date.now() - Date.parse(record.last_completed_at)) / 86400000)
  return days === 0 ? 'Marked today' : `Last marked ${days} ${days === 1 ? 'day' : 'days'} ago`
}
