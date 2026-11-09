import { useEffect, useRef } from 'react'
import { dayDeadlines, displayDate, displayTime, localDateKey, shiftDate } from '../utils/dates'
import Icon from './Icon'

export default function DayTimeline({ items, day, onDayChange, onSelect, full = false }) {
  const viewport = useRef(null)
  const { dateOnly, timed } = dayDeadlines(items, day)
  const today = localDateKey()
  const hours = Array.from({ length: 24 }, (_, index) => index)
  const firstHour = timed.length ? new Date(timed[0].due_at).getHours() : 8
  useEffect(() => {
    const row = viewport.current?.querySelector(`[data-hour="${Math.max(0, firstHour - 1)}"]`)
    if (row) viewport.current.scrollTop = row.offsetTop
  }, [day, firstHour])

  return <aside className={`agenda-box ${full ? 'agenda-full' : ''}`} aria-label="Day timeline">
    <header className="agenda-header"><div className="eyebrow">A LITTLE PERSPECTIVE</div><div className="agenda-title"><h2>Your day</h2><span className="badge">{day === today ? 'Today' : displayDate(day)}</span></div><p>Deadlines at a glance.</p></header>
    <div className="agenda-navigation"><button className="icon-button" aria-label="Previous day" onClick={() => onDayChange(shiftDate(day, -1))}>‹</button><label className="agenda-date"><span className="sr-only">Timeline date</span><input aria-label="Timeline date" type="date" value={day} onChange={(e) => { if (e.target.value) onDayChange(e.target.value) }} /></label><button className="icon-button" aria-label="Next day" onClick={() => onDayChange(shiftDate(day, 1))}>›</button><button className="text-button" onClick={() => onDayChange(today)}>Today</button></div>
    <div className="date-deadlines"><span className="eyebrow">DUE THIS DAY</span>{dateOnly.length ? dateOnly.map((item) => <button key={item.id} onClick={() => onSelect(item)}><span className="deadline-dot" />{item.title}</button>) : <p>No date-only deadlines.</p>}</div>
    <div className="timeline-legend"><span className="deadline-dot" />Deadline marker <span>· Not a time block</span></div>
    <div className="timeline-scroll" ref={viewport} tabIndex={0} aria-label="Hourly deadlines; scroll to view all 24 hours">
      <div className="timeline-hours">{hours.map((hour) => {
        const matching = timed.filter((item) => new Date(item.due_at).getHours() === hour)
        return <div key={hour} className={`timeline-hour ${day === today && hour === new Date().getHours() ? 'current-hour' : ''}`} data-hour={hour}>
          <span className="hour-label">{hour === 0 ? '12 AM' : hour < 12 ? `${hour} AM` : hour === 12 ? '12 PM' : `${hour - 12} PM`}</span>
          <div className="hour-track">{matching.map((item) => <button className="deadline-marker" key={item.id} onClick={() => onSelect(item)}><span className="deadline-dot" /><span><strong>{item.title}</strong><small>Due {displayTime(item.due_at)}</small></span></button>)}</div>
        </div>
      })}</div>
    </div>
    {!timed.length && <p className="agenda-empty">No timed deadlines. A little breathing room.</p>}
    <footer className="calendar-status"><Icon name="calendar" size={17} /><div>Google Calendar isn’t connected<small>Calendar events will appear here when integration is available.</small></div></footer>
  </aside>
}
