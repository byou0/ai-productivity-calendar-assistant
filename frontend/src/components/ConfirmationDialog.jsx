import { useEffect, useId, useRef } from 'react'
import { wrapModalFocus } from '../utils/focus'

export default function ConfirmationDialog({ title, message, confirmLabel, cancelLabel = 'Keep current review', destructive = false, onResolve }) {
  const ref = useRef(null)
  const titleId = useId(), messageId = useId()
  useEffect(() => {
    const opener = document.activeElement
    const node = ref.current
    if (!node.open) node.showModal()
    return () => { node.close(); if (opener?.isConnected) opener.focus() }
  }, [])
  return <dialog className="confirmation-dialog" ref={ref} aria-labelledby={titleId} aria-describedby={messageId} onCancel={(event) => { event.preventDefault(); onResolve(false) }} onKeyDown={(event) => { if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); onResolve(false) } else wrapModalFocus(event, ref.current) }}>
    <h2 id={titleId}>{title}</h2><p id={messageId}>{message}</p><div className="form-actions"><button type="button" className="button secondary" autoFocus onClick={() => onResolve(false)}>{cancelLabel}</button><button type="button" className={`button ${destructive ? 'destructive' : 'primary'}`} onClick={() => onResolve(true)}>{confirmLabel}</button></div>
  </dialog>
}
