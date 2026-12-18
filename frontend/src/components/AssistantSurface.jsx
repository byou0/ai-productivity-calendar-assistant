import { useEffect, useRef, useState } from 'react'
import { wrapModalFocus } from '../utils/focus'

export default function AssistantSurface({ active, full, forceModal = false, onClose, onExpand, onReturn, children, label = 'Ask Dehaze', description = 'Shared with your AI Chat history.', className = '' }) {
  const dialog = useRef(null)
  const [narrow, setNarrow] = useState(() => window.matchMedia('(max-width: 1100px)').matches)
  const opener = useRef(null)
  const previouslyActive = useRef(false)
  useEffect(() => {
    const query = window.matchMedia('(max-width: 1100px)')
    const change = () => setNarrow(query.matches)
    query.addEventListener('change', change)
    return () => query.removeEventListener('change', change)
  }, [])
  useEffect(() => {
    const node = dialog.current
    if (active && !previouslyActive.current) opener.current = document.activeElement
    previouslyActive.current = active
    if (node.open) node.close()
    if (active) {
      if (!full && (narrow || forceModal)) node.showModal()
      else node.show()
    } else {
      const target = opener.current?.isConnected && opener.current.tagName !== 'BODY' ? opener.current : document.getElementById('workspace-title')
      target?.focus()
    }
  }, [active, full, narrow, forceModal])
  return <dialog ref={dialog} role={full ? 'region' : narrow || forceModal ? 'dialog' : 'complementary'} className={`assistant-surface ${full ? 'assistant-full' : 'assistant-panel'} ${className}`} aria-label={full ? 'AI Chat workspace' : 'Contextual assistant'} onCancel={(event) => { event.preventDefault(); onClose() }} onKeyDown={(event) => { if (!full && (narrow || forceModal)) wrapModalFocus(event, dialog.current) }}>
    {!full && <header className="assistant-heading"><div><h2>{label}</h2><p>{description}</p></div>{onExpand && <button className="button secondary" onClick={onExpand}>Expand</button>}<button className="button secondary" onClick={onClose}>Close</button></header>}
    {full && onReturn && <div className="assistant-return"><button className="button secondary" onClick={onReturn}>Return to workspace</button></div>}
    {children}
  </dialog>
}
