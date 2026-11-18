import { scheduleLabel, sections } from '../utils/dates'
import { renderChatText, visibleAssumptions } from '../utils/chatPresentation'

function previewDetails(action) {
  const args = action.arguments || {}
  if (args.item) return `${sections[args.item.section]} · ${scheduleLabel(args.item)}`
  if (args.reminder) return `${scheduleLabel(args.reminder, 'remind')} · ${args.reminder.timezone}`
  const labels = { title: 'Title', description: 'Description', type: 'Type', section: 'Section', completed: 'Completed', archived: 'Archived', due_date: 'Due date', due_at: 'Due time', due_window_start: 'Window begins', due_window_end: 'Window ends', due_text: 'Timing', remind_date: 'Reminder date', remind_at: 'Reminder time', remind_text: 'Reminder wording', timezone: 'Timezone', status: 'Status' }
  return (args.changes || []).map(({ field, value }) => `${labels[field] || field}: ${value === null ? 'clear' : field === 'section' ? sections[value] : String(value)}`).join('; ')
}

export default function ResponseBlocks({ envelope, onRetry, onControl, busy = false }) {
  return <div className="response-blocks">{envelope.blocks.map((block, index) => {
    if (block.type === 'text') return <p className="chat-text" key={index}>{renderChatText(block.text)}</p>
    if (block.type === 'error') return <div className="chat-reply-error" role="alert" key={index}><p>{block.message}</p>{block.retryable && onRetry && <button className="button secondary" disabled={busy} onClick={onRetry}>Retry reply</button>}</div>
    if (block.type === 'action_result') {
      const record = block.after
      return <div className="chat-action" key={block.action_id} role="status"><strong>{block.summary}</strong><p>{block.status === 'pending_confirmation' ? 'Awaiting confirmation' : block.status}</p>{record && <p>{block.resource_kind === 'item' ? `${sections[record.section]} · ${record.completed_at ? 'Completed' : record.type === 'task' ? 'Open task' : 'Note'}${record.archived_at ? ' · Archived' : ''} · ${scheduleLabel(record)}` : `${scheduleLabel(record, 'remind')} · ${record.timezone || 'Timezone unresolved'} · ${record.status}`}</p>}{block.error && <p className="inline-error">{block.error.message}</p>}{visibleAssumptions(block.assumptions).map((assumption, position) => <p className="field-hint" key={position}>{assumption.explanation}</p>)}</div>
    }
    if (block.type === 'interaction') return <div className="chat-interaction" key={block.interaction_id}><strong>{block.question}</strong>{block.preview.length > 0 && <ul>{block.preview.map((action) => <li key={action.action_id}>{action.operation.replaceAll('_', ' ')}: {action.title || `record ${action.target_id || 'to be created'}`}<p className="field-hint">{previewDetails(action)}</p></li>)}</ul>}{block.status === 'pending' ? <><div className="interaction-controls">{block.controls.map((control) => <button type="button" className="button secondary" disabled={busy || !onControl} key={control.id} onClick={() => onControl(block, control)}>{control.label}</button>)}</div><p className="field-hint">You can also reply in the message box.</p></> : <p className="field-hint">{block.status}</p>}</div>
    return <p className="field-hint" key={index}>This response needs a newer interface to display.</p>
  })}</div>
}
