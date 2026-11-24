import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { chatIdFromHash, readChatState, submissionWasAccepted, writeChatState } from '../utils/chat'
import Icon from './Icon'
import ResponseBlocks from './ResponseBlocks'
import './ChatPage.css'

export default function ChatPage({ active, compact = false, onDataChanged }) {
  const [selected, setSelected] = useState(() => chatIdFromHash() || readChatState('selected'))
  const selectedRef = useRef(selected)
  const [conversations, setConversations] = useState([])
  const [detail, setDetail] = useState(null)
  const [loading, setLoading] = useState(true)
  const [historyError, setHistoryError] = useState('')
  const [error, setError] = useState('')
  const [draft, setDraft] = useState(() => readChatState(`draft.${selected}`, ''))
  const [outbox, setOutbox] = useState(() => readChatState(`outbox.${selected}`))
  const [workingId, setWorkingId] = useState(null)
  const [creating, setCreating] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const inFlight = useRef(false)
  const creatingRef = useRef(false)
  const deletingRef = useRef(false)
  const messageEnd = useRef(null)

  function selectConversation(id, navigate = true) {
    selectedRef.current = id
    setSelected(id); setDetail(null); setLoading(Boolean(id)); setError('')
    setDraft(readChatState(`draft.${id}`, ''))
    setOutbox(readChatState(`outbox.${id}`))
    writeChatState('selected', id)
    if (navigate) window.location.hash = id ? `chat/${id}` : 'chat'
  }

  useEffect(() => {
    function routeChanged() {
      if (window.location.hash.split('/')[0] !== '#chat') return
      const id = chatIdFromHash() || readChatState('selected')
      if (id !== selectedRef.current) selectConversation(id, false)
    }
    window.addEventListener('hashchange', routeChanged)
    return () => window.removeEventListener('hashchange', routeChanged)
  }, [])

  useEffect(() => {
    if (!active || !selected) return
    writeChatState('selected', selected)
    if (window.location.hash === '#chat') window.history.replaceState(null, '', `#chat/${selected}`)
  }, [active, selected])

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    api.conversations(controller.signal).then((rows) => { setConversations(rows); setHistoryError('') }).catch((error) => {
      if (error.name !== 'AbortError') setHistoryError(error.message)
    })
    return () => controller.abort()
  }, [active, refresh, workingId])

  useEffect(() => {
    if (!active || !selected) return
    const controller = new AbortController()
    let timer
    async function restore() {
      try {
        const current = await api.conversation(selected, controller.signal)
        if (controller.signal.aborted || selectedRef.current !== selected) return
        setDetail(current); setError(''); setLoading(false)
        const pending = readChatState(`outbox.${selected}`)
        if (submissionWasAccepted(pending, current.messages)) {
          writeChatState(`outbox.${selected}`, null); setOutbox(null)
          if (pending.kind === 'message' && readChatState(`draft.${selected}`, '') === pending.body.text) {
            writeChatState(`draft.${selected}`, ''); setDraft('')
          }
        }
        if (current.messages.at(-1)?.status === 'processing' || workingId === selected) timer = window.setTimeout(restore, 2500)
      } catch (error) {
        if (error.name !== 'AbortError') {
          setError(error.message); setLoading(false)
          if (workingId === selected) timer = window.setTimeout(restore, 4000)
        }
      }
    }
    restore()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, selected, refresh, workingId])

  useEffect(() => {
    if (active) messageEnd.current?.scrollIntoView({ block: 'nearest' })
  }, [active, detail?.messages.length, detail?.messages.at(-1)?.status, outbox])

  async function newConversation() {
    if (creatingRef.current || deletingRef.current) return
    creatingRef.current = true; setCreating(true); setError('')
    const id = readChatState('creating') || crypto.randomUUID()
    writeChatState('creating', id)
    try {
      const saved = await api.createConversation(id)
      writeChatState('creating', null)
      selectConversation(saved.id, !compact)
      setRefresh((value) => value + 1)
    } catch (error) { setError(error.message) }
    finally { creatingRef.current = false; setCreating(false) }
  }

  async function deleteConversation() {
    if (!selected || deletingRef.current || inFlight.current || creatingRef.current) return
    if (!window.confirm('Delete this chat, its message history, and its draft? Saved task and reminder changes will be kept. This cannot be undone.')) return
    const id = selected
    deletingRef.current = true; setDeleting(true); setError('')
    try {
      await api.deleteConversation(id)
      writeChatState(`draft.${id}`, null)
      writeChatState(`outbox.${id}`, null)
      if (readChatState('selected') === id) writeChatState('selected', null)
      setConversations((rows) => rows.filter((row) => row.id !== id))
      if (selectedRef.current === id) selectConversation(null, !compact)
      setRefresh((value) => value + 1)
    } catch (error) {
      if (selectedRef.current === id) setError(error.message)
      else setHistoryError(error.message)
    } finally { deletingRef.current = false; setDeleting(false) }
  }

  async function transmit(pending) {
    if (inFlight.current || deletingRef.current || !selected) return
    inFlight.current = true
    const id = selected
    setWorkingId(id); setError(''); setOutbox(pending)
    writeChatState(`outbox.${id}`, pending)
    try {
      if (pending.kind === 'message') await api.sendMessage(id, pending.body)
      else await api.retryTurn(id, pending.turnId, pending.retryId)
      writeChatState(`outbox.${id}`, null)
      if (pending.kind === 'message' && readChatState(`draft.${id}`, '') === pending.body.text) writeChatState(`draft.${id}`, '')
      if (selectedRef.current === id) {
        setOutbox(null)
        if (pending.kind === 'message' && !readChatState(`draft.${id}`, '')) setDraft('')
      }
    } catch (error) {
      if (selectedRef.current === id) setError(`${error.message} Your message remains available; check the conversation before resubmitting.`)
    } finally {
      inFlight.current = false; setWorkingId(null); setRefresh((value) => value + 1)
      onDataChanged?.()
    }
  }

  function submit(event) {
    event.preventDefault()
    if (!draft.trim() || !selected || detail?.id !== selected || loading || inFlight.current || outbox || detail.messages.at(-1)?.status === 'processing' || detail.messages.at(-1)?.status === 'failed') return
    transmit({ kind: 'message', body: { client_message_id: crypto.randomUUID(), text: draft, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', source: 'chat' } })
  }

  function respondToControl(interaction, control) {
    if (loading || inFlight.current || outbox) return
    transmit({ kind: 'message', body: { client_message_id: crypto.randomUUID(), text: control.label,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', source: 'chat',
      interaction_id: interaction.interaction_id, control_id: control.id } })
  }

  const messages = detail?.id === selected ? detail.messages : []
  const latest = messages.at(-1)
  const unresolved = latest && latest.status !== 'succeeded'
  const busy = workingId !== null || deleting
  const ghost = outbox?.kind === 'message' && !submissionWasAccepted(outbox, messages)

  if (!active) return null
  return <section className={compact ? "chat-layout chat-compact" : "chat-layout"} aria-label={compact ? "Quick Capture chat" : "AI Chat"}>
    {!compact && <aside className="chat-history"><div className="chat-history-heading"><h2>Conversations</h2><button className="icon-button" onClick={newConversation} disabled={creating} aria-label="New conversation"><Icon name="plus" /></button></div><button className="button secondary new-chat" onClick={newConversation} disabled={creating}>{creating ? 'Creating…' : 'New conversation'}</button>{historyError && <p className="inline-error" role="alert">{historyError}<button className="text-button" onClick={() => setRefresh((value) => value + 1)}>Reload history</button></p>}<nav aria-label="Saved conversations">{conversations.map((conversation) => <button key={conversation.id} className={`conversation-link ${selected === conversation.id ? 'selected' : ''}`} aria-current={selected === conversation.id ? 'page' : undefined} onClick={() => selectConversation(conversation.id)}><span>{conversation.title}</span><small>{new Date(conversation.updated_at).toLocaleDateString()}</small></button>)}</nav>{!conversations.length && !historyError && <p className="field-hint">Your conversations will be saved here.</p>}</aside>}
    <div className="chat-thread">
      {compact && <div className="quick-chat-heading">
        <h2>Quick Capture chat</h2>
        <div className="quick-chat-actions">
          <button type="button" className="text-button" onClick={newConversation} disabled={creating || busy}>{creating ? 'Creating…' : 'New chat'}</button>
          <button type="button" className="button secondary" disabled={!selected || creating || deleting} onClick={() => { window.location.hash = `chat/${selected}` }}>Open in AI Chat<Icon name="arrow" size={14} /></button>
        </div>
      </div>}
      <header className="chat-thread-header"><div><h2>{detail?.id === selected ? detail.title : 'AI Chat'}</h2>{!compact && <p>Ask about saved tasks, notes, deadlines, and reminders. Organize tasks and reminders here. Calendar access is not available yet.</p>}</div>{selected ? <button className="text-button danger" type="button" onClick={deleteConversation} disabled={busy || creating || loading || detail?.id !== selected || latest?.status === 'processing'}>{deleting ? 'Deleting…' : 'Delete chat'}</button> : <Icon name="chat" size={21} />}</header>
      <div className="chat-messages" aria-label="Conversation messages" aria-busy={loading && Boolean(selected)}>
        {!selected && <div className="chat-welcome"><Icon name="chat" size={30} /><h3>A place to work through your thoughts.</h3><p>Start a conversation to clarify an idea or plan your next steps. Your history stays in this workspace.</p><button className="button primary" onClick={newConversation} disabled={creating}>Start a conversation</button></div>}
        {selected && loading && !detail && <p className="field-hint" role="status">Restoring conversation…</p>}
        {selected && !loading && !messages.length && !error && <p className="chat-start-hint">What’s on your mind?</p>}
        {messages.map((message) => <article key={message.id} className={`chat-message chat-${message.role}`}><div className="chat-message-label">{message.role === 'user' ? 'You' : 'Agent'}<time dateTime={message.created_at}>{new Date(message.created_at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}</time></div>{message.role === 'user' ? <p className="chat-text">{message.text}</p> : message.envelope ? <ResponseBlocks envelope={message.envelope} busy={busy} onControl={unresolved || outbox || loading ? undefined : respondToControl} onRetry={message.status === 'failed' && latest?.turn_id === message.turn_id ? () => transmit({ kind: 'retry', turnId: message.turn_id, baseAttempt: message.attempt, retryId: crypto.randomUUID() }) : undefined} /> : <p className="chat-thinking" role="status">Thinking… Your message is saved.</p>}</article>)}
        {ghost && <article className="chat-message chat-user"><div className="chat-message-label">You · awaiting acknowledgement</div><p className="chat-text">{outbox.body.text}</p></article>}
        <div ref={messageEnd} />
      </div>
      {error && <div className="chat-connection-error" role="alert"><p>{error}</p><button className="text-button" onClick={() => setRefresh((value) => value + 1)}>Check saved conversation</button></div>}
      {outbox && !busy && <div className="chat-outbox"><p>An unconfirmed submission is kept locally. Checking history never generates another reply.</p><button className="button secondary" onClick={() => transmit(outbox)}>Resubmit same request safely</button></div>}
      <form className="chat-composer" onSubmit={submit}><label className="sr-only" htmlFor="chat-message">Message Dehaze</label><textarea id="chat-message" value={draft} rows={3} maxLength={8000} disabled={!selected || detail?.id !== selected || busy || unresolved || Boolean(outbox) || loading} onChange={(event) => { setDraft(event.target.value); writeChatState(`draft.${selected}`, event.target.value) }} onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); if (!event.repeat) event.currentTarget.form.requestSubmit() } }} placeholder="Write a message…" /><div className="chat-composer-footer"><span>{unresolved ? 'Finish or retry this reply, or start a new conversation.' : 'Enter to send · Shift+Enter for a new line'}</span><button className="button primary" disabled={!selected || detail?.id !== selected || !draft.trim() || busy || unresolved || Boolean(outbox) || loading}>{busy ? 'Waiting for reply…' : 'Send message'}<Icon name="arrow" size={15} /></button></div></form>
    </div>
  </section>
}
