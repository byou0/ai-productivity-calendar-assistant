import { useEffect, useRef } from 'react'
import { dayDeadlines, displayDate, displayTime, localDateKey, shiftDate } from '../utils/dates'
import Icon from './Icon'
import { agendaDays, connectionLabel } from '../utils/calendar'

export default function DayTimeline({ items, day, onDayChange, onSelect, full = false, calendar,
  onCalendarOpen = () => {}, onMoreEvents, onCalendarRefresh }) {
  const viewport = useRef(null)
  const { dateOnly, timed } = dayDeadlines(items, day)
  const today = localDateKey()
  const hours = Array.from({ length: 24 }, (_, index) => index)
  const google = agendaDays(calendar?.events || [], day)[0].events
  const allDay = google.filter((event) => event.start.date)
  const timedEvents = google.filter((event) => event.start.dateTime)
  const eventHour = (event) => localDateKey(new Date(event.start.dateTime)) < day ? 0 : new Date(event.start.dateTime).getHours()
  const firstHour = Math.min(...timed.map((item) => new Date(item.due_at).getHours()), ...timedEvents.map(eventHour))
  const scrollHour = Number.isFinite(firstHour) ? firstHour : 8
  useEffect(() => {
    const row = viewport.current?.querySelector(`[data-hour="${Math.max(0, scrollHour - 1)}"]`)
    if (row) viewport.current.scrollTop = row.offsetTop
  }, [day, scrollHour])

  return <aside className={`agenda-box ${full ? 'agenda-full' : ''}`} aria-label="Day timeline">
    <header className="agenda-header"><div className="eyebrow">A LITTLE PERSPECTIVE</div><div className="agenda-title"><h2>Your day</h2><span className="badge">{day === today ? 'Today' : displayDate(day)}</span></div><p>Task deadlines and Google Calendar events.</p></header>
    <div className="agenda-navigation"><button className="icon-button" aria-label="Previous day" onClick={() => onDayChange(shiftDate(day, -1))}>‹</button><label className="agenda-date"><span className="sr-only">Timeline date</span><input aria-label="Timeline date" type="date" value={day} onChange={(e) => { if (e.target.value) onDayChange(e.target.value) }} /></label><button className="icon-button" aria-label="Next day" onClick={() => onDayChange(shiftDate(day, 1))}>›</button><button className="text-button" onClick={() => onDayChange(today)}>Today</button></div>
    <div className="date-deadlines"><span className="eyebrow">DUE THIS DAY</span>{dateOnly.length ? dateOnly.map((item) => <button key={item.id} onClick={() => onSelect(item)}><span className="deadline-dot" />{item.title}</button>) : <p>No date-only deadlines.</p>}</div>
    {allDay.length > 0 && <div className="date-deadlines google-all-day"><span className="eyebrow">GOOGLE · ALL DAY</span>{allDay.map((event) => <button key={event.id} onClick={() => onCalendarOpen(event)}><Icon name="calendar" size={12} />{event.title || '(Untitled event)'}</button>)}</div>}
    <div className="timeline-legend"><span className="deadline-dot" />Deadline marker <span>· Not a time block</span></div>
    <div className="timeline-scroll" ref={viewport} tabIndex={0} aria-label="Hourly task deadlines and Google events; scroll to view all 24 hours">
      <div className="timeline-hours">{hours.map((hour) => {
        const matching = timed.filter((item) => new Date(item.due_at).getHours() === hour)
        return <div key={hour} className={`timeline-hour ${day === today && hour === new Date().getHours() ? 'current-hour' : ''}`} data-hour={hour}>
          <span className="hour-label">{hour === 0 ? '12 AM' : hour < 12 ? `${hour} AM` : hour === 12 ? '12 PM' : `${hour - 12} PM`}</span>
          <div className="hour-track">{timedEvents.filter((event) => eventHour(event) === hour).map((event) => <button className="google-event-marker" key={`google-${event.id}`} onClick={() => onCalendarOpen(event)}><strong>{event.title || '(Untitled event)'}</strong><small>Event · {displayTime(event.start.dateTime)} – {displayTime(event.end.dateTime)}</small>{localDateKey(new Date(event.start.dateTime)) !== day && <small>From {displayDate(localDateKey(new Date(event.start.dateTime)))}</small>}{localDateKey(new Date(event.end.dateTime)) > day && <small>Ends {displayDate(localDateKey(new Date(event.end.dateTime)))}</small>}</button>)}{matching.map((item) => <button className="deadline-marker" key={item.id} onClick={() => onSelect(item)}><span className="deadline-dot" /><span><strong>{item.title}</strong><small>Due {displayTime(item.due_at)}</small></span></button>)}</div>
        </div>
      })}</div>
    </div>
    {!timed.length && !timedEvents.length && <p className="agenda-empty">No timed deadlines or loaded events.</p>}
    {calendar?.nextPage && <button className="text-button overview-more-events" disabled={calendar.loading || calendar.moreBusy} onClick={onMoreEvents}>{calendar.moreBusy ? 'Loading…' : 'Load more Google events'}</button>}
    <footer className="calendar-status"><Icon name="calendar" size={17} /><div>
      {calendar?.loading ? 'Loading Google Calendar…' : calendar?.error ? <span role="alert">{calendar.error}</span> : connectionLabel(calendar?.status)}
      {calendar?.status?.connected && <small>{calendar.status.preferred_calendar_id ? 'Showing your preferred Google calendar.' : 'Choose a preferred calendar to show events here.'}</small>}
      <button className="text-button" onClick={() => onCalendarOpen()}>Open Calendar</button>
      {calendar?.error && <button className="text-button" onClick={onCalendarRefresh}>Retry</button>}
    </div></footer>
  </aside>
}
