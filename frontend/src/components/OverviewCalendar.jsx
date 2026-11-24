import { useEffect, useRef, useState } from 'react'
import { calendarApi } from '../api/client'
import { loadDayCalendar } from '../api/calendar'
import { agendaRange, calendarError } from '../utils/calendar'
import DayTimeline from './DayTimeline'

export default function OverviewCalendar(props) {
  const [refresh, setRefresh] = useState(0)
  const [snapshot, setSnapshot] = useState({ query: null, events: [], status: null })
  const [moreBusy, setMoreBusy] = useState(false)
  const version = useRef(0)
  const loadingMore = useRef(false)
  const query = `${props.day}:${refresh}`
  const current = snapshot.query === query

  useEffect(() => {
    const controller = new AbortController()
    version.current += 1
    loadDayCalendar(calendarApi, props.day, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setSnapshot({ ...result, query, error: '' }) })
      .catch((failure) => {
        if (!controller.signal.aborted) setSnapshot({ query, events: [], status: null, error: calendarError(failure) })
      })
    return () => controller.abort()
  }, [props.day, query])

  useEffect(() => {
    const update = () => { if (!document.hidden) setRefresh((value) => value + 1) }
    const interval = window.setInterval(update, 300000)
    window.addEventListener('focus', update)
    window.addEventListener('dehaze:calendar-changed', update)
    document.addEventListener('visibilitychange', update)
    return () => {
      window.clearInterval(interval)
      window.removeEventListener('focus', update)
      window.removeEventListener('dehaze:calendar-changed', update)
      document.removeEventListener('visibilitychange', update)
    }
  }, [])

  async function more() {
    if (loadingMore.current || !current || !snapshot.nextPage) return
    const requestVersion = version.current
    loadingMore.current = true; setMoreBusy(true)
    try {
      const page = await calendarApi.events(snapshot.config.account_id, {
        calendarId: snapshot.status.preferred_calendar_id, ...agendaRange(props.day, 1), pageToken: snapshot.nextPage,
      })
      if (requestVersion === version.current) setSnapshot((before) => ({ ...before,
        events: [...new Map([...before.events, ...page.events].map((event) => [event.id, event])).values()], nextPage: page.next_page_token, error: '',
      }))
    } catch (failure) {
      if (requestVersion === version.current) setSnapshot((before) => ({ ...before, error: calendarError(failure) }))
    } finally { loadingMore.current = false; setMoreBusy(false) }
  }

  return <DayTimeline {...props} calendar={{ ...snapshot, events: current ? snapshot.events : [], loading: !current, moreBusy }}
    onMoreEvents={more} onCalendarRefresh={() => setRefresh((value) => value + 1)} />
}
