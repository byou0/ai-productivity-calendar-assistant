import { scheduleLabel, sections } from '../utils/dates'
import { renderChatText, visibleAssumptions, interactionStatusLabel } from '../utils/chatPresentation'
import Icon from './Icon'
import { eventLabel } from '../utils/calendar'
import { recurrenceLabel } from '../utils/recurrence'

function previewDetails(action) {
  const args = action.arguments || {}
  if (args.item) return `${sections[args.item.section]} · ${scheduleLabel(args.item)}`
  if (args.reminder) return `${scheduleLabel(args.reminder, 'remind')} · ${args.reminder.timezone}`
  if (args.event) return `${args.event.title} · ${args.calendar_id || 'Preferred calendar'}`
  const labels = { title: 'Title', description: 'Description', type: 'Type', section: 'Section', completed: 'Completed', archived: 'Archived', due_date: 'Due date', due_at: 'Due time', due_window_start: 'Window begins', due_window_end: 'Window ends', due_text: 'Timing', remind_date: 'Reminder date', remind_at: 'Reminder time', remind_text: 'Reminder wording', timezone: 'Timezone', status: 'Status' }
  return (args.changes || []).map(({ field, value }) => `${labels[field] || field}: ${value === null ? 'clear' : field === 'section' ? sections[value] : typeof value === 'object' ? value.date_time || value.date : String(value)}`).join('; ')
}

const joinDetails = (values) => values.filter(Boolean).join(' · ')

function actionDetails(block) {
  const record = block.after || block.before
  if (!record) return ''
  if (block.resource_kind === 'calendar_event') return joinDetails([eventLabel(record), record.location])
  if (block.resource_kind === 'routine') return joinDetails([record.schedule ? 'Scheduled routine' : 'Passive routine', recurrenceLabel(record)])
  if (record.recurrence) return joinDetails(['Repeating task', recurrenceLabel(record.recurrence)])
  if (block.resource_kind === 'reminder') return joinDetails([scheduleLabel(record, 'remind'), record.timezone, record.status])
  return joinDetails([sections[record.section], record.completed_at ? 'Completed task' : record.type === 'task' ? 'Task' : 'Note',
    record.archived_at && 'Archived', scheduleLabel(record)])
}

function interactionPreview(block) {
  return Boolean(block.preview?.length) && <ul>{block.preview.map((action) => <li key={action.action_id}>
    {action.operation.replaceAll('_', ' ')}: {action.title || `record ${action.target_id || 'to be created'}`}
    <p className="field-hint">{previewDetails(action)}</p>
  </li>)}</ul>
}

export default function ResponseBlocks({ envelope, onRetry, onControl, onUndo, onEdit, busy = false, selectedControl }) {
  const groups = new Map()
  const plainQuestion = (text) => text.replaceAll('**', '').trim()
  const clarificationQuestions = new Set(envelope.blocks
    .filter((block) => block.type === 'interaction' && block.kind !== 'confirmation')
    .map((block) => plainQuestion(block.question)))
  const previewed = new Set(envelope.blocks.filter((block) => block.type === 'interaction' && block.status === 'pending')
    .flatMap((block) => (block.preview || []).map((action) => action.action_id)))
  for (const block of envelope.blocks) {
    if (block.type === 'action_result' && !block.undone && block.resource_kind !== 'calendar_event' && block.controls?.some((control) => control.kind === 'undo')) {
      const source = block.source_turn_id || envelope.turn_id
      groups.set(source, new Set([...(groups.get(source) || []), block.action_id]))
    }
  }
  return <div className="response-blocks">{[...groups].filter(([, ids]) => ids.size > 1).map(([turnId, ids]) => <button key={turnId} className="text-button" disabled={busy || !onUndo} onClick={() => onUndo({ turnId })}>Undo workspace actions ({ids.size})</button>)}{envelope.blocks.map((block, index) => {
    if (block.type === 'text') return clarificationQuestions.has(plainQuestion(block.text)) ? null : <p className="chat-text" key={index}>{renderChatText(block.text)}</p>
    if (block.type === 'error') return <div className="chat-reply-error" role="alert" key={index}><p>{block.message}</p>{block.retryable && onRetry && <button className="button secondary" disabled={busy} onClick={onRetry}>Retry reply</button>}</div>
    if (block.type === 'action_result') {
      if (block.status === 'pending_confirmation' && previewed.has(block.action_id)) return null
      const status = block.undone ? 'Undone' : { succeeded: 'Saved', failed: 'Failed', pending_confirmation: 'Awaiting confirmation', processing: 'In progress', cancelled: 'Cancelled' }[block.status] || block.status
      const details = actionDetails(block)
      return <div className="chat-action" data-state={block.undone ? 'undone' : block.status} key={block.action_id} role={block.status === 'failed' ? 'alert' : 'status'}>
        <div className="chat-action-heading"><strong>{block.summary}</strong><span className="action-status">{status}</span></div>
        {details && <p className="chat-action-details">{details}</p>}
        {block.error && <p className="inline-error">{block.error.message}</p>}
        {visibleAssumptions(block.assumptions).map((assumption, position) => <p className="field-hint" key={position}>{assumption.explanation}</p>)}
        {Boolean(block.controls?.length) && <div className="action-controls">
          {block.controls.filter((control) => control.kind === 'edit').map((control) => <button key={control.id} className="text-button" disabled={busy || !onEdit} onClick={() => onEdit(block)}>{control.label}</button>)}
          {block.controls.filter((control) => control.kind === 'undo').map((control) => <button key={control.id} className="text-button" disabled={busy || !onUndo} onClick={() => onUndo({ actionId: block.action_id })}>{control.label || 'Undo'}</button>)}
        </div>}
      </div>
    }
    if (block.type === 'interaction') {
      const clarification = block.kind !== 'confirmation'
      const pending = block.status === 'pending'
      if (!pending && !clarification) return <details className="chat-interaction-history" key={block.interaction_id}>
        <summary>{interactionStatusLabel(block)}</summary>
        <div><p>{block.question}</p>{interactionPreview(block)}</div>
      </details>
      const selection = selectedControl?.interactionId === block.interaction_id
      return <div className={clarification ? 'chat-clarification' : 'chat-interaction'} key={block.interaction_id} data-state={block.status} aria-busy={Boolean(pending && selection && busy)}>
        {clarification ? <p className="chat-text">{renderChatText(block.question)}</p> : <strong>{block.question}</strong>}
        {!pending && clarification && block.preview?.length ? <details className="chat-interaction-history"><summary>Original context</summary>{interactionPreview(block)}</details> : pending && interactionPreview(block)}
        {pending && block.controls.length > 0 && <div className="interaction-controls">{block.controls.map((control) => {
          const chosen = selection && selectedControl.controlId === control.id
          return <button type="button" className="button secondary suggestion-button" aria-pressed={Boolean(chosen)} disabled={busy || !onControl || selection} key={control.id} onClick={() => onControl(block, control)}>
            <span>{control.label}</span>{chosen && <><Icon name="check" size={14} /><span className="suggestion-feedback" role="status">{busy ? 'Sending…' : 'Selected'}</span></>}
          </button>
        })}</div>}
        {clarification && !pending && block.status !== 'resolved' && <p className="field-hint">{interactionStatusLabel(block)}</p>}
      </div>
    }
    return <p className="field-hint" key={index}>This response needs a newer interface to display.</p>
  })}</div>
}
