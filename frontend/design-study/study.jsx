import { useEffect, useRef, useState } from 'react'
import Sidebar from '../src/components/Sidebar.jsx'
import { ItemRow } from '../src/components/ItemList.jsx'
import QuickCapture from '../src/components/QuickCapture.jsx'
import ResponseBlocks from '../src/components/ResponseBlocks.jsx'
import Icon from '../src/components/Icon.jsx'
import { directions, themeStyle } from './tokens.js'
import { approval, brief, conversation, stamp, tasks } from './sample.js'
import '../src/App.css'
import '../src/workspace.css'
import './study.css'

function SampleDetails({ record, close }) {
  const dialog = useRef(null)
  useEffect(() => { const trigger = document.activeElement; dialog.current.showModal(); return () => trigger?.isConnected && trigger.focus() }, [])
  return <dialog className="sample-detail" ref={dialog} onCancel={event => { event.preventDefault(); close() }} aria-labelledby="sample-title"><h2 id="sample-title">{record.title}</h2><p>{record.description || 'Representative sample record for visual comparison.'}</p><p className="study-muted">Visual sample only. The application’s full editor and authorization are unchanged.</p><button className="button primary" onClick={close}>Close details</button></dialog>
}

export default function Study() {
  const params = new URLSearchParams(location.search)
  const [direction, setDirection] = useState(directions[params.get('direction')] ? params.get('direction') : 'editorial')
  const [scene, setScene] = useState(params.get('scene') || 'overview')
  const [expanded, setExpanded] = useState(scene === 'capture')
  const [assistant, setAssistant] = useState(scene === 'assistant')
  const [narrow, setNarrow] = useState(() => matchMedia('(max-width: 1000px)').matches)
  const [menu, setMenu] = useState(false)
  const [manual, setManual] = useState(false)
  const [draft, setDraft] = useState('')
  const [messages, setMessages] = useState(conversation)
  const [rows, setRows] = useState(tasks)
  const [marked, setMarked] = useState(false)
  const [selected, setSelected] = useState(null)
  const [notice, setNotice] = useState('')
  const [outcomes, setOutcomes] = useState(null)
  const [context, setContext] = useState(true)
  const [panelDraft, setPanelDraft] = useState('')
  const panel = useRef(null)
  const theme = directions[direction]
  useEffect(() => { const query = matchMedia('(max-width: 1000px)'); const change = () => setNarrow(query.matches); query.addEventListener('change', change); return () => query.removeEventListener('change', change) }, [])
  useEffect(() => { history.replaceState(null, '', `?direction=${direction}&scene=${scene}`) }, [direction, scene])
  useEffect(() => {
    const node = panel.current
    if (node.open) node.close()
    if (assistant) { if (narrow) node.showModal(); else node.show() }
  }, [assistant, narrow])
  function chooseScene(value) { setScene(value); setExpanded(value === 'capture'); setAssistant(value === 'assistant'); setOutcomes(null); setContext(true); setNotice('') }
  function submit(event) {
    event.preventDefault()
    if (!draft.trim()) return
    setMessages(current => [...current, { role: 'user', text: draft }, { role: 'assistant', text: 'We can think this through here. This sample conversation has not saved or changed anything.' }])
    setDraft(''); setExpanded(true)
  }
  function resolve(block, control, reminders, choices = []) {
    if (control.kind === 'cancel') { setOutcomes([{ type: 'text', text: 'Sample review cancelled. No changes were made.' }]); return }
    setOutcomes(block.preview.map(action => {
      const choice = choices.find(entry => entry.action_id === action.action_id)
      const skipped = choice?.included === false
      const title = choice?.title || action.title
      return { type: 'action_result', operation: action.operation, action_id: action.action_id,
        status: skipped ? 'cancelled' : 'succeeded', outcome: skipped ? 'skipped' : null,
        summary: `${skipped ? 'Skipped' : 'Sample saved'}: ${title}`, resource_kind: action.operation === 'create_item' ? 'item' : 'calendar_event',
        after: action.arguments.item || action.arguments.event, assumptions: [], controls: skipped ? [] : [{ id: 'open', kind: 'edit', label: 'Open event' }, { id: 'undo', kind: 'undo', label: 'Undo' }] }
    }))
    setNotice('Illustrated receipts only — no API call or Calendar write occurred.')
  }
  const taskGroup = (section, title, subtitle) => <section className={`study-group group-${section}`}><header><div><h2>{title}</h2><p>{subtitle}</p></div><span className="study-count">{rows.filter(row => row.section === section).length}</span></header><div>{rows.filter(row => row.section === section).map(row => <ItemRow key={row.id} item={row} onSelect={setSelected} onToggle={item => setRows(current => current.map(entry => entry.id === item.id ? { ...entry, completed_at: entry.completed_at ? null : stamp } : entry))} />)}</div><button className="text-button group-link" onClick={() => setNotice(`Sample navigation: ${title}. Original application routes are unchanged.`)}>View all <Icon name="arrow" size={14} /></button></section>
  return <div className="design-study" data-direction={direction} style={themeStyle(direction)}>
    <div className="study-toolbar"><div><strong>Dehaze / Visual study</strong><span>Sample content · No live account or writes</span></div><nav aria-label="Visual direction">{Object.entries(directions).map(([key, value]) => <button key={key} aria-pressed={direction === key} aria-label={value.name} title={value.name} onClick={() => { setDirection(key); setOutcomes(null) }}>{value.letter}<span> {value.name}</span></button>)}</nav><label>Show<select aria-label="Preview scene" value={scene} onChange={event => chooseScene(event.target.value)}><option value="overview">Overview</option><option value="capture">Expanded capture</option><option value="assistant">Ask AI + approval</option></select></label></div>
    <div className={`study-shell ${assistant ? 'has-assistant' : ''} ${menu ? 'menu-open' : ''}`}>
      <Sidebar page="overview" items={rows} onNavigate={page => { setNotice(`Sample navigation: ${page}. This study does not replace the application.`); setMenu(false) }} />
      <div className="study-workspace"><header className="study-topbar"><button className="button secondary study-menu" onClick={() => setMenu(value => !value)} aria-expanded={menu}>Menu</button><span>Workspace <span className="study-separator">/</span> Overview</span><div><button className="button secondary" onClick={() => { setExpanded(true); document.getElementById(manual ? 'quick-capture' : 'study-capture')?.focus() }}>Quick Capture</button><button className="button primary" onClick={() => { setAssistant(true); setScene('assistant') }}><Icon name="chat" size={16} />Ask AI</button><button className="icon-button" aria-label="Sample notifications" onClick={() => setNotice('Sample inbox: no unread notifications.')}><Icon name="bell" size={18} /></button></div></header>
        <main className="study-main"><header className="study-page-heading"><div><p className="study-date">Friday, December 18</p><h1>Overview</h1><p>A little clarity for the day ahead.</p></div><span className="study-workload">4 tasks in view<br /><small>One thing at a time</small></span></header>
          <section className="study-capture"><header><div><Icon name="chat" size={17} /><h2>Quick Capture</h2><span className="capture-lifetime">Temporary</span></div><div><button className="text-button" onClick={() => setNotice('Screenshot import stays in Quick Capture. This visual study does not upload images.')}><Icon name="image" size={15} />Import screenshot</button><label className="study-manual"><input type="checkbox" checked={manual} onChange={event => setManual(event.target.checked)} />Manual</label><button className="icon-button" aria-label={expanded ? 'Collapse Quick Capture' : 'Expand Quick Capture'} aria-expanded={expanded} onClick={() => setExpanded(value => !value)}><Icon name={expanded ? 'close' : 'plus'} size={16} /></button></div></header>
            {expanded && !manual && <div className="study-capture-transcript"><div className="study-capture-actions"><span>Your temporary scratchpad</span><button className="text-button" onClick={() => { if (!draft && !messages.length || confirm('Clear this sample capture? Sample tasks will remain.')) { setMessages([]); setDraft('') } }}>New capture</button><button className="text-button" onClick={() => setNotice('Sample handoff: the application promotes this same conversation only when you choose Continue in AI Chat.')}>Continue in AI Chat</button></div>{messages.map((message, index) => <article className={`study-message ${message.role}`} key={index}><small>{message.role === 'user' ? 'You' : 'Dehaze'}</small><p>{message.text}</p></article>)}</div>}
            {manual ? <QuickCapture embedded onCreate={async (text, options) => { setNotice('Sample manual save only. No persistent record was created.'); return { id: 999, title: text, type: options ? 'task' : 'note' } }} onOpen={setSelected} /> : <form onSubmit={submit}><label className="sr-only" htmlFor="study-capture">Quick Capture message</label><textarea id="study-capture" rows={2} value={draft} onChange={event => setDraft(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.repeat && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form.requestSubmit() } }} placeholder="Capture a thought, question, or reminder…" /><div className="capture-foot"><span>Think out loud. Save when you choose.</span><button className="button primary" disabled={!draft.trim()}>Capture <Icon name="arrow" size={15} /></button></div></form>}
          </section>
          <section className="study-brief"><div className="brief-label"><Icon name="leaf" size={17} /><h2>Daily brief</h2><span>AI-assisted</span></div><p>{brief}</p><div className="brief-foot"><button className="text-button" onClick={() => setSelected(rows[0])}>Materials report <Icon name="arrow" size={13} /></button><small>Updated at 10:00 AM</small><button className="text-button" onClick={() => setNotice('Sample brief refreshed. All directions use the same observations.')}>Refresh</button></div></section>
          <div className="work-grid"><div className="task-area">{taskGroup('in_focus', 'In Focus', 'A little attention goes a long way.')}{taskGroup('on_horizon', 'On the Horizon', 'Keep your longer-term intentions in sight.')}</div><aside className="routine-area"><section className="study-group"><header><div><h2>Routines</h2><p>Small rhythms, in their own time.</p></div><Icon name="clock" size={18} /></header><article className="study-routine"><div><strong>Evening reading</strong><span>Daily · 7:00 PM</span><small>{marked ? 'Sample occurrence completed' : 'Today’s occurrence is waiting'}</small></div><button className={`button ${marked ? 'secondary' : 'primary'}`} onClick={() => setMarked(value => !value)}>{marked ? 'Reopen' : 'Complete'}</button></article><article className="study-routine"><div><strong>Reset the desk</strong><span>Whenever it helps</span><small>Last marked 2 days ago</small></div><button className="button secondary" onClick={() => setNotice('Sample passive routine marked. No persistent history was changed.')}>Mark done</button></article><div className="routine-footer"><button className="text-button" onClick={() => setSelected({ title: 'Evening reading history', description: 'December 17 · Completed at 7:32 PM. Representative sample occurrence history.' })}>History</button><button className="text-button" onClick={() => setNotice('Sample navigation: Routines. Series and occurrence controls are unchanged.')}>View routines</button></div></section><section className="study-agenda"><h2>Your day</h2><div><span className="agenda-time">2:00 PM</span><p>Design studio<small>University · 1 hour</small></p></div><div><span className="agenda-time">7:00 PM</span><p>Evening reading<small>Scheduled routine</small></p></div><button className="text-button" onClick={() => setNotice('Sample navigation: Calendar. No event operation was requested.')}>Open Calendar <Icon name="arrow" size={14} /></button></section></aside></div>
          {notice && <div className="study-notice" role="status"><p>{notice}</p><button className="icon-button" aria-label="Dismiss sample notice" onClick={() => setNotice('')}><Icon name="close" size={15} /></button></div>}
          <footer className="study-caption"><strong>{theme.letter} / {theme.name}</strong><p>{theme.description}</p><span>Visual comparison only. All content and outcomes are illustrative.</span></footer>
        </main>
      </div>
      <dialog ref={panel} role={narrow ? 'dialog' : 'complementary'} className="study-assistant" aria-labelledby="study-assistant-title" onCancel={event => { event.preventDefault(); setAssistant(false) }}><header><div><span className="assistant-identity"><Icon name="chat" size={16} />Persistent conversation</span><h2 id="study-assistant-title">Ask Dehaze</h2></div><div><button className="button secondary" onClick={() => setNotice('Sample expansion: full Chat keeps this persistent conversation ID and draft.')}>Expand</button><button className="icon-button" aria-label="Close Ask AI" onClick={() => setAssistant(false)}><Icon name="close" size={18} /></button></div></header><div className="study-assistant-body"><div className="assistant-conversation"><strong>Planning the prototype review</strong><button className="text-button" onClick={() => { setOutcomes(null); setPanelDraft(''); setNotice('A fresh sample persistent conversation is ready. Quick Capture is unchanged.') }}>New conversation</button></div><article className="study-message user"><small>You</small><p>Help me prepare for Monday’s prototype review. Show me the task and Calendar event before saving.</p></article><article className="study-message assistant"><small>Dehaze</small><p>Here are the proposed changes for your review. The event would go to your University calendar. Nothing has been saved.</p></article><div className="study-approval" key={direction}><span className="sample-label">Illustrative approval · no external writes</span><ResponseBlocks envelope={{ blocks: outcomes || [approval(direction)] }} onControl={resolve} onEdit={block => setSelected({ title: block.after?.title || 'Sample saved record' })} onUndo={({ actionId }) => setOutcomes(current => current.map(block => block.action_id === actionId ? { ...block, undone: true } : block))} /></div></div><footer><div className="context-chips">{context && <button className="context-chip" aria-label="Remove context: Materials report" onClick={() => setContext(false)}>Materials report <span>#901</span><Icon name="close" size={12} /></button>}</div><form onSubmit={event => { event.preventDefault(); if (panelDraft.trim()) { setNotice('Sample persistent message kept in this study. The temporary capture is unchanged.'); setPanelDraft('') } }}><label htmlFor="study-assistant-message" className="sr-only">Message Dehaze</label><textarea id="study-assistant-message" rows={2} value={panelDraft} onChange={event => setPanelDraft(event.target.value)} placeholder="Continue this conversation…" /><div><small>Persistent AI Chat</small><button className="button primary" disabled={!panelDraft.trim()}>Send message <Icon name="arrow" size={14} /></button></div></form></footer></dialog>
    </div>{selected && <SampleDetails record={selected} close={() => setSelected(null)} />}
  </div>
}
