import { scheduleLabel, sections } from '../utils/dates'
import { renderChatText, visibleAssumptions } from '../utils/chatPresentation'
import { eventLabel } from '../utils/calendar'

function previewDetails(action) {
  const args = action.arguments || {}
  if (args.item) return `${sections[args.item.section]} · ${scheduleLabel(args.item)}`
  if (args.reminder) return `${scheduleLabel(args.reminder, 'remind')} · ${args.reminder.timezone}`
  if (args.event) return `${args.event.title} · ${args.calendar_id || 'Preferred calendar'}`
  const labels = { title: 'Title', description: 'Description', type: 'Type', section: 'Section', completed: 'Completed', archived: 'Archived', due_date: 'Due date', due_at: 'Due time', due_window_start: 'Window begins', due_window_end: 'Window ends', due_text: 'Timing', remind_date: 'Reminder date', remind_at: 'Reminder time', remind_text: 'Reminder wording', timezone: 'Timezone', status: 'Status' }
  return (args.changes || []).map(({ field, value }) => `${labels[field] || field}: ${value === null ? 'clear' : field === 'section' ? sections[value] : typeof value === 'object' ? value.date_time || value.date : String(value)}`).join('; ')
}

export default function ResponseBlocks({ envelope, onRetry, onControl, onUndo, onEdit, busy = false }) {
  const groups = new Map()
  for (const block of envelope.blocks) {
    if (block.type === 'action_result' && block.resource_kind !== 'calendar_event' && block.controls?.some((control) => control.kind === 'undo')) {
      const source = block.source_turn_id || envelope.turn_id
      groups.set(source, new Set([...(groups.get(source) || []), block.action_id]))
    }
  }
  return <div className="response-blocks">{[...groups].filter(([, ids]) => ids.size > 1).map(([turnId, ids]) => <button key={turnId} className="text-button" disabled={busy || !onUndo} onClick={() => onUndo({ turnId })}>Undo workspace actions ({ids.size})</button>)}{envelope.blocks.map((block, index) => {
    if (block.type === 'text') return <p className="chat-text" key={index}>{renderChatText(block.text)}</p>
    if (block.type === 'error') return <div className="chat-reply-error" role="alert" key={index}><p>{block.message}</p>{block.retryable && onRetry && <button className="button secondary" disabled={busy} onClick={onRetry}>Retry reply</button>}</div>
    if (block.type === 'action_result') {
      const record = block.after
      return <div className="chat-action" key={block.action_id} role="status">
        <strong>{block.summary}</strong><p>{block.undone ? 'Undone' : block.status === 'pending_confirmation' ? 'Awaiting confirmation' : block.status}</p>
        {record && <p>{block.resource_kind === 'calendar_event' ? eventLabel(record) : block.resource_kind === 'item' ? `${sections[record.section]} · ${record.completed_at ? 'Completed' : record.type === 'task' ? 'Open task' : 'Note'}${record.archived_at ? ' · Archived' : ''} · ${scheduleLabel(record)}` : `${scheduleLabel(record, 'remind')} · ${record.timezone || 'Timezone unresolved'} · ${record.status}`}</p>}
        {block.error && <p className="inline-error">{block.error.message}</p>}
        {visibleAssumptions(block.assumptions).map((assumption, position) => <p className="field-hint" key={position}>{assumption.explanation}</p>)}
        {block.controls?.filter((control) => control.kind === 'edit').map((control) => <button key={control.id} className="text-button" disabled={busy || !onEdit} onClick={() => onEdit(block)}>{control.label}</button>)}
        {block.controls?.filter((control) => control.kind === 'undo').map((control) => <button key={control.id} className="text-button" disabled={busy || !onUndo} onClick={() => onUndo({ actionId: block.action_id })}>{control.label || 'Undo'}</button>)}
      </div>
    }
    if (block.type === 'interaction') return <div className="chat-interaction" key={block.interaction_id}><strong>{block.question}</strong>{block.preview.length > 0 && <ul>{block.preview.map((action) => <li key={action.action_id}>{action.operation.replaceAll('_', ' ')}: {action.title || `record ${action.target_id || 'to be created'}`}<p className="field-hint">{previewDetails(action)}</p></li>)}</ul>}{block.status === 'pending' ? <div className="interaction-controls">{block.controls.map((control) => <button type="button" className="button secondary" disabled={busy || !onControl} key={control.id} onClick={() => onControl(block, control)}>{control.label}</button>)}</div> : <p className="field-hint">{block.status}</p>}</div>
    return <p className="field-hint" key={index}>This response needs a newer interface to display.</p>
  })}</div>
}
