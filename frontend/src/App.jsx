import { useEffect, useRef, useState } from 'react'
import { api } from './api/client'
import Sidebar from './components/Sidebar'
import ChatPage from './components/ChatPage'
import CalendarPage from './components/CalendarPage'
import QuickCapture from './components/QuickCapture'
import ItemList from './components/ItemList'
import ItemEditor from './components/ItemEditor'
import OverviewCalendar from './components/OverviewCalendar'
import Icon from './components/Icon'
import { localDateKey, sections } from './utils/dates'
import { completionPatch, filterTasks, itemsInSection, sortItems } from './utils/items'
import './App.css'

const pages = {
  chat: { title: 'AI Chat', subtitle: 'Work through an idea. Pick up where you left off.' },
  overview: { title: 'Overview', subtitle: 'Your priorities, thoughts, and upcoming deadlines.' },
  inbox: { title: 'Thought Inbox', subtitle: 'Nothing needs to be perfectly formed. Start here, sort it out later.' },
  tasks: { title: 'Your tasks', subtitle: 'What matters now, what can wait, and what you’ve already cleared.' },
  archive: { title: 'Kept for later', subtitle: 'Filed away, not forgotten. Restore anything when you need it.' },
  calendar: { title: 'Calendar', subtitle: 'Your Google Calendar events, with room to plan.' },
}

function currentPage() {
  const hash = window.location.hash.slice(1).split('/')[0]
  return pages[hash] ? hash : 'overview'
}

