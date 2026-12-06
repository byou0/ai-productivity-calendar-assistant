import { bindChatState } from './chat.js'

export function browserSupport() {
  return typeof window !== 'undefined' && window.isSecureContext && 'Notification' in window
}

export function notificationDevice(storage = bindChatState()) {
  let id = storage.read('notifications.device', null)
  if (!id) { id = crypto.randomUUID(); storage.write('notifications.device', id) }
  return id
}

export function showBrowserNotification(record, onOpen, BrowserNotification = globalThis.Notification) {
  const alert = new BrowserNotification(record.title, {
    body: 'A saved reminder is ready. Open Dehaze to review it.', tag: `dehaze:${record.id}`,
    renotify: false,
  })
  alert.onclick = () => { globalThis.window?.focus(); onOpen(record); alert.close() }
  return alert
}
