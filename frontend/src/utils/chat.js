import { workspaceScope } from '../auth/workspace.js'
const prefix = 'dehaze.chat.'
const memory = new Map()

export const selectionKey = (compact) => compact ? 'quick_capture.selected' : 'selected'
export const creationKey = (compact) => compact ? 'quick_capture.creating' : 'creating'
export const draftKey = (id, compact) => `draft.${id || (compact ? 'quick_capture.new' : 'null')}`

export function initialConversation(compact) {
  return compact ? readChatState(selectionKey(true)) : chatIdFromHash() || readChatState(selectionKey(false))
}

export function hasPendingInteraction(messages = []) {
  return messages.some((message) => message.envelope?.blocks?.some((block) => block.type === 'interaction' && block.status === 'pending'))
}

export function shouldSubmitChatKey(event) {
  return event.key === 'Enter' && !event.shiftKey && !event.altKey && !event.repeat
    && !event.nativeEvent?.isComposing
}

export function beginQuickCapture(text, id = crypto.randomUUID()) {
  writeChatState(`draft.${id}`, text)
  writeChatState(draftKey(null, true), null)
  writeChatState(creationKey(true), id)
  writeChatState(selectionKey(true), id)
  return id
}

export async function ensureQuickCapture(api, id) {
  const { read: readChatState, write: writeChatState } = bindChatState()
  if (readChatState(creationKey(true)) !== id) return
  await api.createConversation(id, true)
  if (readChatState(creationKey(true)) === id) writeChatState(creationKey(true), null)
}

export function resetQuickCapture() {
  writeChatState(selectionKey(true), null)
  writeChatState(creationKey(true), null)
}

export async function promoteQuickCapture(api, id) {
  const scope = workspaceScope()
  const { read: readChatState, write: writeChatState } = bindChatState()
  const saved = await api.promoteConversation(id)
  if (!scope.active()) throw new DOMException('Account changed.', 'AbortError')
  if (readChatState(selectionKey(true)) === id) resetQuickCapture()
  writeChatState('selected', id)
  return saved
}

export function readChatState(key, fallback = null, scope = workspaceScope()) {
  const savedKey = scope.namespace + key
  try { return JSON.parse(localStorage.getItem(prefix + savedKey)) ?? memory.get(savedKey) ?? fallback }
  catch { return memory.get(savedKey) ?? fallback }
}

export function writeChatState(key, value, scope = workspaceScope()) {
  if (!scope.active()) return
  key = scope.namespace + key
  if (value === null) memory.delete(key)
  else memory.set(key, value)
  try {
    if (value === null) localStorage.removeItem(prefix + key)
    else localStorage.setItem(prefix + key, JSON.stringify(value))
  } catch { /* React still retains drafts in this tab if browser storage is unavailable. */ }
}

export function chatIdFromHash() {
  const [page, id] = window.location.hash.slice(1).split('/')
  return page === 'chat' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id || '') ? id : null
}

export function submissionWasAccepted(outbox, messages) {
  if (!outbox) return false
  if (outbox.kind === 'message') return messages.some((message) => message.client_message_id === outbox.body.client_message_id)
  if (outbox.kind === 'edit') return messages.some((message) => message.client_message_id === outbox.body.request_id)
  return messages.some((message) => message.turn_id === outbox.turnId && message.attempt > outbox.baseAttempt)
}

export function canAnswerInteraction(latest, outbox, loading) {
  return Boolean(latest?.status === 'succeeded' && !outbox && !loading)
}

export function bindChatState() {
  const scope = workspaceScope()
  return { active: scope.active, read: (key, fallback = null) => readChatState(key, fallback, scope),
    write: (key, value) => writeChatState(key, value, scope) }
}

// The server is authoritative; polling never extends a session's lifetime.
export function captureHasEnded(error) {
  return error?.code === 'conversation_expired' || error?.status === 404
}

// A scheduling hint only. Always re-read the server before clearing a session:
// another tab may have renewed or promoted it, and the local clock may be ahead.
export function captureExpiryDelay(conversation, now = Date.now()) {
  if (!conversation?.is_temporary) return null
  const activity = Date.parse(conversation.last_user_activity_at || conversation.created_at)
  if (!Number.isFinite(activity)) return null
  const remaining = activity + 24 * 60 * 60 * 1000 - now
  return remaining > 0 ? Math.min(remaining, 2147483647) : 60000
}
