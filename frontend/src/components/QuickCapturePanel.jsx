import { features } from '../auth/config.js'
import { useEffect, useState } from 'react'
import ChatPage from './ChatPage'
import QuickCapture from './QuickCapture'
import ScreenshotImport from './ScreenshotImport'
import Icon from './Icon'
import { bindChatState } from '../utils/chat'

export default function QuickCapturePanel({ active, onCreate, disabled, onDataChanged, onEditResource, onOpenItem, onAsk, defaultPlacement = 'automatic' }) {
  const [chatStorage] = useState(bindChatState)
  const { read: readChatState, write: writeChatState } = chatStorage
  const [manual, setManual] = useState(() => readChatState('manual.mode', false))
  const [screenshot, setScreenshot] = useState(false)
  const [open, setOpen] = useState(true)
  useEffect(() => {
    const focus = () => {
      setOpen(true)
      requestAnimationFrame(() => { const input = document.getElementById(manual ? 'quick-capture' : 'quick-capture-message'); input?.scrollIntoView({ block: 'center' }); input?.focus() })
    }
    window.addEventListener('dehaze:focus-capture', focus)
    return () => window.removeEventListener('dehaze:focus-capture', focus)
  }, [manual])
  return <section id="quick-capture-panel" className="quick-capture-panel" hidden={!active} aria-label="Quick Capture">
    <header className="quick-capture-panel-header"><h2>Quick Capture</h2>
      <div><button type="button" className="button secondary" disabled={!features.ocr} aria-label={!features.ocr ? 'Screenshot import unavailable in PostgreSQL mode' : undefined} title={!features.ocr ? 'Screenshot import is unavailable in PostgreSQL mode.' : undefined} aria-expanded={screenshot} aria-controls="screenshot-import-panel" onClick={() => { setScreenshot((value) => !value); setOpen(true) }}>{screenshot ? 'Hide screenshot import' : 'Import screenshot'}</button><label className="checkbox-label"><input type="checkbox" checked={manual} onChange={(event) => { setManual(event.target.checked); writeChatState('manual.mode', event.target.checked) }} />Manual</label>
        <button className="icon-button" type="button" aria-expanded={open} aria-controls="quick-capture-content" aria-label={open ? 'Collapse Quick Capture' : 'Expand Quick Capture'} onClick={() => setOpen((value) => !value)}><Icon name={open ? 'close' : 'plus'} size={15} /></button>
      </div>
    </header>
    <div id="quick-capture-content" className="capture-disclosure" data-open={open || undefined} inert={!open || !active} aria-hidden={!open || !active}><div className="capture-disclosure-inner">
      <div hidden={manual}><ChatPage active={active && open && !manual} compact retainWhenInactive onDataChanged={onDataChanged} onEditResource={onEditResource} /></div>
      <div hidden={!manual}><QuickCapture embedded defaultPlacement={defaultPlacement} onOpen={onOpenItem} onCreate={onCreate} disabled={disabled} /></div>
      {features.ocr && <div id="screenshot-import-panel" hidden={!screenshot}><ScreenshotImport onAsk={onAsk} onDataChanged={onDataChanged} onEditResource={onEditResource} /></div>}
    </div></div>
  </section>
}
