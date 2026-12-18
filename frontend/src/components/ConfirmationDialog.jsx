import { useEffect, useRef } from 'react'
import { wrapModalFocus } from '../utils/focus'

export default function ConfirmationDialog({ title, message, confirmLabel, onResolve }) {
  const ref = useRef(null)
  useEffect(() => {
    const opener = document.activeElement
    ref.current.showModal()
    return () => { if (opener?.isConnected) opener.focus() }
  }, [])
  return <dialog className="confirmation-dialog" ref={ref} aria-labelledby="replacement-title" onCancel={(event) => { event.preventDefault(); onResolve(false) }} onKeyDown={(event) => wrapModalFocus(event, ref.current)}>
    <h2 id="replacement-title">{title}</h2><p>{message}</p><div className="form-actions"><button className="button secondary" autoFocus onClick={() => onResolve(false)}>Keep current review</button><button className="button primary" onClick={() => onResolve(true)}>{confirmLabel}</button></div>
  </dialog>
}
