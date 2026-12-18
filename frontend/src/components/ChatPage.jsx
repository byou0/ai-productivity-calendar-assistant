import { useConfirmation } from '../utils/confirmAction'
import { features } from '../auth/config.js'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, calendarApi } from '../api/client'
import { clearCaptureState, beginQuickCapture, captureHasEnded, captureExpiryDelay, canAnswerInteraction, chatIdFromHash, creationKey, draftKey, ensureQuickCapture, hasPendingInteraction, initialConversation, promoteQuickCapture, bindChatState,
  selectionKey, shouldSubmitChatKey, submissionWasAccepted } from '../utils/chat'
import Icon from './Icon'
import ResponseBlocks from './ResponseBlocks'
import { conversationForDisplay } from '../utils/chatPresentation'
import './ChatPage.css'
import { mergeContext, contextKey, contextualMessage } from '../utils/assistant'

export default function ChatPage({ active, compact = false, assistant = false, retainWhenInactive = false, onDataChanged, onEditResource, onPromoted }) {
  const confirm = useConfirmation()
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
  const [historyOpen, setHistoryOpen] = useState(false)
  const [error, setError] = useState('')
  const [captureNotice, setCaptureNotice] = useState('')
  const [draft, setDraft] = useState(() => readChatState(draftKey(selected, compact), ''))
  const [context, setContext] = useState(() => compact ? [] : readChatState(`context.${selected}`, []))
  const [preparing, setPreparing] = useState(false)
  const preparingRef = useRef(false)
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
  const messageViewport = useRef(null)
  const followLatest = useRef(true)
  const scrollOffset = useRef(0)
  const [showLatest, setShowLatest] = useState(false)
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
  const archivedReadOnly = detail?.id === selected && Boolean(detail?.archived_import_id)
  const busy = workingId !== null || deleting || promoting || preparing
  const ghost = ['message', 'edit'].includes(outbox?.kind) && !submissionWasAccepted(outbox, messages)
  const canCompose = !editing && !archivedReadOnly && (selected ? detail?.id === selected : true)
  const composerId = compact ? 'quick-capture-message' : 'chat-message'

  const selectConversation = useCallback((id, navigate = true, persist = true) => {
    if (!chatStorage.active()) return
    selectedRef.current = id
    followLatest.current = true; scrollOffset.current = 0; setShowLatest(false)
    setSelected(id); setDetail(null); setLoading(Boolean(id)); setError('')
    setCaptureNotice('')
    setDraft(readChatState(draftKey(id, compact), ''))
    if (!compact) setContext(readChatState(`context.${id}`, []))
    setOutbox(readChatState(`outbox.${id}`))
    setEditing(readChatState(`edit.${id}`))
    if (persist) writeChatState(selectedKey, id)
    if (navigate && !compact && !assistant) window.location.hash = id ? `chat/${id}` : 'chat'
  }, [compact, assistant, selectedKey, chatStorage, readChatState, writeChatState, setDraft, setOutbox, setSelected, setDetail, setLoading, setError, setEditing])

  useEffect(() => {
    if (compact) return
    const attach = async (event) => {
      if (!chatStorage.active()) return
      if (event.detail?.intent === 'new') {
        if (inFlight.current || preparingRef.current || readChatState(`outbox.${selectedRef.current}`)) { setError('Check or safely resubmit the current message before starting a separate conversation.'); return }
        if (!selectedRef.current && readChatState(draftKey(null, false), '').trim()
          && !await confirm('Replace the unsent new-conversation draft? Saved conversations and their drafts will remain.')) return
        writeChatState(creatingKey, null)
        writeChatState(draftKey(null, false), null)
        writeChatState('context.null', null)
        selectConversation(null, false)
      }
      const id = selectedRef.current
      const next = mergeContext(readChatState(`context.${id}`, []), event.detail?.context || [])
      setContext(next); writeChatState(`context.${id}`, next)
      if (event.detail?.draft) {
        const previous = readChatState(draftKey(id, false), '')
        const nextDraft = previous.trim() ? `${previous}\n\n${event.detail.draft}` : event.detail.draft
        setDraft(nextDraft); writeChatState(draftKey(id, false), nextDraft)
      }
      event.detail?.onAccepted?.()
      requestAnimationFrame(() => document.getElementById('chat-message')?.focus())
    }
    window.addEventListener('dehaze:ask', attach)
    return () => window.removeEventListener('dehaze:ask', attach)
  }, [compact, chatStorage, readChatState, writeChatState, selectConversation, creatingKey, confirm])

  const clearExpiredCapture = useCallback((failure, id) => {
    if (!compact || !captureHasEnded(failure) || selectedRef.current !== id) return false
    // Preserve unsent draft text, but never carry a stale interaction/outbox forward.
    const unsent = readChatState(draftKey(id, true), '') || readChatState(`edit.${id}`)?.text || ''
    if (unsent) writeChatState(draftKey(null, true), unsent)
    writeChatState(draftKey(id, true), null)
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
    api.conversations(controller.signal).then((rows) => { if (!controller.signal.aborted) { setConversations(rows); setHistoryError('') } }).catch((error) => {
      if (!controller.signal.aborted && error.name !== 'AbortError') setHistoryError(error.message)
    })
    return () => controller.abort()
  }, [active, refresh, workingId, compact, selected])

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
          if (pending.kind === 'message' && readChatState(`draft.${selected}`, '') === (pending.draftText ?? pending.body.text)) {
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
    if (!active) return
    if (followLatest.current) messageEnd.current?.scrollIntoView({ block: 'nearest' })
    else if (messageViewport.current) messageViewport.current.scrollTo({ top: scrollOffset.current, behavior: 'instant' })
  }, [active, messageCount, lastMessageStatus, outbox])

  async function newConversation() {
    if (creatingRef.current || deletingRef.current || promotingRef.current || preparingRef.current) return
    if (compact) {
      if (loading || inFlight.current || outbox || detail?.messages.at(-1)?.status === 'processing') return
      if ((selected && detail?.id !== selected || hasPendingInteraction(detail?.messages) || draft.trim() || editing || detail?.messages.at(-1)?.status === 'failed')
          && !await confirm('Clear this temporary workspace and its unfinished work? Saved items will be kept. Screenshot review is separate.')) return
      creatingRef.current = true; setCreating(true)
      try {
        if (selected) await api.retireConversation(selected)
        clearCaptureState(chatStorage, selected)
        selectConversation(null, false, false)
        writeChatState(creatingKey, null)
        setSubmittedControl(null); setError('')
        setCaptureNotice('Capture cleared. Saved workspace items and screenshot review are kept.')
      } catch (failure) {
        if (!clearExpiredCapture(failure, selected)) setError(`${failure.message} Your current capture is kept. Try Clear capture again.`)
      } finally { creatingRef.current = false; setCreating(false) }
      return
    }
    if (inFlight.current || outbox) return
    // Lazy creation: opening a fresh composer does not create an empty record.
    // The previous conversation's draft and pending plan remain associated by ID.
    if (!selected && draft.trim() && !await confirm('Clear the unsent new-conversation draft? Saved history will remain.')) return
    writeChatState(creatingKey, null)
    writeChatState(draftKey(null, false), null)
    writeChatState('context.null', null)
    selectConversation(null, true)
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
      onPromoted?.()
    } catch (failure) { if (!clearExpiredCapture(failure, id)) setError(`${failure.message} This capture is kept; try Continue in AI Chat again.`) }
    finally { promotingRef.current = false; setPromoting(false) }
  }

  async function deleteConversation() {
    if (!selected || deletingRef.current || inFlight.current || creatingRef.current) return
    if (!await confirm('Delete this chat, its message history, and its draft? Saved task and reminder changes will be kept. This cannot be undone.')) return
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
      if (readChatState(creatingKey) === id) {
        creatingRef.current = true; setCreating(true)
        if (compact) await ensureQuickCapture(api, id)
        else { await api.createConversation(id); writeChatState(creatingKey, null) }
        creatingRef.current = false; setCreating(false)
      }
      if (pending.kind === 'message') result = await api.sendMessage(id, pending.body)
      else if (pending.kind === 'edit') result = await api.editMessage(id, pending.messageId, pending.body)
      else result = await api.retryTurn(id, pending.turnId, pending.retryId)
      writeChatState(`outbox.${id}`, null)
      if (pending.kind === 'edit') { writeChatState(`edit.${id}`, null); if (selectedRef.current === id) setEditing(null) }
      if (pending.kind === 'message' && readChatState(`draft.${id}`, '') === (pending.draftText ?? pending.body.text)) writeChatState(`draft.${id}`, '')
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
      creatingRef.current = false; setCreating(false)
      inFlight.current = false; setWorkingId(null); setRefresh((value) => value + 1)
      onDataChanged?.({ calendarChanged: !result || result.assistant_message?.envelope?.blocks.some((block) => block.resource_kind === 'calendar_event') })
    }
  }

  async function submit(event) {
    event.preventDefault()
    if (editing || !draft.trim() || (selected && detail?.id !== selected) || loading || inFlight.current || preparingRef.current || creatingRef.current || promotingRef.current || outbox || detail?.messages.at(-1)?.status === 'processing' || detail?.messages.at(-1)?.status === 'failed') return
    const originalDraft = draft, originalId = selectedRef.current
    preparingRef.current = true; setPreparing(true); setError('')
    let text
    try { text = compact ? draft : await contextualMessage(draft, context, api, calendarApi) }
    catch (failure) { setError(`Attached context could not be checked. ${failure.message} Remove unavailable context to continue.`); return }
    finally { preparingRef.current = false; setPreparing(false) }
    if (!chatStorage.active() || selectedRef.current !== originalId) return
    followLatest.current = true; setShowLatest(false)
    let id = selectedRef.current
    if (!id) {
      id = compact ? beginQuickCapture(draft) : readChatState(creatingKey) || crypto.randomUUID()
      if (!compact) {
        writeChatState(creatingKey, id); writeChatState(draftKey(id, false), draft)
        writeChatState(`context.${id}`, context); writeChatState(draftKey(null, false), null); writeChatState('context.null', null)
      }
      selectConversation(id, false)
    }
    transmit({ kind: 'message', draftText: originalDraft, body: { client_message_id: crypto.randomUUID(), text, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', source: compact ? 'quick_capture' : 'chat' } }, id)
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

  const conversationPicker = assistant && <label className="assistant-conversation-picker">Continue saved conversation<select aria-label="Continue saved conversation" value={selected || ''} disabled={busy || creating} onChange={(event) => { if (event.target.value) selectConversation(event.target.value, false) }}><option value="">Choose a conversation</option>{conversations.map((row) => <option key={row.id} value={row.id}>{row.title}</option>)}</select></label>

  const composer = (
      <form className="chat-composer" onSubmit={submit}>
        <label className="sr-only" htmlFor={composerId}>{compact ? 'Quick Capture message' : 'Message Dehaze'}</label>
        <textarea id={composerId} value={draft} rows={compact ? 2 : 3} maxLength={8000}
          disabled={!canCompose || busy || promoting || unresolved || Boolean(outbox) || loading}
          onChange={(event) => { setDraft(event.target.value); writeChatState(draftKey(selected, compact), event.target.value) }}
          onKeyDown={(event) => { if (shouldSubmitChatKey(event)) { event.preventDefault(); event.currentTarget.form.requestSubmit() } }}
          placeholder={compact ? 'Capture a thought, task, or reminder\u2026' : 'Write a message…'} />
        <div className="chat-composer-footer"><span className={unresolved ? undefined : 'chat-keyboard-hint'}>{unresolved ? 'Finish or retry this reply, or start a new conversation.' : 'Enter to send · Shift+Enter for a new line'}</span>
          <button className="button primary" disabled={!canCompose || !draft.trim() || busy || promoting || unresolved || Boolean(outbox) || loading}>{busy ? 'Waiting for reply…' : compact && !selected ? 'Capture' : 'Send message'}<Icon name="arrow" size={15} /></button>
        </div>
      </form>
  )
  if (!active && !retainWhenInactive) return null
  return <section className={compact ? `chat-layout chat-compact${selected ? ' has-conversation' : ''}` : "chat-layout"} aria-label={compact ? "Quick Capture chat" : "AI Chat"}>
    {!compact && !assistant && <aside className={`chat-history ${historyOpen ? 'history-open' : ''}`}><div className="chat-history-heading"><h2>Conversations</h2><button className="button secondary mobile-history-toggle" aria-expanded={historyOpen} onClick={() => setHistoryOpen((value) => !value)}>{historyOpen ? 'Hide history' : 'History'}</button></div><button className="button primary new-chat" onClick={newConversation} disabled={busy || creating || Boolean(outbox)}>{creating ? 'Creating…' : 'New conversation'}</button>{historyError && <p className="inline-error" role="alert">{historyError}<button className="text-button" onClick={() => setRefresh((value) => value + 1)}>Reload history</button></p>}<nav aria-label="Saved conversations">{conversations.map((conversation) => <button key={conversation.id} className={`conversation-link ${selected === conversation.id ? 'selected' : ''}`} aria-current={selected === conversation.id ? 'page' : undefined} onClick={() => selectConversation(conversation.id)}><span>{conversation.title}</span><small>{new Date(conversation.updated_at).toLocaleDateString()}</small></button>)}</nav>{!conversations.length && !historyError && <p className="field-hint">Your conversations will be saved here.</p>}</aside>}
    <div className="chat-thread">
      {compact && selected && <div className="quick-chat-heading">
        <div className="quick-chat-actions">
          <button type="button" className="text-button" onClick={newConversation} disabled={loading || creating || busy || Boolean(outbox) || promoting || latest?.status === 'processing'}>New capture</button>
          <button type="button" className="text-button" disabled={!selected || creating || deleting || promoting || loading || detail?.id !== selected} onClick={continueInChat}>{promoting ? 'Opening…' : 'Continue in AI Chat'}<Icon name="arrow" size={14} /></button>
        </div>
      </div>}
      {!compact && <header className={`chat-thread-header${assistant ? ' assistant-thread-header' : ''}`}><div><h2>{detail?.id === selected ? detail.title : 'New conversation'}</h2><p>{assistant ? selected ? 'Continuing this saved conversation.' : 'A separate conversation starts with your first message.' : 'Work with your tasks, notes, reminders, and connected Google Calendar.'}</p></div>{assistant && <button className="button secondary" disabled={busy || creating || Boolean(outbox)} onClick={newConversation}>New conversation</button>}{historyError && assistant && <p role="alert">{historyError}<button className="text-button" onClick={() => setRefresh((value) => value + 1)}>Reload history</button></p>}{(selected || assistant) ? <details className="chat-conversation-menu"><summary>Conversation options</summary>{conversationPicker}{selected && <button className="text-button danger" type="button" onClick={deleteConversation} disabled={busy || creating || loading || detail?.id !== selected || latest?.status === 'processing'}>{deleting ? 'Deleting…' : 'Delete conversation'}</button>}</details> : <Icon name="chat" size={21} />}</header>}
      {archivedReadOnly && <p className="field-hint">Imported conversation history is read-only. Use New conversation to continue; saved resources remain available.</p>}
      {compact && captureNotice && <p className="field-hint" role="status">{captureNotice}</p>}
      <div className="chat-transcript"><div className="chat-messages" ref={messageViewport} aria-label="Conversation messages" aria-busy={loading && Boolean(selected)} onScroll={(event) => { if (!active) return; const node = event.currentTarget; scrollOffset.current = node.scrollTop; const nearEnd = node.scrollHeight - node.scrollTop - node.clientHeight < 80; followLatest.current = nearEnd; setShowLatest(!nearEnd) }}>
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
      {showLatest && <button className="button secondary jump-latest" onClick={() => { followLatest.current = true; setShowLatest(false); messageEnd.current?.scrollIntoView({ block: 'nearest' }) }}>Jump to latest</button>}
      </div>
      {error && <div className="chat-connection-error" role="alert"><p>{error}</p><button className="text-button" onClick={() => setRefresh((value) => value + 1)}>Check saved conversation</button></div>}
      {outbox && !busy && <div className="chat-outbox"><p>An unconfirmed submission is kept locally. Checking history never generates another reply.</p><button className="button secondary" onClick={() => transmit(outbox)}>Resubmit same request safely</button></div>}
      {!compact && context.length > 0 && <div className="context-chips" aria-label="Attached context">{context.map((chip, index) => <button className="context-chip" type="button" key={contextKey(chip)} disabled={busy} aria-label={`Remove context: ${chip.label}`} onClick={() => { const next = context.filter((_, position) => position !== index); setContext(next); writeChatState(`context.${selected}`, next) }}>{chip.label}<Icon name="close" size={12} /></button>)}</div>}
      {!compact && context.length > 0 && <p className="context-help field-hint">Remove a chip to detach that reference. Dehaze can still retrieve authorized workspace records.</p>}
      {composer}
    </div>
  </section>
}
