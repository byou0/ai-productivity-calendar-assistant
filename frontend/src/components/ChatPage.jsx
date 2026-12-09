import { features } from '../auth/config.js'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { beginQuickCapture, captureHasEnded, captureExpiryDelay, canAnswerInteraction, chatIdFromHash, creationKey, draftKey, ensureQuickCapture, hasPendingInteraction, initialConversation, promoteQuickCapture, bindChatState,
  selectionKey, shouldSubmitChatKey, submissionWasAccepted } from '../utils/chat'
import Icon from './Icon'
import ResponseBlocks from './ResponseBlocks'
import { conversationForDisplay } from '../utils/chatPresentation'
import './ChatPage.css'

export default function ChatPage({ active, compact = false, onDataChanged, onEditResource }) {
  const [chatStorage] = useState(bindChatState)
  const { read: readChatState, write: writeChatState } = chatStorage
  const selectedKey = selectionKey(compact)
  const creatingKey = creationKey(compact)
  const [selected, setSelected] = useState(() => initialConversation(compact))
  const selectedRef = useRef(selected)
  const [conversations, setConversations] = useState([])
  const [detail, setDetail] = useState(null)
  const [loading, setLoading] = useState(Boolean(selected))
  const [historyError, setHistoryError] = useState('')
  const [error, setError] = useState('')
  const [captureNotice, setCaptureNotice] = useState('')
  const [draft, setDraft] = useState(() => readChatState(draftKey(selected, compact), ''))
  const [outbox, setOutbox] = useState(() => readChatState(`outbox.${selected}`))
  const [workingId, setWorkingId] = useState(null)
  const [creating, setCreating] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [promoting, setPromoting] = useState(false)
  const [editing, setEditing] = useState(() => readChatState(`edit.${selected}`))
  const [refresh, setRefresh] = useState(0)
  const [submittedControl, setSubmittedControl] = useState(null)
  const inFlight = useRef(false)
  const creatingRef = useRef(false)
  const deletingRef = useRef(false)
  const promotingRef = useRef(false)
  const messageEnd = useRef(null)
  const messages = detail?.id === selected ? detail.messages : []
  const displayMessages = conversationForDisplay(messages)
  const selectedControl = outbox?.body?.interaction_id ? {
    interactionId: outbox.body.interaction_id, controlId: outbox.body.control_id,
  } : submittedControl?.conversationId === selected ? submittedControl : null
  const latest = messages.at(-1)
  const latestUser = messages.findLast((message) => message.role === 'user')
  const activeMutations = latest?.envelope?.blocks.some((block) => block.type === 'action_result' && !block.undone &&
    (block.status === 'succeeded' || block.resource_kind === 'calendar_event' && ['processing', 'failed'].includes(block.status) && block.error?.retryable))
  const unresolved = latest && latest.status !== 'succeeded'
  const busy = workingId !== null || deleting || promoting
  const ghost = ['message', 'edit'].includes(outbox?.kind) && !submissionWasAccepted(outbox, messages)
  const canCompose = !editing && (selected ? detail?.id === selected : compact)
  const composerId = compact ? 'quick-capture-message' : 'chat-message'

  const selectConversation = useCallback((id, navigate = true, persist = true) => {
    if (!chatStorage.active()) return
    selectedRef.current = id
    setSelected(id); setDetail(null); setLoading(Boolean(id)); setError('')
    setCaptureNotice('')
    setDraft(readChatState(draftKey(id, compact), ''))
    setOutbox(readChatState(`outbox.${id}`))
    setEditing(readChatState(`edit.${id}`))
    if (persist) writeChatState(selectedKey, id)
    if (navigate && !compact) window.location.hash = id ? `chat/${id}` : 'chat'
  }, [compact, selectedKey, chatStorage, readChatState, writeChatState, setDraft, setOutbox, setSelected, setDetail, setLoading, setError, setEditing])

  const clearExpiredCapture = useCallback((failure, id) => {
    if (!compact || !captureHasEnded(failure) || selectedRef.current !== id) return false
    // Preserve unsent draft text, but never carry a stale interaction/outbox forward.
    const unsent = readChatState(draftKey(id, true), '') || readChatState(`edit.${id}`)?.text || ''
    if (unsent) writeChatState(draftKey(null, true), unsent)
    writeChatState(`outbox.${id}`, null)
    writeChatState(`edit.${id}`, null)
    if (readChatState(creatingKey) === id) writeChatState(creatingKey, null)
    selectConversation(null, false, readChatState(selectedKey) === id)
    setSubmittedControl(null)
    setError('')
    setCaptureNotice(failure.code === 'conversation_expired'
      ? 'Your previous capture expired. Saved items are still available.'
      : 'Your previous capture is no longer available. Saved items are still available.')
    return true
  }, [compact, creatingKey, selectedKey, readChatState, writeChatState, selectConversation])

  useEffect(() => {
    if (compact) return
    function routeChanged() {
      if (window.location.hash.split('/')[0] !== '#chat') return
      const id = chatIdFromHash() || readChatState('selected')
      if (id !== selectedRef.current) selectConversation(id, false)
    }
    window.addEventListener('hashchange', routeChanged)
    return () => window.removeEventListener('hashchange', routeChanged)
  }, [compact, selectConversation, readChatState])

  useEffect(() => {
    if (compact || !active || !selected) return
    writeChatState('selected', selected)
    if (window.location.hash === '#chat') window.history.replaceState(null, '', `#chat/${selected}`)
  }, [active, selected, compact, writeChatState])

  useEffect(() => {
    if (!active || compact) return
    const controller = new AbortController()
    api.conversations(controller.signal).then((rows) => { setConversations(rows); setHistoryError('') }).catch((error) => {
      if (error.name !== 'AbortError') setHistoryError(error.message)
    })
    return () => controller.abort()
  }, [active, refresh, workingId, compact])

  useEffect(() => {
    if (!active || !selected || creating) return
    const controller = new AbortController()
    let timer
    let expiryTimer
    let checking = false
    async function restore() {
      if (controller.signal.aborted || checking) return
      checking = true
      window.clearTimeout(timer); window.clearTimeout(expiryTimer)
      try {
        const current = await api.conversation(selected, controller.signal)
        if (controller.signal.aborted || selectedRef.current !== selected) return
        setDetail(current); setLoading(false)
        const pending = readChatState(`outbox.${selected}`)
        if (submissionWasAccepted(pending, current.messages)) {
          writeChatState(`outbox.${selected}`, null); setOutbox(null)
          if (pending.kind === 'edit') { writeChatState(`edit.${selected}`, null); setEditing(null) }
          if (pending.kind === 'message' && readChatState(`draft.${selected}`, '') === pending.body.text) {
            writeChatState(`draft.${selected}`, ''); setDraft('')
          }
        }
        if (current.messages.at(-1)?.status === 'processing' || workingId === selected) timer = window.setTimeout(restore, 2500)
        else if (compact) {
          const delay = captureExpiryDelay(current)
          if (delay !== null) expiryTimer = window.setTimeout(restore, delay)
        }
      } catch (error) {
        if (controller.signal.aborted || selectedRef.current !== selected) return
        // A check racing a local mutation cannot discard its in-flight state.
        // The mutation's completion/refresh will revalidate once it has settled.
        if (compact && captureHasEnded(error) && (inFlight.current || creatingRef.current || promotingRef.current || deletingRef.current)) {
          timer = window.setTimeout(restore, 2500)
          return
        }
        if (clearExpiredCapture(error, selected)) return
        if (error.name !== 'AbortError') {
          setError(error.message); setLoading(false)
          if (workingId === selected || compact) timer = window.setTimeout(restore, workingId === selected ? 4000 : 60000)
        }
      } finally { checking = false }
    }
    const checkWhenVisible = () => { if (!document.hidden) restore() }
    if (compact) {
      window.addEventListener('focus', checkWhenVisible)
      document.addEventListener('visibilitychange', checkWhenVisible)
    }
    restore()
    return () => {
      controller.abort(); window.clearTimeout(timer); window.clearTimeout(expiryTimer)
      window.removeEventListener('focus', checkWhenVisible)
      document.removeEventListener('visibilitychange', checkWhenVisible)
    }
  }, [active, selected, refresh, workingId, creating, compact, readChatState, writeChatState, clearExpiredCapture])

  const messageCount = detail?.messages.length
  const lastMessageStatus = detail?.messages.at(-1)?.status
  useEffect(() => {
    if (active) messageEnd.current?.scrollIntoView({ block: 'nearest' })
  }, [active, messageCount, lastMessageStatus, outbox])

  async function newConversation() {
    if (creatingRef.current || deletingRef.current || promotingRef.current) return
    if (compact) {
      if (loading || inFlight.current || outbox || detail?.messages.at(-1)?.status === 'processing') return
      if ((selected && detail?.id !== selected || hasPendingInteraction(detail?.messages) || draft.trim() || editing || detail?.messages.at(-1)?.status === 'failed')
          && !window.confirm('This capture has unfinished work. Start a new capture? The previous temporary conversation will end. Saved items will be kept.')) return
      creatingRef.current = true; setCreating(true)
      try {
        if (selected) await api.retireConversation(selected)
        selectConversation(null, false)
        writeChatState(creatingKey, null)
        setSubmittedControl(null); setError('')
      } catch (failure) {
        if (!clearExpiredCapture(failure, selected)) setError(`${failure.message} Your current capture is kept. Try New capture again.`)
      } finally { creatingRef.current = false; setCreating(false) }
      return
    }
    creatingRef.current = true; setCreating(true); setError('')
    const id = readChatState(creatingKey) || crypto.randomUUID()
    writeChatState(creatingKey, id)
    try {
      const saved = await api.createConversation(id)
      writeChatState(creatingKey, null)
      selectConversation(saved.id, !compact)
      setRefresh((value) => value + 1)
    } catch (error) { setError(error.message) }
    finally { creatingRef.current = false; setCreating(false) }
  }

  async function continueInChat() {
    const id = selectedRef.current
    if (!id || creatingRef.current || promotingRef.current || deletingRef.current) return
    promotingRef.current = true; setPromoting(true); setError('')
    try {
      await promoteQuickCapture(api, id)
      // Keep per-ID draft/outbox state for the full Chat instance to restore.
      if (selectedRef.current === id) selectConversation(null, false)
      window.location.hash = `chat/${id}`
    } catch (failure) { if (!clearExpiredCapture(failure, id)) setError(`${failure.message} This capture is kept; try Continue in AI Chat again.`) }
    finally { promotingRef.current = false; setPromoting(false) }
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
      if (readChatState(selectedKey) === id) writeChatState(selectedKey, null)
      setConversations((rows) => rows.filter((row) => row.id !== id))
      if (selectedRef.current === id) selectConversation(null, !compact)
      setRefresh((value) => value + 1)
    } catch (error) {
      if (selectedRef.current === id) setError(error.message)
      else setHistoryError(error.message)
    } finally { deletingRef.current = false; setDeleting(false) }
  }

  async function transmit(pending, conversationId = selectedRef.current) {
    if (inFlight.current || deletingRef.current || !conversationId) return
    inFlight.current = true
    const id = conversationId
    setWorkingId(id); setError(''); setOutbox(pending)
    writeChatState(`outbox.${id}`, pending)
    let result
    try {
      if (compact && readChatState(creatingKey) === id) {
        creatingRef.current = true; setCreating(true)
        await ensureQuickCapture(api, id)
        creatingRef.current = false; setCreating(false)
      }
      if (pending.kind === 'message') result = await api.sendMessage(id, pending.body)
      else if (pending.kind === 'edit') result = await api.editMessage(id, pending.messageId, pending.body)
      else result = await api.retryTurn(id, pending.turnId, pending.retryId)
      writeChatState(`outbox.${id}`, null)
      if (pending.kind === 'edit') { writeChatState(`edit.${id}`, null); if (selectedRef.current === id) setEditing(null) }
      if (pending.kind === 'message' && readChatState(`draft.${id}`, '') === pending.body.text) writeChatState(`draft.${id}`, '')
      if (selectedRef.current === id) {
        setOutbox(null)
        if (pending.kind === 'message' && !readChatState(`draft.${id}`, '')) setDraft('')
      }
    } catch (error) {
      if (clearExpiredCapture(error, id)) return
      if (pending.kind === 'edit' && [409, 422].includes(error.status)) {
        writeChatState(`outbox.${id}`, null)
        if (selectedRef.current === id) setOutbox(null)
      }
      if (selectedRef.current === id) setError(`${error.message} Your message remains available; check the conversation before resubmitting.`)
    } finally {
      if (compact) { creatingRef.current = false; setCreating(false) }
      inFlight.current = false; setWorkingId(null); setRefresh((value) => value + 1)
      onDataChanged?.({ calendarChanged: !result || result.assistant_message?.envelope?.blocks.some((block) => block.resource_kind === 'calendar_event') })
    }
  }

  function submit(event) {
    event.preventDefault()
    if (editing || !draft.trim() || (!selected && !compact) || (selected && detail?.id !== selected) || loading || inFlight.current || creatingRef.current || promotingRef.current || outbox || detail?.messages.at(-1)?.status === 'processing' || detail?.messages.at(-1)?.status === 'failed') return
    let id = selectedRef.current
    if (!id) {
      id = beginQuickCapture(draft)
      selectConversation(id, false)
    }
    transmit({ kind: 'message', body: { client_message_id: crypto.randomUUID(), text: draft, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', source: compact ? 'quick_capture' : 'chat' } }, id)
  }

  function respondToControl(interaction, control, reminderChoices = [], creationChoices = []) {
    if (loading || inFlight.current || outbox || selectedControl?.interactionId === interaction.interaction_id) return
    setSubmittedControl({ conversationId: selectedRef.current, interactionId: interaction.interaction_id, controlId: control.id })
    transmit({ kind: 'message', body: { client_message_id: crypto.randomUUID(), text: control.label,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', source: compact ? 'quick_capture' : 'chat',
        interaction_id: interaction.interaction_id, control_id: control.id, ...(creationChoices.length ? { creation_choices: creationChoices } : {}), ...(reminderChoices.length ? { reminder_choices: reminderChoices } : {}) } })
  }

  function editMessage(message) {
    const state = { messageId: message.id, text: message.text, expectedAttempt: message.attempt }
    setEditing(state); writeChatState(`edit.${selected}`, state)
  }

  function cancelEdit() { setEditing(null); writeChatState(`edit.${selected}`, null) }

  function saveEdit(event) {
    event.preventDefault()
    if (!editing?.text.trim() || inFlight.current || outbox || loading || activeMutations) return
    transmit({ kind: 'edit', messageId: editing.messageId,
      body: { request_id: crypto.randomUUID(), text: editing.text, expected_attempt: editing.expectedAttempt } })
  }

  async function undoAction({ actionId, turnId }) {
    if (!selected || inFlight.current || outbox || loading) return
    const id = selected
    inFlight.current = true; setWorkingId(id); setError('')
    try {
      const result = actionId ? await api.undoAction(id, actionId, crypto.randomUUID()) : await api.undoTurn(id, turnId, crypto.randomUUID())
      onDataChanged?.({ calendarChanged: result.calendar_changed })
    } catch (failure) { if (!clearExpiredCapture(failure, id)) setError(failure.message); onDataChanged?.({ calendarChanged: true }) }
    finally { inFlight.current = false; setWorkingId(null); setRefresh((value) => value + 1) }
  }

  async function editResource(block) {
    if (inFlight.current || loading || !onEditResource) return
    setError('')
    try { await onEditResource(block) } catch (failure) { setError(failure.message) }
  }

  if (!active) return null
  return <section className={compact ? `chat-layout chat-compact${selected ? ' has-conversation' : ''}` : "chat-layout"} aria-label={compact ? "Quick Capture chat" : "AI Chat"}>
    {!compact && <aside className="chat-history"><div className="chat-history-heading"><h2>Conversations</h2></div><button className="button primary new-chat" onClick={newConversation} disabled={creating}>{creating ? 'Creating…' : 'New conversation'}</button>{historyError && <p className="inline-error" role="alert">{historyError}<button className="text-button" onClick={() => setRefresh((value) => value + 1)}>Reload history</button></p>}<nav aria-label="Saved conversations">{conversations.map((conversation) => <button key={conversation.id} className={`conversation-link ${selected === conversation.id ? 'selected' : ''}`} aria-current={selected === conversation.id ? 'page' : undefined} onClick={() => selectConversation(conversation.id)}><span>{conversation.title}</span><small>{new Date(conversation.updated_at).toLocaleDateString()}</small></button>)}</nav>{!conversations.length && !historyError && <p className="field-hint">Your conversations will be saved here.</p>}</aside>}
    <div className="chat-thread">
      {compact && selected && <div className="quick-chat-heading">
        <div className="quick-chat-actions">
          <button type="button" className="text-button" onClick={newConversation} disabled={loading || creating || busy || Boolean(outbox) || promoting || latest?.status === 'processing'}>New capture</button>
          <button type="button" className="text-button" disabled={!selected || creating || deleting || promoting || loading || detail?.id !== selected} onClick={continueInChat}>{promoting ? 'Opening…' : 'Continue in AI Chat'}<Icon name="arrow" size={14} /></button>
        </div>
      </div>}
      {!compact && <header className="chat-thread-header"><div><h2>{detail?.id === selected ? detail.title : 'AI Chat'}</h2><p>Work with your tasks, notes, reminders, and connected Google Calendar.</p></div>{selected ? <details className="chat-conversation-menu"><summary>Conversation options</summary><button className="text-button danger" type="button" onClick={deleteConversation} disabled={busy || creating || loading || detail?.id !== selected || latest?.status === 'processing'}>{deleting ? 'Deleting…' : 'Delete conversation'}</button></details> : <Icon name="chat" size={21} />}</header>}
      {compact && captureNotice && <p className="field-hint" role="status">{captureNotice}</p>}
      <div className="chat-messages" aria-label="Conversation messages" aria-busy={loading && Boolean(selected)}>
        {!selected && !compact && <div className="chat-welcome"><Icon name="chat" size={30} /><h3>A place to work through your thoughts.</h3><p>Start a conversation to clarify an idea or plan your next steps. Your history stays in this workspace.</p></div>}
        {selected && loading && !detail && <p className="field-hint" role="status">Restoring conversation…</p>}
        {selected && !loading && !messages.length && !error && <p className="chat-start-hint">What’s on your mind?</p>}
        {displayMessages.map((message) => <article key={message.id} className={`chat-message chat-${message.role}`}>
          <div className="chat-message-label">{message.role === 'user' ? 'You' : 'Agent'}<time dateTime={message.created_at}>{new Date(message.created_at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}</time></div>
          {message.role === 'user' ? editing?.messageId === message.id ? <form className="chat-edit-form" onSubmit={saveEdit}>
            <label className="sr-only" htmlFor={`edit-${message.id}`}>Edit message</label>
            <textarea id={`edit-${message.id}`} rows={3} maxLength={8000} value={editing.text} disabled={busy || Boolean(outbox)}
              onChange={(event) => { const value = { ...editing, text: event.target.value }; setEditing(value); writeChatState(`edit.${selected}`, value) }}
              onKeyDown={(event) => { if (shouldSubmitChatKey(event)) { event.preventDefault(); event.currentTarget.form.requestSubmit() } }} />
            <p className="field-hint">Editing does not reverse saved actions.{activeMutations ? ' Undo the affected workspace actions first, or cancel and send a new correction. Calendar changes require explicit updates.' : ''}</p>
            <button className="button secondary" type="submit" disabled={busy || Boolean(outbox) || loading || activeMutations || !editing.text.trim()}>Save and regenerate</button>
            <button className="text-button" type="button" disabled={busy || Boolean(outbox)} onClick={cancelEdit}>Cancel</button>
          </form> : <><p className="chat-text">{message.text}</p>{features.messageEditing && message.id === latestUser?.id && message.status !== 'processing' && <button className="text-button" disabled={busy || loading || Boolean(outbox)} onClick={() => editMessage(message)}>Edit message</button>}</>
            : message.envelope ? <ResponseBlocks envelope={message.envelope} selectedControl={selectedControl} busy={busy} onUndo={latest?.status === 'processing' || outbox || loading ? undefined : undoAction}
              onEdit={latest?.status === 'processing' || outbox || loading || !onEditResource ? undefined : editResource}
              onControl={canAnswerInteraction(latest, outbox, loading) ? respondToControl : undefined}
              onRetry={message.status === 'failed' && latest?.turn_id === message.turn_id ? () => transmit({ kind: 'retry', turnId: message.turn_id, baseAttempt: message.attempt, retryId: crypto.randomUUID() }) : undefined} />
              : <p className="chat-thinking" role="status">Thinking… Your message is saved.</p>}
        </article>)}
        {ghost && <article className="chat-message chat-user"><div className="chat-message-label">You · awaiting acknowledgement</div><p className="chat-text">{outbox.body.text}</p></article>}
        <div ref={messageEnd} />
      </div>
      {error && <div className="chat-connection-error" role="alert"><p>{error}</p><button className="text-button" onClick={() => setRefresh((value) => value + 1)}>Check saved conversation</button></div>}
      {outbox && !busy && <div className="chat-outbox"><p>An unconfirmed submission is kept locally. Checking history never generates another reply.</p><button className="button secondary" onClick={() => transmit(outbox)}>Resubmit same request safely</button></div>}
      <form className="chat-composer" onSubmit={submit}>
        {compact && <p className="field-hint">Capture can save clear tasks and notes directly. Review the saved item below; Calendar changes always wait for approval.</p>}
        <label className="sr-only" htmlFor={composerId}>{compact ? 'Quick Capture message' : 'Message Dehaze'}</label>
        <textarea id={composerId} value={draft} rows={compact ? 2 : 3} maxLength={8000}
          disabled={!canCompose || busy || promoting || unresolved || Boolean(outbox) || loading}
          onChange={(event) => { setDraft(event.target.value); writeChatState(draftKey(selected, compact), event.target.value) }}
          onKeyDown={(event) => { if (shouldSubmitChatKey(event)) { event.preventDefault(); event.currentTarget.form.requestSubmit() } }}
          placeholder={compact ? 'Capture a thought, task, or reminder…' : 'Write a message…'} />
        <div className="chat-composer-footer"><span>{unresolved ? 'Finish or retry this reply, or start a new conversation.' : 'Enter to send · Shift+Enter for a new line'}</span>
          <button className="button primary" disabled={!canCompose || !draft.trim() || busy || promoting || unresolved || Boolean(outbox) || loading}>{busy ? 'Waiting for reply…' : compact && !selected ? 'Capture' : 'Send message'}<Icon name="arrow" size={15} /></button>
        </div>
      </form>
    </div>
  </section>
}
