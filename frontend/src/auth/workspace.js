// Authentication boundaries fence requests and user-dependent browser state.
const leaveHandlers = new Set()
export function onWorkspaceLeave(handler) { leaveHandlers.add(handler); return () => leaveHandlers.delete(handler) }
let owner = 'sqlite'
let epoch = 0
let controller = new AbortController()
export function workspaceScope() {
  const version = epoch
  const namespace = owner === 'sqlite' ? '' : `user.${encodeURIComponent(owner)}.`
  return { owner, epoch: version, namespace, signal: controller.signal,
    active: () => epoch === version && !controller.signal.aborted }
}
export function changeWorkspace(next) {
  if (next === owner) return
  if (next === 'anonymous') for (const handler of leaveHandlers) handler(workspaceScope())
  const clearRoute = epoch > 0
  controller.abort()
  owner = next; epoch += 1; controller = new AbortController()
  if (clearRoute && typeof window !== 'undefined' && window.location?.hash?.startsWith('#chat/')) {
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}#chat`)
  }
}
export function staleWorkspace() { return new DOMException('The active account changed.', 'AbortError') }
export function assertWorkspace(scope) { if (!scope.active()) throw staleWorkspace() }
