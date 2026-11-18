const prefix = 'dehaze.chat.'
const memory = new Map()

export function readChatState(key, fallback = null) {
  try { return JSON.parse(localStorage.getItem(prefix + key)) ?? memory.get(key) ?? fallback }
  catch { return memory.get(key) ?? fallback }
}

export function writeChatState(key, value) {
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
  return messages.some((message) => message.turn_id === outbox.turnId && message.attempt > outbox.baseAttempt)
}
