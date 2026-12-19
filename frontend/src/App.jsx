import SettingsPage from './settings/SettingsPage'
import { usePreferences } from './settings/usePreferences'
import { useEffect, useRef, useState } from 'react'
import { features } from './auth/config.js'
import { api } from './api/client'
import Sidebar from './components/Sidebar'
import ChatPage from './components/ChatPage'
import AssistantSurface from './components/AssistantSurface'
import DailyBrief from './components/DailyBrief'
import CalendarPage from './components/CalendarPage'
import RoutinesPage from './components/RoutinesPage'
import RoutinesPreview from './components/RoutinesPreview'
import { markPayload, reopenCompletedOccurrence } from './utils/recurrence'
import QuickCapturePanel from './components/QuickCapturePanel'
import ItemList from './components/ItemList'
import ArchiveList from './components/ArchiveList'
import ClearedList from './components/ClearedList'
import ItemEditor from './components/ItemEditor'
import NotificationCenter from './components/NotificationCenter'
import OverviewCalendar from './components/OverviewCalendar'
import Icon from './components/Icon'
import { taskViewOptions, withTaskOptions, selectTaskPriorities } from './utils/priorities'
import { localDateKey, sections } from './utils/dates'
import { completionPatch, filterWorkspaceItems, itemsInSection, sortItems, sortFocus, mergeItemResults } from './utils/items'
import { calendarContext } from './utils/assistant'
import { bindChatState } from './utils/chat'
import './App.css'
import './workspace.css'

const pages = {
  settings: { title:'Settings',subtitle:'Personalize your workspace and manage connections.' },
  routines: { title: 'Routines', subtitle: 'Scheduled and as-needed activities.' },
  section: { title: 'Your workspace', subtitle: 'Tasks and notes, together in their saved section.' },
  chat: { title: 'AI Chat', subtitle: 'Work through an idea. Pick up where you left off.' },
  overview: { title: 'Overview', subtitle: 'Your priorities, thoughts, and upcoming deadlines.' },
  inbox: { title: 'Thought Inbox', subtitle: 'Nothing needs to be perfectly formed. Start here, sort it out later.' },
  tasks: { title: 'Tasks & notes', subtitle: 'What matters now, what can wait, and what you’ve already cleared.' },
  archive: { title: 'Archive', subtitle: 'Filed away, not forgotten. Restore anything when you need it.' },
  calendar: { title: 'Calendar', subtitle: 'Your Google Calendar events, with room to plan.' },
}

function currentPage() {
  const hash = window.location.hash.slice(1).split('?')[0].split('/')[0]
  return pages[hash] ? hash : 'overview'
}

function currentFilter() {
  const value = window.location.hash.slice(1).split('?')[0].split('/')[1]
  return ['in_focus', 'on_horizon', 'cleared'].includes(value) ? value : 'all'
}

function currentTypeFilter() {
  const value = window.location.hash.slice(1).split('?')[0].split('/')[2]
  return ['task', 'note'].includes(value) ? value : 'all'
}

function workspaceHash(page, section = 'all', type = 'all') {
  const hash = `${page}${section !== 'all' || type !== 'all' ? `/${section}` : ''}${type !== 'all' ? `/${type}` : ''}`
  return withTaskOptions(hash, taskViewOptions(window.location.hash), new URLSearchParams(window.location.hash.split('?')[1] || '').has('sort'))
}

