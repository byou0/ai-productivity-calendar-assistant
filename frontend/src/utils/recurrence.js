export const localDay = () => {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}
export const newSchedule = () => ({ frequency: 'daily', start_date: localDay(), weekdays: [], day_of_month: null, scheduled_time: null, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' })
export function newScheduleFromDue(item = {}) {
  const schedule = newSchedule()
  if (item.due_date) schedule.start_date = item.due_date
  else if (item.due_at) {
    const instant = new Date(item.due_at)
    schedule.start_date = `${instant.getFullYear()}-${String(instant.getMonth() + 1).padStart(2, '0')}-${String(instant.getDate()).padStart(2, '0')}`
    schedule.scheduled_time = `${String(instant.getHours()).padStart(2, '0')}:${String(instant.getMinutes()).padStart(2, '0')}:${String(instant.getSeconds()).padStart(2, '0')}`
  }
  return schedule
}
export function dueConflicts(schedule, item = {}) {
  if (!schedule || !Object.entries(item).some(([key, value]) => key.startsWith('due_') && value)) return false
  if (item.due_window_start || item.due_window_end) return true
  let day = item.due_date
  if (item.due_at) {
    if (!schedule.scheduled_time) return true
    const instant = new Date(item.due_at)
    const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: schedule.timezone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }).formatToParts(instant).map((part) => [part.type, part.value]))
    day = `${parts.year}-${parts.month}-${parts.day}`
    if (`${parts.hour}:${parts.minute}:${parts.second}` !== schedule.scheduled_time.padEnd(8, ':00') || instant.getMilliseconds()) return true
  }
  if (!day || day < schedule.start_date) return true
  const value = new Date(`${day}T12:00:00Z`)
  if (schedule.frequency === 'daily') return false
  if (schedule.frequency === 'weekly') return value.getUTCDay() !== new Date(`${schedule.start_date}T12:00:00Z`).getUTCDay()
  if (schedule.frequency === 'weekdays') return !schedule.weekdays.includes((value.getUTCDay() + 6) % 7)
  return value.getUTCDate() !== Math.min(schedule.day_of_month, new Date(Date.UTC(value.getUTCFullYear(), value.getUTCMonth() + 1, 0)).getUTCDate())
}
export function markPayload(record, status = 'completed', requestId = crypto.randomUUID()) {
  const target = record.outstanding || (record.kind === 'task' && status === 'completed' ? record.completion_target : null)
  return { request_id: requestId, expected_revision: record.revision, status,
    ...(target ? { rule_id: target.rule_id, occurrence_date: target.occurrence_date } : {}) }
}

// Older/cached Cleared projections lack mark IDs or revisions. Resolve the
// completion the user actually saw, never a newer completion that arrived later.
export async function reopenCompletedOccurrence(client, row) {
  const id = row.parent_item_id
  let target = row
  if (!target.mark_id) {
    const page = await client.taskCompletions(id)
    const observed = Date.parse(row.completed_at)
    const matches = page.records.filter(record => Number.isFinite(observed) && Date.parse(record.completed_at) === observed
      && (!row.occurrence_date || record.occurrence_date === row.occurrence_date))
    if (matches.length !== 1) throw new Error('This completion changed or is ambiguous. Refresh Cleared or choose an exact occurrence in Completed history.')
    target = matches[0]
  }
  if (target.can_reopen === false && target.parent_revision) {
    throw new Error('This occurrence belongs to an inactive or replaced schedule and cannot be reopened.')
  }
  const revision = row.parent_revision || target.parent_revision || (await client.taskRecurrence(id)).revision
  try {
    await client.reopenTaskOccurrence(id, target.mark_id, { expected_revision: revision, expected_marked_at: target.completed_at })
  } catch (failure) {
    if (failure.status === 404 && failure.detail === 'Not Found') {
      throw new Error('The running backend does not support reopening occurrences yet. Restart or update the backend, then refresh this page.', { cause: failure })
    }
    throw failure
  }
  return target
}
export function recurrenceLabel(record) {
  if (record.paused) return 'Paused'
  if (record.outstanding) return `${record.outstanding.overdue ? 'Overdue · ' : 'Due · '}${record.outstanding.occurrence_date}`
  if (record.next_occurrence) return `Next · ${record.next_occurrence.occurrence_date}`
  if (record.schedule) return 'No occurrence due'
  return elapsedLabel(record.last_completed_at)
}
export function elapsedLabel(lastMarked, now = Date.now()) {
  if (!lastMarked) return 'Never marked'
  const seconds = Math.max(0, (now - Date.parse(lastMarked)) / 1000)
  const [amount, unit] = seconds >= 86400 ? [Math.floor(seconds / 86400), 'day'] : seconds >= 3600 ? [Math.floor(seconds / 3600), 'hour'] : [Math.floor(seconds / 60), 'minute']
  return amount === 0 ? 'Last marked just now' : `Last marked ${amount} ${unit}${amount === 1 ? '' : 's'} ago`
}
