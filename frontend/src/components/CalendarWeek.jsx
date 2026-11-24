import { useEffect, useRef, useState } from 'react'
import { agendaDays, eventLabel } from '../utils/calendar'
import { displayDate, displayTime, localDateKey } from '../utils/dates'
import { currentTimePosition, dayClock, HOUR_HEIGHT, layoutDayEvents } from '../utils/calendarWeek'

export default function CalendarWeek({ events, day, busy, onSelect }) {
  const viewport = useRef(null)
  const [now, setNow] = useState(() => new Date())
  const days = agendaDays(events, day).map((group) => ({ ...group, clock: dayClock(group.date),
    segments: layoutDayEvents(group.events, group.date), allDay: group.events.filter((event) => event.start.date) }))
  const maxMinutes = Math.max(...days.map((group) => group.clock.minutes))
  const reference = days.find((group) => group.clock.minutes === 1440) || days[0]
  const ticks = Array.from({ length: Math.ceil(maxMinutes / 60) }, (_, index) => ({ minute: index * 60,
    label: reference.clock.ticks[index]?.label || 'DST' }))
  const today = localDateKey(now)
  const currentTop = days.some((group) => group.date === today) ? currentTimePosition(today, now) : null

  useEffect(() => {
    const update = () => { if (!document.hidden) setNow(new Date()) }
    const timer = window.setInterval(update, 60000)
    window.addEventListener('focus', update)
    document.addEventListener('visibilitychange', update)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', update)
      document.removeEventListener('visibilitychange', update)
    }
  }, [])

  useEffect(() => {
    // Start at working hours; all 24 (or DST-adjusted) hours remain scrollable.
    viewport.current.scrollTop = 7 * HOUR_HEIGHT
  }, [day])

  return <div className="calendar-week-scroll" ref={viewport} tabIndex={0} aria-label="Seven-day calendar; scroll to view all hours">
    <div className="calendar-week-grid">
      <div className="calendar-week-heading calendar-week-corner" aria-hidden="true">Time</div>
      {days.map((group) => <header className={`calendar-week-heading ${group.date === today ? 'is-today' : ''}`} key={`head-${group.date}`}>
        <strong>{displayDate(group.date, { weekday: 'short' })}</strong><span>{displayDate(group.date, { month: 'short', day: 'numeric' })}</span>
      </header>)}
      <div className="calendar-week-all-day calendar-week-corner" aria-hidden="true">All day</div>
      {days.map((group) => <section className="calendar-week-all-day" key={`all-${group.date}`} aria-label={`All-day events ${group.date}`}>
        {group.allDay.length ? group.allDay.map((event) => <button key={event.id} title={eventLabel(event)} disabled={busy} onClick={() => onSelect(event)}>{event.title || '(Untitled event)'}</button>) : <span className="muted">—</span>}
      </section>)}
      <div className="calendar-week-time-gutter" style={{ height: maxMinutes / 60 * HOUR_HEIGHT }} aria-label="Hours">
        {ticks.map((tick) => <span className="calendar-week-time-label" key={tick.minute} style={{ top: tick.minute / 60 * HOUR_HEIGHT }}>{tick.label}</span>)}
        {currentTop !== null && <time className="calendar-week-now-label" dateTime={now.toISOString()} aria-label={`Current time ${displayTime(now)}`} style={{ top: currentTop }}>{displayTime(now)}</time>}
      </div>
      {days.map((group) => <section className="calendar-week-day" key={group.date} style={{ height: maxMinutes / 60 * HOUR_HEIGHT }} aria-label={`Timed events ${group.date}`}>
        {group.clock.ticks.map((tick, index) => <div className="calendar-week-hour" key={tick.minute} style={{ top: tick.minute / 60 * HOUR_HEIGHT }}>
          {tick.label !== ticks[index]?.label && <span className="calendar-week-local-hour" title="Local time on this clock-change day">{tick.label}</span>}
        </div>)}
        {group.clock.minutes !== 1440 && <span className="calendar-week-dst">Clock change · {group.clock.minutes / 60} hours</span>}
        {group.clock.minutes < maxMinutes && <div className="calendar-week-day-end" style={{ top: group.clock.minutes / 60 * HOUR_HEIGHT }}>End of day</div>}
        {group.segments.map((segment) => <button key={segment.event.id} className={`calendar-week-event${segment.end - segment.start < 30 ? ' is-short' : ''}${segment.end - segment.start <= 45 ? ' is-compact' : ''}${segment.columns > 2 ? ' is-narrow' : ''}`} disabled={busy}
          title={`${segment.event.title || '(Untitled event)'} · ${eventLabel(segment.event)}`}
          aria-label={`${segment.event.title || 'Untitled event'}, ${eventLabel(segment.event)}`}
          style={{ top: segment.start / 60 * HOUR_HEIGHT,
            height: Math.min((group.clock.minutes - segment.start) / 60 * HOUR_HEIGHT, Math.max(18, (segment.end - segment.start) / 60 * HOUR_HEIGHT)),
            left: `calc(${group.clock.minutes !== 1440 ? 35 : 4}px + (100% - ${group.clock.minutes !== 1440 ? 39 : 8}px) * ${segment.column / segment.columns})`,
            width: `calc((100% - ${group.clock.minutes !== 1440 ? 39 : 8}px) / ${segment.columns} - 4px)` }} onClick={() => onSelect(segment.event)}>
          <strong>{segment.event.title || '(Untitled event)'}</strong>
          <span>{segment.continuesBefore ? '← ' : ''}{displayTime(segment.event.start.dateTime)} – {displayTime(segment.event.end.dateTime)}{segment.continuesAfter ? ' →' : ''}</span>
        </button>)}
        {group.date === today && currentTop !== null && <div className="calendar-week-now-line" style={{ top: currentTop }} aria-hidden="true" />}
      </section>)}
    </div>
  </div>
}