export default function App() {
  const [page, setPage] = useState(currentPage)
  const [quickChatOpen, setQuickChatOpen] = useState(false)
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [taskFilter, setTaskFilter] = useState('all')
  const [query, setQuery] = useState('')
  const [selectedId, setSelectedId] = useState(null)
  const [calendarTarget, setCalendarTarget] = useState(null)
  const [busyIds, setBusyIds] = useState(new Set())
  const [day, setDay] = useState(localDateKey)
  const [notice, setNotice] = useState(null)
  // Temporary presentation only: completion is already persisted in the backend.
  const [retainedCompletions, setRetainedCompletions] = useState({})
  const viewVersion = useRef(0)
  const itemChanges = useRef(0)

  useEffect(() => {
    if (!notice) return
    const timeout = window.setTimeout(() => setNotice(null), 5000)
    return () => window.clearTimeout(timeout)
  }, [notice])

  useEffect(() => {
    const controller = new AbortController()
    const readVersion = itemChanges.current
    Promise.all([api.items(false, controller.signal), api.items(true, controller.signal)])
      .then(([active, archived]) => {
        if (readVersion !== itemChanges.current) return
        setItems(sortItems([...active, ...archived])); setReady(true); setError('')
      })
      .catch((error) => { if (error.name !== 'AbortError') setError(error.message) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [retry])

  useEffect(() => {
    const changePage = () => {
      viewVersion.current += 1
      setRetainedCompletions({})
      setPage(currentPage()); setNotice(null)
    }
    window.addEventListener('hashchange', changePage)
    return () => window.removeEventListener('hashchange', changePage)
  }, [])

  useEffect(() => {
    // Refresh derived categories without model calls, including tabs left open overnight.
    const refresh = () => { if (!document.hidden) setRetry((current) => current + 1) }
    const timer = window.setInterval(refresh, 60000)
    window.addEventListener('focus', refresh)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', refresh)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [])

  function navigate(next, filter = 'all') {
    viewVersion.current += 1
    setRetainedCompletions({})
    setPage(next); setQuery(''); setTaskFilter(filter); setNotice(null)
    window.location.hash = next
  }

  function upsert(saved) {
    itemChanges.current += 1
    setItems((current) => sortItems(current.some((item) => item.id === saved.id)
      ? current.map((item) => item.id === saved.id ? saved : item)
      : [saved, ...current]))
  }

  function openCalendar(event) {
    setCalendarTarget(event ? { id: event.id, calendarId: event.calendar_id } : null)
    navigate('calendar')
  }

  async function updateItem(id, body) {
    setNotice(null)
    const before = items.find((item) => item.id === id)
    const version = viewVersion.current
    const saved = await api.updateItem(id, { ...body, expected_revision: body.expected_revision ?? before?.revision })
    upsert(saved)
    // A slow response must not retain a row in a view the user already left.
    if (version === viewVersion.current) {
      setRetainedCompletions((current) => {
        const next = { ...current }
        if (saved.completed_at && before && !before.completed_at && !saved.archived_at) {
          next[id] = before.section
        } else if (!saved.completed_at || saved.archived_at) {
          delete next[id]
        }
        return next
      })
    }
    if (version === viewVersion.current) setNotice({ message: 'Changes saved.' })
    return saved
  }

  async function toggle(item) {
    setBusyIds((current) => new Set(current).add(item.id)); setError('')
    try { await updateItem(item.id, completionPatch(item, retainedCompletions)) }
    catch (error) { setError(error.message) }
    finally { setBusyIds((current) => { const next = new Set(current); next.delete(item.id); return next }) }
  }

  async function create(text, taskOptions) {
    setNotice(null)
    if (taskOptions) upsert(await api.createItem({ title: text.trim(), type: 'task', ...taskOptions, section_mode: 'automatic' }))
    else {
      const result = await api.capture(text)
      result.items.forEach(upsert)
    }
  }

  async function deleteItem(id) {
    setNotice(null)
    await api.deleteItem(id, items.find((item) => item.id === id)?.revision)
    itemChanges.current += 1
    setItems((current) => current.filter((item) => item.id !== id))
    setRetainedCompletions((current) => { const next = { ...current }; delete next[id]; return next })
    setNotice({ message: 'Item deleted. Any original capture has been kept.' })
  }

  const active = items.filter((item) => !item.archived_at)
  const matches = (item) => `${item.title} ${item.description || ''} ${item.due_text || ''}`.toLowerCase().includes(query.toLowerCase())
  const visible = active.filter(matches)
  const focused = itemsInSection(visible, 'in_focus', retainedCompletions)
  const horizon = itemsInSection(visible, 'on_horizon', retainedCompletions)
  const inbox = itemsInSection(visible, 'inbox', retainedCompletions)
  const selected = items.find((item) => item.id === selectedId)
  const listProps = { onSelect: (item) => setSelectedId(item.id), onToggle: toggle, busyIds }
  const taskItems = filterTasks(visible, taskFilter, retainedCompletions)
  const archive = items.filter((item) => item.archived_at && matches(item))
  const openTasks = active.filter((item) => item.type === 'task' && !item.completed_at).length

  return <div className="app-shell">
    <Sidebar page={page} onNavigate={navigate} items={items} />
    <div className="app-main">
      <header className="topbar"><div className="breadcrumb">Workspace<span>/</span><strong>{page === 'overview' ? 'Overview' : page === 'tasks' ? 'Tasks' : page === 'inbox' ? 'Thought Inbox' : page === 'archive' ? 'Archive' : page === 'chat' ? 'AI Chat' : 'Calendar'}</strong></div><div className="topbar-right"><label className="search-box"><span className="sr-only">Search this view</span><svg aria-hidden="true" viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor"><circle cx="8" cy="8" r="5" /><path d="m12 12 5 5" /></svg><input type="search" placeholder="Search this view…" value={query} disabled={page === 'calendar' || page === 'chat' || !ready} onChange={(e) => setQuery(e.target.value)} /></label></div></header>
      <main className="workspace-content">
        <div className="page-heading"><div><p className="eyebrow">{page === 'overview' ? new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' }) : 'YOUR WORKSPACE'}</p><h1>{pages[page].title}</h1><p className="page-subtitle">{pages[page].subtitle}</p></div>{page === 'overview' && ready && <div className="focus-summary"><span>{openTasks}</span><small>open {openTasks === 1 ? 'task' : 'tasks'}<br />one step at a time</small></div>}</div>
        <div hidden={page === 'chat' || page === 'calendar'}>
        {error && <div className="error-banner" role="alert"><div><strong>Couldn’t finish that request.</strong><p>{error}</p></div>{!ready && <button className="button secondary" disabled={loading} onClick={() => { setLoading(true); setRetry((value) => value + 1) }}>{loading ? 'Retrying…' : 'Try again'}</button>}</div>}
        <div hidden={page === 'calendar' || page === 'archive'}><QuickCapture onCreate={create} disabled={!ready || loading} /></div>
        {['overview', 'tasks', 'inbox'].includes(page) && <div className="quick-chat-toggle">
          <button type="button" className="button secondary" aria-expanded={quickChatOpen} aria-controls="quick-capture-chat" onClick={() => setQuickChatOpen((open) => !open)}>
            <Icon name="chat" size={16} />{quickChatOpen ? 'Hide Quick Capture chat' : 'Chat with AI'}
          </button>
        </div>}
        </div>
        <div id="quick-capture-chat" hidden={page !== 'chat' && (!quickChatOpen || !['overview', 'tasks', 'inbox'].includes(page))}>
          <ChatPage active={page === 'chat' || (quickChatOpen && ['overview', 'tasks', 'inbox'].includes(page))} compact={page !== 'chat'} onDataChanged={() => setRetry((value) => value + 1)} />
        </div>
        <div hidden={page === 'chat' || page === 'calendar'}>
        <div className="save-status" role="status">{notice && <><span>{notice.message}</span><button type="button" className="notice-dismiss" aria-label="Dismiss notification" onClick={() => setNotice(null)}><Icon name="close" size={12} /></button></>}</div>
        {loading ? <div className="loading-layout" role="status"><span className="sr-only">Loading your workspace</span><div /><div /><div /></div> : !ready ? <div className="connection-empty"><Icon name="leaf" size={32} /><h2>Your workspace is waiting.</h2><p>Reconnect to see your saved thoughts and tasks.</p></div> : <>
          {page === 'overview' && <div className="dashboard-grid"><div className="overview-sections"><ItemList {...listProps} title="In Focus" subtitle="A little attention goes a long way." icon="tasks" tone="green" items={focused} preview onViewAll={() => navigate('tasks', 'in_focus')} emptyText={query ? 'No matching items.' : 'Choose something you want to give attention to.'} /><ItemList {...listProps} title="On the Horizon" subtitle="Not now doesn’t mean never." icon="leaf" tone="sand" items={horizon} preview onViewAll={() => navigate('tasks', 'on_horizon')} emptyText={query ? 'No matching items.' : 'Keep your longer-term intentions in sight.'} /><div className="inbox-section"><ItemList {...listProps} title="Thought Inbox" subtitle="Loose ends, lightbulbs, and things to sort out." icon="inbox" tone="blue" items={inbox} preview onViewAll={() => navigate('inbox')} emptyText={query ? 'No matching thoughts.' : 'Nothing to untangle yet. Capture a thought above.'} /><p className="workspace-footnote"><Icon name="leaf" size={14} />You don’t have to organize everything today.</p></div></div><OverviewCalendar items={active} day={day} onDayChange={setDay} onSelect={listProps.onSelect} onCalendarOpen={openCalendar} /></div>}
          {page === 'inbox' && <div className="list-page"><div className="page-callout"><Icon name="inbox" /><p>Open a thought to clarify it, make it a task, or archive it as a useful note. Your original capture stays intact.</p></div><ItemList {...listProps} title="Waiting to be worked through" subtitle="No expiry date. No pressure." icon="inbox" tone="blue" items={inbox} emptyText={query ? 'No matching thoughts.' : 'A clear inbox. Capture your next thought above.'} /></div>}
          {page === 'tasks' && <div className="list-page"><div className="filter-tabs" aria-label="Task sections">{[['all', 'All active'], ['in_focus', 'In Focus'], ['on_horizon', 'On the Horizon'], ['cleared', 'Cleared']].map(([id, label]) => <button key={id} aria-pressed={taskFilter === id} className={taskFilter === id ? 'selected' : ''} onClick={() => {
                if (id !== taskFilter) {
                  viewVersion.current += 1
                  setRetainedCompletions({})
                  setTaskFilter(id)
                }
              }}>{label}</button>)}</div><ItemList {...listProps} title={taskFilter === 'all' ? 'Active tasks' : sections[taskFilter]} subtitle="Move things as your priorities change." items={taskItems} showSection emptyText={query ? 'No matching tasks.' : 'No tasks in this view yet.'} /></div>}
          {page === 'archive' && <div className="list-page"><ItemList {...listProps} title="Your archive" subtitle="Open an item and uncheck Keep in Archive to restore it." icon="archive" items={archive} showSection emptyText={query ? 'No matching archived items.' : 'Useful notes and past intentions can live here.'} /></div>}
        </>}
        </div>
        {page === 'calendar' && <CalendarPage initialDay={day} initialTarget={calendarTarget} onTargetHandled={setCalendarTarget} />}
      </main>
    </div>
    {selected && <ItemEditor key={selected.id} item={selected} onClose={() => setSelectedId(null)} onSave={updateItem} onDelete={deleteItem} />}
  </div>
}