export default function App({ account = null, onLogout } = {}) {
  const preferences = usePreferences()
  const [chatStorage] = useState(bindChatState)
  const [page, setPage] = useState(currentPage)
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [taskFilter, setTaskFilter] = useState(currentFilter)
  const [typeFilter, setTypeFilter] = useState(currentTypeFilter)
  const [taskOptions, setTaskOptions] = useState(() => taskViewOptions(window.location.hash))
  const [loadErrors, setLoadErrors] = useState({})
  const [navOpen, setNavOpen] = useState(false)
  const [assistantOpen, setAssistantOpen] = useState(false)
  const [captureOpen, setCaptureOpen] = useState(false)
  const [assistantOrigin, setAssistantOrigin] = useState(() => chatStorage.read('assistant.origin'))
  const [query, setQuery] = useState('')
  const [selectedId, setSelectedId] = useState(null)
  const [creatingTask, setCreatingTask] = useState(false)
  const [editorType, setEditorType] = useState(null)
  const [calendarTarget, setCalendarTarget] = useState(null)
  const [routineTarget, setRoutineTarget] = useState(null)
  const [busyIds, setBusyIds] = useState(new Set())
  const [day, setDay] = useState(localDateKey)
  const [notice, setNotice] = useState(null)
  // Temporary presentation only: completion is already persisted in the backend.
  const [retainedCompletions, setRetainedCompletions] = useState({})
  const viewVersion = useRef(0)
  const itemChanges = useRef(0)
  const processingItems = useRef(new Set())

  useEffect(() => {
    if (!notice || notice.itemId) return
    const timeout = window.setTimeout(() => setNotice(null), 5000)
    return () => window.clearTimeout(timeout)
  }, [notice])

  useEffect(() => {
    const controller = new AbortController()
    const readVersion = itemChanges.current
    Promise.allSettled([api.items(false, controller.signal), api.items(true, controller.signal)])
      .then((results) => {
        if (controller.signal.aborted || readVersion !== itemChanges.current) return
        const failures = {}
        results.forEach((result, index) => {
          if (result.status === 'rejected') failures[index ? 'archive' : 'active'] = result.reason.message
        })
        setLoadErrors(failures)
        if (results.some((result) => result.status === 'fulfilled')) {
          setItems((current) => mergeItemResults(current, results))
          setReady(true)
        }
        setLoading(false)
      })
    return () => controller.abort()
  }, [retry, preferences.saved.revision])

  useEffect(() => {
    const refresh=()=>{if(!document.hidden)setRetry(value=>value+1)}
    const timer=setInterval(refresh,60000)
    window.addEventListener('focus',refresh)
    document.addEventListener('visibilitychange',refresh)
    return()=>{clearInterval(timer);window.removeEventListener('focus',refresh);document.removeEventListener('visibilitychange',refresh)}
  }, [])
  useEffect(() => {
    const changePage = () => {
      viewVersion.current += 1
      setRetainedCompletions({})
      setPage(currentPage()); setTaskFilter(currentFilter()); setTypeFilter(currentTypeFilter()); setTaskOptions(taskViewOptions(window.location.hash)); setNavOpen(false); setNotice(null)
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
    if (!chatStorage.active()) return
    viewVersion.current += 1
    setRetainedCompletions({})
    if (navOpen) requestAnimationFrame(() => document.getElementById('workspace-title')?.focus())
    setNavOpen(false); setPage(next); setQuery(''); setTaskFilter(filter); setTypeFilter('all'); setNotice(null)
    window.location.hash = ['tasks', 'section'].includes(next) ? workspaceHash(next, filter) : next
  }

  function upsert(saved) {
    itemChanges.current += 1
    setItems((current) => sortItems(current.some((item) => item.id === saved.id)
      ? current.map((item) => item.id === saved.id ? saved : item)
      : [saved, ...current]))
  }

  async function createTask(body) {
    const saved = await api.createItem(body)
    upsert(saved)
    setNotice({ message: `Created ${saved.type}: ${saved.title} in ${sections[saved.section]}.`, itemId: saved.id, destination: saved.archived_at ? 'archive' : saved.section, itemType: saved.type })
    return saved
  }

  async function openNotification(target) {
    if (target.kind === 'routine') { setRoutineTarget(target.id); navigate('routines'); return }
    if (target.kind === 'calendar_event') { openCalendar({ id: target.id, calendar_id: target.calendar_id }); return }
    const item = await api.item(target.id)
    upsert(item); navigate('tasks', 'all'); openItem(item)
  }

  function openCalendar(event) {
    setCalendarTarget(event ? { id: event.id, calendarId: event.calendar_id } : null)
    navigate('calendar')
  }

  async function editActionResource(block) {
    if (block.resource_kind === 'routine') { setRoutineTarget(block.resource_id); navigate('routines'); return }
    if (block.resource_kind === 'calendar_event') { openCalendar(block.after); return }
    const id = block.resource_kind === 'reminder' ? block.after.item_id : block.resource_id
    const fresh = await api.item(id)
    upsert(fresh); openItem(fresh)
  }

  function agentDataChanged(change) {
    if (!chatStorage.active()) return
    window.dispatchEvent(new Event('dehaze:routines-changed'))
    setRetry((value) => value + 1)
    if (change?.calendarChanged) window.dispatchEvent(new Event('dehaze:calendar-changed'))
  }

  function openItem(item, type = null) {
    setEditorType(type)
    setSelectedId(item.id)
  }

  async function openClearedItem(item) {
    if (item.entry_kind !== 'recurring_task') { openItem(item); return }
    try {
      const parent = await api.item(item.parent_item_id)
      upsert(parent); openItem(parent)
    } catch (failure) { setError(failure.message) }
  }

  async function saveEditor(id, body) {
    const saved = await updateItem(id, body)
    setNotice({ message: `Saved ${saved.type}: ${saved.title} in ${saved.archived_at ? 'Archive' : sections[saved.section]}.`, itemId: saved.id, destination: saved.archived_at ? 'archive' : saved.section, itemType: saved.type })
    return saved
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
    if (processingItems.current.has(item.id)) return
    processingItems.current.add(item.id)
    setBusyIds((current) => new Set(current).add(item.id)); setError('')
    try {
      if (item.recurrence?.schedule && !item.completed_at) {
        const current = await api.taskRecurrence(item.id)
        // Keep the exact occurrence the user saw. A stale click must not silently
        // complete the following occurrence; the backend validates this target.
        const shown = item.recurrence.completion_target || item.recurrence.outstanding
        const target = shown || current.completion_target || current.outstanding
        if (!target) throw new Error('No occurrence is available. Open the task to check its schedule.')
        const record = shown ? item.recurrence : current
        const marked = await api.markTask(item.id, { ...markPayload({ ...record, completion_target: target }, 'completed', `complete:${record.revision}:${target.rule_id}:${target.occurrence_date}`), rule_id: target.rule_id, occurrence_date: target.occurrence_date })
        // Completion is already persisted. Invalidate history even if the detail
        // refresh below fails, so Cleared cannot stay stale after a successful POST.
        setRetry((value) => value + 1)
        setNotice({ message: 'Occurrence completed. This repeating task stays active.' })
        try {
          const fresh = await api.item(item.id)
          upsert(fresh)
          setNotice({ message: 'Occurrence completed. This repeating task stays active.', occurrence: {
            parent_item_id: item.id, parent_revision: fresh.revision, mark_id: marked.id,
            completed_at: marked.marked_at, occurrence_date: marked.occurrence_date } })
        }
        catch (failure) { throw new Error(`Occurrence completed, but its task could not be refreshed: ${failure.message}`, { cause: failure }) }
      } else await updateItem(item.id, completionPatch(item, retainedCompletions))
    }
    catch (error) { setError(error.message) }
    finally { processingItems.current.delete(item.id); setBusyIds((current) => { const next = new Set(current); next.delete(item.id); return next }) }
  }

  async function reopenOccurrence(row) {
    const id = row.parent_item_id
    if (processingItems.current.has(id)) return
    processingItems.current.add(id)
    setBusyIds(current => new Set(current).add(id)); setError('')
    try {
      const target = await reopenCompletedOccurrence(api, row)
      setRetry(value => value + 1)
      setNotice({ message: `Occurrence scheduled ${target.occurrence_date} reopened. Other completions were kept.` })
      try { upsert(await api.item(id)) }
      catch (failure) { setError(`Occurrence reopened, but the task could not be refreshed: ${failure.message}`) }
      return { ok: true, occurrence_date: target.occurrence_date }
    } catch (failure) { setError(failure.message); return { ok: false, message: failure.message } }
    finally {
      processingItems.current.delete(id)
      setBusyIds(current => { const next = new Set(current); next.delete(id); return next })
    }
  }

  async function create(text, taskOptions) {
    setNotice(null)
    if (taskOptions) {
      const saved = await api.createItem({ title: text.trim(), type: 'task', ...taskOptions, section_mode: taskOptions.section_mode || 'manual' })
      upsert(saved); return saved
    }
    else {
      const result = await api.capture(text)
      result.items.forEach(upsert)
      return result.items[0]
    }
  }

  async function deleteItem(id, revision = items.find((item) => item.id === id)?.revision, quiet = false) {
    if (processingItems.current.has(id)) throw new Error('This item is already being updated. Wait before trying again.')
    processingItems.current.add(id)
    setBusyIds((current) => new Set(current).add(id))
    try {
      setNotice(null)
      await api.deleteItem(id, revision)
      itemChanges.current += 1
      setItems((current) => current.filter((item) => item.id !== id))
      setRetainedCompletions((current) => { const next = { ...current }; delete next[id]; return next })
      if (!quiet) setNotice({ message: 'Item deleted. Any original capture has been kept.' })
    } finally {
      processingItems.current.delete(id)
      setBusyIds((current) => { const next = new Set(current); next.delete(id); return next })
    }
  }

  const active = items.filter((item) => !item.archived_at)
  const matches = (item) => `${item.title} ${item.description || ''} ${item.due_text || ''}`.toLowerCase().includes(query.toLowerCase())
  const visible = active.filter(matches)
  const focused = selectTaskPriorities(sortFocus(itemsInSection(visible, 'in_focus', retainedCompletions), new Date(), retainedCompletions), {sort:preferences.saved.values.task_sort})
  const horizon = selectTaskPriorities(itemsInSection(visible, 'on_horizon', retainedCompletions), {sort:preferences.saved.values.task_sort})
  const inbox = itemsInSection(visible, 'inbox', retainedCompletions)
  const selected = items.find((item) => item.id === selectedId)
  const returnToOverview = ['archive', 'section'].includes(page) || page === 'tasks' && taskFilter === 'cleared'
  const listProps = {
    onSelect: (item) => openItem(item), onToggle: toggle, onReopenOccurrence: reopenOccurrence, busyIds,
    onEmptyAction: query ? clearSearch : returnToOverview ? () => navigate('overview') : focusCapture,
    emptyActionLabel: query ? 'Clear search' : returnToOverview ? 'Go to Overview' : 'Capture a thought',
    onProcess: processThought, onDiscuss: discuss,
  }
  const filteredTasks = filterWorkspaceItems(visible, taskFilter, retainedCompletions, typeFilter)
  const effectiveTaskOptions = { ...taskOptions, sort: new URLSearchParams(window.location.hash.split('?')[1] || '').has('sort') ? taskOptions.sort : preferences.saved.values.task_sort }
  const taskItems = selectTaskPriorities(taskFilter === 'in_focus' ? sortFocus(filteredTasks, new Date(), retainedCompletions) : filteredTasks, effectiveTaskOptions)
  const sectionItems = taskItems
  const clearedView = <ClearedList key={`cleared:${query}:${typeFilter}`} query={query} type={typeFilter}
    refreshKey={`${retry}:${itemChanges.current}`} listProps={{ ...listProps, onSelect: openClearedItem }} />
  function renderTypeFilter() {
    const changeOptions = (next) => {
      setTaskOptions(next)
      const [path,query] = withTaskOptions(workspaceHash(page, taskFilter, typeFilter), next).split('?')
      const params = new URLSearchParams(query || '')
      params.set('sort', next.sort)
      window.location.hash = `${path}?${params}`
    }
    return <div className="task-view-controls"><label className="item-type-filter">Show<select value={typeFilter} onChange={(event) => {
      const type = event.target.value
      setTypeFilter(type)
      window.location.hash = workspaceHash(page, taskFilter, type)
    }}><option value="all">Tasks &amp; notes</option><option value="task">Tasks only</option><option value="note">Notes only</option></select></label>
      {taskFilter !== 'cleared' && <><label className="item-type-filter">Priority<select value={taskOptions.priority} onChange={(event) => changeOptions({ ...effectiveTaskOptions, priority: event.target.value })}><option value="all">All priorities</option><option value="important">High &amp; Urgent tasks</option>{['urgent', 'high', 'normal', 'low'].map((priority) => <option key={priority} value={priority}>{priority[0].toUpperCase() + priority.slice(1)} tasks</option>)}</select></label><label className="item-type-filter">Sort by<select value={effectiveTaskOptions.sort} onChange={(event) => changeOptions({ ...effectiveTaskOptions, sort: event.target.value })}><option value="default">Default order</option><option value="deadline">Deadline</option><option value="priority">Priority, then deadline</option></select></label>{taskOptions.priority !== 'all' && <button className="button secondary" onClick={() => changeOptions({ ...effectiveTaskOptions, priority: 'all' })}>Clear priority filter</button>}</>}
    </div>
  }
  function clearSearch() {
    setQuery('')
    document.querySelector('.search-box input')?.focus()
  }
  function focusCapture() {
    setAssistantOpen(false); setCaptureOpen(true)
    requestAnimationFrame(() => window.dispatchEvent(new Event('dehaze:focus-capture')))
  }
  function processThought(item, type) {
    openItem(item, type)
  }
  function askAI(detail = {}) {
    if (!chatStorage.active()) return
    setCaptureOpen(false); setAssistantOpen(true)
    if (page !== 'chat') {
      const origin = { hash: window.location.hash || '#overview', query }
      setAssistantOrigin(origin); chatStorage.write('assistant.origin', origin)
    }
    window.dispatchEvent(new CustomEvent('dehaze:ask', { detail: {
      context: [{ kind: 'view', label: `View: ${pages[page].title}${['tasks','section'].includes(page) ? ` / ${sections[taskFilter] || 'All active'}` : ''}` }], ...detail,
    } }))
  }
  function discuss(item) {
    askAI({ context: [{ kind: 'item', id: item.id, label: `${item.title} (${item.type} #${item.id})` }] })
  }
  const returnToSource = assistantOrigin?.hash && pages[assistantOrigin.hash.slice(1).split('/')[0]] && !assistantOrigin.hash.startsWith('#chat')
    ? () => { setQuery(assistantOrigin.query || ''); window.location.hash = assistantOrigin.hash; setAssistantOpen(true) } : undefined
  const archive = items.filter((item) => item.archived_at && matches(item))
  const openTasks = active.filter((item) => item.type === 'task' && !item.completed_at).length

  return <div className={`app-shell ${navOpen ? 'nav-open' : ''} ${account ? 'has-account' : ''} workspace-ui ${assistantOpen && page !== 'chat' ? 'contextual-open' : ''}`}>
    <Sidebar page={page === 'section' ? 'tasks' : page} onNavigate={navigate} items={items} account={account} />
    <div className="app-main">
      <header className="topbar"><button className="button secondary nav-toggle" aria-label="Toggle navigation" aria-controls="workspace-navigation" aria-expanded={navOpen} onClick={() => setNavOpen(!navOpen)}>Menu</button><div className="breadcrumb">Workspace<span>/</span><strong>{page === 'overview' ? 'Overview' : page === 'section' ? sections[taskFilter] || 'Items' : page === 'tasks' ? 'Tasks & notes' : page === 'inbox' ? 'Thought Inbox' : page === 'archive' ? 'Archive' : page === 'chat' ? 'AI Chat' : pages[page].title}</strong></div><div className="topbar-right"><button className="button secondary" onClick={focusCapture} aria-controls="quick-capture-panel">Quick Capture</button><button className="button secondary" onClick={() => askAI()} aria-expanded={assistantOpen}>Ask AI</button>{features.notifications ? (page === 'settings' ? null : <NotificationCenter onOpen={openNotification} />) : <span className="feature-unavailable" title="Notifications are disabled in this interface. Saved reminder settings remain available.">Notifications unavailable</span>}{account && <button className="button secondary" onClick={onLogout}>Sign out</button>}{!['calendar', 'chat', 'routines'].includes(page) && <label className="search-box"><span className="sr-only">Search this view</span><svg aria-hidden="true" viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor"><circle cx="8" cy="8" r="5" /><path d="m12 12 5 5" /></svg><input type="search" placeholder={page === 'archive' ? 'Search archived items…' : 'Search this view…'} value={query} disabled={page === 'calendar' || page === 'chat' || !ready} onChange={(e) => setQuery(e.target.value)} /></label>}</div></header>
      <main className={`workspace-content ${page === 'chat' ? 'workspace-chat' : ''}`}>
        <div className={`page-heading ${page === 'tasks' || page === 'section' ? 'task-page-heading' : ''}`}><div><p className="eyebrow">{page === 'overview' ? new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' }) : 'YOUR WORKSPACE'}</p><h1 id="workspace-title" tabIndex={-1}>{page === 'section' ? sections[taskFilter] || 'Your workspace' : pages[page].title}</h1><p className="page-subtitle">{pages[page].subtitle}</p></div>{page === 'overview' && ready && <div className="focus-summary"><span>{openTasks}</span><small>open {openTasks === 1 ? 'task' : 'tasks'}<br />one step at a time</small></div>}{(page === 'tasks' || page === 'section') && <button className="button primary" disabled={preferences.loading} onClick={() => setCreatingTask(true)}>Create Task</button>}{page === 'routines' && <button className="button primary routine-create" onClick={() => window.dispatchEvent(new Event('dehaze:new-routine'))}>New routine</button>}</div>
        <div hidden={page === 'chat' || page === 'calendar' || page === 'routines'}>
        {error && <div className="error-banner" role="alert"><div><strong>Couldn’t finish that request.</strong><p>{error}</p></div>{!ready && <button className="button secondary" disabled={loading} onClick={() => { setLoading(true); setRetry((value) => value + 1) }}>{loading ? 'Retrying…' : 'Try again'}</button>}</div>}
        </div>
        <QuickCapturePanel defaultPlacement={preferences.saved.values.default_placement} active={['overview', 'tasks', 'inbox'].includes(page) || captureOpen} onAsk={askAI} onOpenItem={openItem} onCreate={create} disabled={!ready || loading || preferences.loading} onDataChanged={agentDataChanged} onEditResource={editActionResource} />
        <AssistantSurface active={page === 'chat' || assistantOpen} full={page === 'chat'} onReturn={returnToSource} onClose={() => setAssistantOpen(false)} onExpand={() => { setAssistantOpen(false); const id = chatStorage.read('selected'); window.location.hash = id ? `#chat/${id}` : 'chat' }}>
          <ChatPage retainWhenInactive active={page === 'chat' || assistantOpen} assistant={page !== 'chat'} onDataChanged={agentDataChanged} onEditResource={editActionResource} />
        </AssistantSurface>
        <div hidden={page === 'chat' || page === 'calendar' || page === 'routines'}>
        <div className="save-status" role="status">{notice && <><span>{notice.message}</span>{notice.occurrence && <button type="button" className="text-button" disabled={busyIds.has(notice.occurrence.parent_item_id)} onClick={() => reopenOccurrence(notice.occurrence)}>Undo completion</button>}{notice.itemId && <button type="button" className="button secondary receipt-open" data-open-saved-item onClick={() => { const item = items.find((entry) => entry.id === notice.itemId); if (item) openItem(item) }}>{notice.itemType === 'task' ? 'Open task' : 'Open item'}</button>}{notice.destination && <button type="button" className="text-button" onClick={() => navigate(notice.destination === 'archive' ? 'archive' : notice.destination === 'inbox' ? 'inbox' : 'tasks', notice.destination === 'archive' || notice.destination === 'inbox' ? 'all' : notice.destination)}>Go to {notice.destination === 'archive' ? 'Archive' : sections[notice.destination]}</button>}<button type="button" className="notice-dismiss" aria-label="Dismiss notification" onClick={() => setNotice(null)}><Icon name="close" size={12} /></button></>}</div>
        {Object.entries(loadErrors).map(([area, message]) => <div key={area} className="error-banner" role="alert"><div><strong>{area === 'archive' ? 'Archive could not be refreshed.' : 'Active items could not be refreshed.'}</strong><p>{message} {ready ? 'Available items are still shown.' : 'Try again to load this part of your workspace.'}</p></div><button className="button secondary" onClick={() => setRetry((value) => value + 1)}>Try again</button></div>)}
        {loading && !ready ? <div className="loading-layout" role="status"><span className="sr-only">Loading your workspace</span><div /><div /><div /></div> : !ready ? <div className="connection-empty"><Icon name="leaf" size={32} /><h2>Your workspace is waiting.</h2><p>Reconnect to see your saved thoughts and tasks.</p></div> : <>
          {page === 'overview' && <><DailyBrief aiEnabled={preferences.saved.values.daily_brief_ai_enabled} revision={retry} onReference={async reference => { if (reference.kind === 'task') { try { openItem(await api.item(reference.id)) } catch (failure) { setError(failure.message) } } else if (reference.kind === 'routine') { setRoutineTarget(reference.id); navigate('routines') } else openCalendar({ id: reference.id, calendar_id: reference.calendar_id }) }} items={active} loading={loading && !ready} incomplete={Boolean(loadErrors.active)} onOpen={() => navigate('tasks')} /><div className="dashboard-grid"><div className="overview-sections"><ItemList {...listProps} title="In Focus" subtitle="A little attention goes a long way." icon="tasks" tone="green" items={focused} preview onViewAll={() => navigate('section', 'in_focus')} emptyText={query ? 'No matching items.' : 'Choose something you want to give attention to.'} /><ItemList {...listProps} title="On the Horizon" subtitle="Not now doesn’t mean never." icon="leaf" tone="sand" items={horizon} preview onViewAll={() => navigate('section', 'on_horizon')} emptyText={query ? 'No matching items.' : 'Keep your longer-term intentions in sight.'} /><div className="inbox-section"><ItemList {...listProps} title="Thought Inbox" subtitle="Loose ends, lightbulbs, and things to sort out." icon="inbox" tone="blue" items={inbox} preview onViewAll={() => navigate('inbox')} emptyText={query ? 'No matching thoughts.' : 'Nothing to untangle yet. Use Quick Capture when something comes to mind.'} /><p className="workspace-footnote"><Icon name="leaf" size={14} />You don’t have to organize everything today.</p></div></div><div className="overview-side-stack"><RoutinesPreview onOpen={() => navigate('routines')} /><OverviewCalendar items={active} day={day} onDayChange={setDay} onSelect={listProps.onSelect} onCalendarOpen={openCalendar} /></div></div></>}
          {page === 'inbox' && <div className="list-page"><div className="page-callout"><Icon name="inbox" /><p>Choose a type and destination for your thought, or discuss it with AI. Your original capture stays intact.</p></div><ItemList {...listProps} title="Waiting to be worked through" subtitle="No expiry date. No pressure." icon="inbox" tone="blue" items={inbox} emptyText={query ? 'No matching thoughts.' : 'A clear inbox. Capture your next thought above.'} /></div>}
          {page === 'tasks' && <div className="list-page"><div className="filter-tabs" aria-label="Task sections">{[['all', 'All active'], ['in_focus', 'In Focus'], ['on_horizon', 'On the Horizon'], ['cleared', 'Cleared']].map(([id, label]) => <button key={id} aria-pressed={taskFilter === id} className={taskFilter === id ? 'selected' : ''} onClick={() => {
                if (id !== taskFilter) {
                  viewVersion.current += 1
                  setRetainedCompletions({})
                  setTaskFilter(id)
                  window.location.hash = workspaceHash('tasks', id, typeFilter)
                }
              }}>{label}</button>)}</div>{renderTypeFilter()}{taskFilter === 'cleared' ? clearedView : <ItemList {...listProps} title={taskFilter === 'all' ? 'Active items' : sections[taskFilter]} subtitle="Move things as your priorities change." items={taskItems} showSection emptyText={query ? 'No matching items.' : 'No items in this view yet.'} />}</div>}
          {page === 'section' && <div className="list-page">{renderTypeFilter()}{taskFilter === 'cleared' ? clearedView : <ItemList {...listProps} title={sections[taskFilter] || 'Items'} subtitle="Tasks and notes in this section." items={sectionItems} showSection emptyText={query ? 'No matching items.' : 'No items in this section yet.'} />}</div>}
          {page === 'archive' && <div className="list-page"><ArchiveList items={archive} query={query} hasArchivedItems={items.some((item) => item.archived_at)} onNavigate={() => navigate('tasks')} onClearSearch={() => setQuery('')} onSelect={openItem} busyIds={busyIds} onRestore={(item) => saveEditor(item.id, { archived: false, expected_revision: item.revision })} onDelete={(item) => deleteItem(item.id, item.revision, true)} /></div>}
        </>}
        </div>
        {page === 'calendar' && <CalendarPage onAsk={(event) => askAI({ context: [event.kind === 'date' ? event : calendarContext(event)] })} initialDay={day} initialTarget={calendarTarget} onTargetHandled={setCalendarTarget} />}
        {page === 'settings' && <SettingsPage preferences={preferences} account={account} onLogout={onLogout} onOpenNotification={openNotification} />}
        {page === 'routines' && <RoutinesPage onAsk={(routine, occurrence) => askAI({ context: [{ kind: 'routine', id: routine.id, ...(occurrence ? { occurrenceDate: occurrence.occurrence_date, ruleId: occurrence.rule_id } : {}), label: `${routine.title} (${occurrence ? occurrence.occurrence_date : `series #${routine.id}`})` }] })} initialTarget={routineTarget} onTargetHandled={setRoutineTarget} showCreateButton={false} />}
      </main>
    </div>
    {creatingTask && <ItemEditor onCapture={focusCapture} item={{ title: '', description: null, type: 'task', section: preferences.saved.values.default_placement === 'automatic' ? 'in_focus' : preferences.saved.values.default_placement, section_mode: preferences.saved.values.default_placement === 'automatic' ? 'automatic' : 'manual', priority: 'normal' }} onClose={() => setCreatingTask(false)} onCreate={createTask} />}
    {selected && <ItemEditor onAsk={discuss} onCapture={focusCapture} key={`${selected.id}:${editorType || 'details'}`} item={selected} initialType={editorType} onClose={() => { setSelectedId(null); setEditorType(null) }} onSave={saveEditor} onRecurrenceSaved={upsert} onDelete={deleteItem} />}
  </div>
}
