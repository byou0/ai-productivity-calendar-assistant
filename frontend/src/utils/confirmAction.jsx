import { useCallback, useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import ConfirmationDialog from '../components/ConfirmationDialog'
import { workspaceScope } from '../auth/workspace'

// One scoped decision at a time. Repeated clicks never queue destructive actions.
let pending = false
export function requestConfirmation(message, { signal } = {}) {
  const workspace = workspaceScope()
  if (pending || signal?.aborted || !workspace.active()) return Promise.resolve(false)
  pending = true
  return new Promise((resolve) => {
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    let finished = false
    const finish = (approved) => {
      if (finished) return
      finished = true
      signal?.removeEventListener('abort', cancel)
      workspace.signal.removeEventListener('abort', cancel)
      window.removeEventListener('hashchange', cancel)
      window.removeEventListener('popstate', cancel)
      // A component may cancel from its own React cleanup; tear down this
      // independent dialog root after that cleanup has finished.
      queueMicrotask(() => {
        root.unmount(); host.remove(); pending = false
        resolve(Boolean(approved && workspace.active() && !signal?.aborted))
      })
    }
    const cancel = () => finish(false)
    signal?.addEventListener('abort', cancel, { once: true })
    workspace.signal.addEventListener('abort', cancel, { once: true })
    window.addEventListener('hashchange', cancel, { once: true })
    window.addEventListener('popstate', cancel, { once: true })
    const destructive = /delete|disconnect/i.test(message)
    const retainedRequest = message.includes('resume with the same request key')
    root.render(<ConfirmationDialog title={retainedRequest ? 'Close unfinished request?' : destructive ? 'Confirm removal' : 'Leave unsaved work?'} message={message}
      confirmLabel={retainedRequest ? 'Close for now' : destructive ? /disconnect/i.test(message) ? 'Disconnect' : 'Delete permanently' : /clear|replace/i.test(message) ? 'Clear and continue' : 'Discard and continue'}
      cancelLabel="Cancel" destructive={destructive} onResolve={finish} />)
  })
}

export function useConfirmation() {
  const lifecycle = useRef(null)
  useEffect(() => {
    const controller = new AbortController()
    lifecycle.current = controller
    return () => controller.abort()
  }, [])
  return useCallback((message) => requestConfirmation(message, { signal: lifecycle.current?.signal }), [])
}
