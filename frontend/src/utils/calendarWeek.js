import { displayTime, shiftDate } from './dates.js'

export const HOUR_HEIGHT = 64

export function currentTimePosition(day, instant = new Date()) {
  const clock = dayClock(day)
  const timestamp = instant.getTime()
  return timestamp >= clock.start && timestamp < clock.end
    ? (timestamp - clock.start) / 60000 / 60 * HOUR_HEIGHT : null
}

export function dayClock(day) {
  const start = new Date(`${day}T00:00:00`).getTime()
  const end = new Date(`${shiftDate(day, 1)}T00:00:00`).getTime()
  const minutes = (end - start) / 60000
  const ticks = []
  for (let minute = 0; minute < minutes; minute += 60) {
    const instant = new Date(start + minute * 60000)
    const label = displayTime(instant)
    ticks.push({ minute, label, instant })
  }
  const labels = new Map()
  for (const tick of ticks) labels.set(tick.label, (labels.get(tick.label) || 0) + 1)
  for (const tick of ticks) {
    if (labels.get(tick.label) > 1) tick.label = tick.instant.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit', timeZoneName: 'short' })
  }
  return { start, end, minutes, ticks }
}

export function layoutDayEvents(events, day) {
  const clock = dayClock(day)
  const segments = events.filter((event) => event.status !== 'cancelled' && event.start.dateTime)
    .map((event) => {
      const start = Math.max(Date.parse(event.start.dateTime), clock.start)
      const end = Math.min(Date.parse(event.end.dateTime), clock.end)
      return { event, start: (start - clock.start) / 60000, end: (end - clock.start) / 60000,
        continuesBefore: Date.parse(event.start.dateTime) < clock.start,
        continuesAfter: Date.parse(event.end.dateTime) > clock.end }
    }).filter((entry) => Number.isFinite(entry.start) && Number.isFinite(entry.end) && entry.end > entry.start)
    .sort((a, b) => a.start - b.start || b.end - a.end || a.event.id.localeCompare(b.event.id))

  // Group connected overlaps, then allocate the first available column in each group.
  const result = []
  let group = [], groupEnd = -1
  function finish() {
    const occupied = []
    for (const segment of group) {
      let column = occupied.findIndex((end) => end <= segment.start)
      if (column < 0) column = occupied.length
      occupied[column] = segment.collisionEnd
      segment.column = column
    }
    result.push(...group.map((segment) => ({ ...segment, columns: occupied.length })))
    group = []
  }
  for (const segment of segments) {
    // A minimum readable height also participates in collision layout.
    segment.collisionEnd = Math.max(segment.end, segment.start + 18 / HOUR_HEIGHT * 60)
    if (group.length && segment.start >= groupEnd) { finish(); groupEnd = -1 }
    group.push(segment); groupEnd = Math.max(groupEnd, segment.collisionEnd)
  }
  finish()
  return result
}

export function readCalendarView(storage) {
  try {
    const saved = (storage || window.localStorage).getItem('dehaze-calendar-view')
    return saved === 'week' ? 'week' : 'schedule'
  } catch { return 'schedule' }
}

export function saveCalendarView(view, storage) {
  if (!['week', 'schedule'].includes(view)) return
  try { (storage || window.localStorage).setItem('dehaze-calendar-view', view) } catch { /* View still changes in memory. */ }
}
