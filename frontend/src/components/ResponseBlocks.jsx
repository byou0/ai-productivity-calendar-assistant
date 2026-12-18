import { scheduleLabel, sections } from '../utils/dates'
import { renderChatText, visibleAssumptions, interactionStatusLabel } from '../utils/chatPresentation'
import Icon from './Icon'
import { eventLabel } from '../utils/calendar'
import { recurrenceLabel } from '../utils/recurrence'
import { useState } from 'react'
import ReminderChoice from './ReminderChoice'
import { readChatState, writeChatState } from '../utils/chat'
import { confirmationReview, confirmationEventTime, calendarReview, actionLabel } from '../utils/confirmation'

function previewDetails(action) {
  const args = action.arguments || {}
  const calendar = calendarReview(action)
  if (calendar) return <><span>Calendar: {calendar.destination}</span>{calendar.before && <span className="review-time"><b>Before</b> {confirmationEventTime(calendar.before) || eventLabel(calendar.before)}</span>}{calendar.after && action.operation !== 'delete_calendar_event' && <span className="review-time"><b>{calendar.before ? 'After' : 'When'}</b> {confirmationEventTime(calendar.after) || eventLabel(calendar.after)}</span>}{calendar.changes.map(([field, value]) => <span className="review-time" key={field}>{field[0].toUpperCase() + field.slice(1)}: {calendar.before?.[field] || 'None'} {'\u2192'} {value == null ? 'Clear' : String(value)}</span>)}</>
  const schedule = args.routine?.schedule || args.item?.recurrence_schedule
  const cadence = schedule ? [schedule.frequency === 'monthly' ? `Monthly on day ${schedule.day_of_month}` : schedule.frequency === 'weekdays' ? schedule.weekdays.map((day) => ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][day]).join(', ') : schedule.frequency, `starting ${schedule.start_date}`, schedule.scheduled_time, schedule.timezone].filter(Boolean).join(' · ') : ''
  if (args.item) return [sections[args.item.section] || 'Thought Inbox', cadence || scheduleLabel(args.item)].filter(Boolean).join(' · ')
  if (args.routine) return cadence || 'Passive activity tracking'
  if (args.reminder) return `${scheduleLabel(args.reminder, 'remind')} · ${args.reminder.timezone}`
  if (args.event) return [confirmationEventTime(args.event) || eventLabel(args.event), `Calendar: ${args.calendar_id || 'Preferred calendar'}`, args.event.location && `Location: ${args.event.location}`, args.event.description].filter(Boolean).join(' · ')
  const labels = { title: 'Title', description: 'Description', type: 'Type', section: 'Section', completed: 'Completed', archived: 'Archived', due_date: 'Due date', due_at: 'Due time', due_window_start: 'Window begins', due_window_end: 'Window ends', due_text: 'Timing', remind_date: 'Reminder date', remind_at: 'Reminder time', remind_text: 'Reminder wording', timezone: 'Timezone', status: 'Status' }
  return [args.calendar_id && `Calendar: ${args.calendar_id}`, args._before && (confirmationEventTime(args._before) || eventLabel(args._before)), ...(args.changes || []).map(({ field, value }) => `${labels[field] || field}: ${value === null ? 'clear' : field === 'section' ? sections[value] : typeof value === 'object' ? value.date_time || value.date : String(value)}`)].filter(Boolean).join('; ')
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
    {actionLabel(action.operation)}: {action.title || `record ${action.target_id || 'to be created'}`}
    <p className="field-hint">{previewDetails(action)}</p>
    {Boolean(action.possible_duplicates?.length) && <p className="field-hint">A similarly titled record already exists. Review before including this item.</p>}
  </li>)}</ul>
}

function interactionControls(block, onControl, busy, selection, selectedControl, reminders = [], creations = [], review = null) {
  return block.controls.length > 0 && <div className="interaction-controls">{block.controls.map((control) => {
    const chosen = selection && selectedControl.controlId === control.id
    return <button type="button" className={`button ${control.kind === 'confirm' ? 'primary' : 'secondary'} suggestion-button`} aria-pressed={Boolean(chosen)}
      disabled={busy || !onControl || selection || control.kind === 'confirm' && review && !review.valid} key={control.id}
      onClick={() => onControl(block, control, control.kind === 'confirm' ? reminders : [], control.kind === 'confirm' ? creations : [])}>
      <span>{control.kind === 'confirm' && review && !block.known_intent?.includes('overlap') ? review.label : control.label}</span>{chosen && <><Icon name="check" size={14} /><span className="suggestion-feedback" role="status">{busy ? 'Sending...' : 'Selected'}</span></>}
    </button>
  })}</div>
}

function ReminderConfirmation({ block, onControl, busy, selection, selectedControl, compactCreationReview }) {
  const [choices, setChoices] = useState(() => readChatState(`notification.choices.${block.interaction_id}`, {}))
  const [creations, setCreations] = useState(() => readChatState(`creation.choices.${block.interaction_id}`, {}))
  const review = confirmationReview(block.preview, creations, compactCreationReview)
  const creationPayload = review.choices
  const offers = review.selected.filter((action) => action.reminder_offer)
  const payload = offers.filter((action) => (choices[action.action_id] || action.reminder_offer).enabled).map((action) => {
    const value = choices[action.action_id] || action.reminder_offer
    return { action_id: action.action_id, enabled: value.enabled, offset_minutes: value.offset_minutes, date_hour: value.date_hour, timezone: value.timezone }
  })
  function changeCreation(id, fields) {
    const next = { ...creations, [id]: { ...creations[id], ...fields } }
    setCreations(next); writeChatState(`creation.choices.${block.interaction_id}`, next)
  }
  return <><strong>{review.selected.length ? `${review.label}?` : 'Select at least one item to save.'}</strong><div className="review-rows">{review.rows.map((action) => <fieldset className="review-row plain-fieldset" data-excluded={!action.included || undefined} key={action.action_id} disabled={busy || Boolean(selection)}>
    <div className="review-row-heading">{action.creation_batch && !compactCreationReview && <input type="checkbox" aria-label={`Include ${action.title}`} checked={action.included} onChange={(event) => changeCreation(action.action_id, { included: event.target.checked })} />}<strong>{action.title || 'Untitled item'}</strong><span>{action.included ? actionLabel(action.operation) : 'Excluded — select to include again'}</span></div>
    <div className="field-hint">{previewDetails(action)}</div>
    {action.operation === 'update_calendar_event' && <p className="field-hint">To change these details, cancel and ask for a revised proposal. Update event approves only this preview.</p>}
    {Boolean(action.possible_duplicates?.length) && <p className="field-hint">A similarly titled record already exists. Review before including this item.</p>}
    {action.creation_batch && !compactCreationReview && action.operation !== 'create_reminder' && <details><summary>Edit title</summary><label>Title<input maxLength={500} value={creations[action.action_id]?.title ?? action.title ?? ''} onChange={(event) => changeCreation(action.action_id, { title: event.target.value })} /></label></details>}
  </fieldset>)}</div>{offers.map((action) => <ReminderChoice key={action.action_id}
    label={`Add an app reminder for ${action.title || 'this action'}`} disabled={busy || Boolean(selection)}
    dateOnly={!action.arguments?.item?.due_at && !action.arguments?.event?.start?.date_time && !(action.arguments?.routine?.schedule || action.arguments?.item?.recurrence_schedule)?.scheduled_time}
    value={choices[action.action_id] || action.reminder_offer} onChange={(value) => {
      const next = { ...choices, [action.action_id]: value }
      setChoices(next); writeChatState(`notification.choices.${block.interaction_id}`, next)
    }} />)}{interactionControls(block, onControl, busy, selection, selectedControl, payload, creationPayload, review)}</>
}

export default function ResponseBlocks({ envelope, onRetry, onControl, onUndo, onEdit, busy = false, selectedControl, compactCreationReview = false }) {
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
  return <div className="response-blocks">{[...groups].filter(([, ids]) => ids.size > 1).map(([turnId, ids]) => <button key={turnId} className="button secondary" disabled={busy || !onUndo} onClick={() => onUndo({ turnId })}>Undo workspace actions ({ids.size})</button>)}{envelope.blocks.map((block, index) => {
    if (block.type === 'text') return clarificationQuestions.has(plainQuestion(block.text)) ? null : <p className="chat-text" key={index}>{renderChatText(block.text)}</p>
    if (block.type === 'error') return <div className="chat-reply-error" role="alert" key={index}><p>{block.message}</p>{block.retryable && onRetry && <button className="button secondary" disabled={busy} onClick={onRetry}>Retry reply</button>}</div>
    if (block.type === 'action_result') {
      if (block.status === 'pending_confirmation' && previewed.has(block.action_id)) return null
      const status = block.undone ? 'Undone' : block.outcome === 'uncertain' ? 'Uncertain — checking required' : block.outcome === 'skipped' ? 'Skipped' : { succeeded: 'Saved', failed: 'Failed', pending_confirmation: 'Awaiting approval', processing: 'In progress', cancelled: 'Cancelled' }[block.status] || block.status
      const details = actionDetails(block)
      return <div className="chat-action" data-state={block.undone ? 'undone' : block.status} key={block.action_id} role={block.status === 'failed' ? 'alert' : 'status'}>
        <div className="chat-action-heading"><strong>{block.summary}</strong><span className="action-status">{status}</span></div>
        {details && <p className="chat-action-details">{details}</p>}
        {block.error && <p className="inline-error">{block.error.message}</p>}
        {!block.undone && block.notification && <p className="field-hint">{block.notification.status === 'saved' ? 'App reminder saved. Manage it in Notifications.' : block.notification.message}</p>}
        {visibleAssumptions(block.assumptions).map((assumption, position) => <p className="field-hint" key={position}>{assumption.explanation}</p>)}
        {Boolean(block.controls?.length) && <div className="action-controls">
          {block.controls.filter((control) => control.kind === 'edit').map((control) => <button key={control.id} className="button secondary" disabled={busy || !onEdit} onClick={() => onEdit(block)}>{block.resource_kind === 'item' ? block.after?.type === 'task' ? 'Open task' : 'Open note' : control.label}</button>)}
          {block.controls.filter((control) => control.kind === 'undo').map((control) => <button key={control.id} className="button secondary" disabled={busy || !onUndo} onClick={() => onUndo({ actionId: block.action_id })}>{control.label || 'Undo'}</button>)}
        </div>}
      </div>
    }
    if (block.type === 'interaction') {
      const clarification = block.kind !== 'confirmation'
      const pending = block.status === 'pending'
      if (!pending && !clarification) return <details className="chat-interaction-history" key={block.interaction_id}>
        <summary>{interactionStatusLabel(block, envelope.blocks)}</summary>
        <div><p>{block.question}</p>{interactionPreview(block)}</div>
      </details>
      const selection = selectedControl?.interactionId === block.interaction_id
      return <div className={clarification ? 'chat-clarification' : 'chat-interaction'} key={block.interaction_id} data-state={block.status} aria-busy={Boolean(pending && selection && busy)}>
        {!clarification && !block.preview?.length && <strong>{block.question}</strong>}{clarification && <p className="chat-text">{renderChatText(block.question)}</p>}
        {pending && Boolean(block.invalid_items?.length) && <div className="inline-error" role="status"><p>{block.invalid_items.length} rejected item(s) are excluded from this confirmation. Confirm saves only the valid items; cancel to correct the rejected items.</p><ul>{block.invalid_items.map((item, index) => <li key={`${item.action_key || item.index}-${index}`}><strong>{item.title}</strong>{item.errors.map((error, position) => <p className="field-hint" key={position}>{error.path?.length ? `${error.path.join('.')}: ` : ''}{error.reason}</p>)}</li>)}</ul></div>}
        {!pending && clarification && block.preview?.length ? <details className="chat-interaction-history"><summary>Original context</summary>{interactionPreview(block)}</details> : pending && clarification && interactionPreview(block)}
          {pending && (Boolean(block.preview?.length) && !clarification
          ? <ReminderConfirmation block={block} onControl={onControl} busy={busy} selection={selection} selectedControl={selectedControl} compactCreationReview={compactCreationReview} />
          : interactionControls(block, onControl, busy, selection, selectedControl))}
        {clarification && !pending && block.status !== 'resolved' && <p className="field-hint">{interactionStatusLabel(block)}</p>}
      </div>
    }
    return <p className="field-hint" key={index}>This response needs a newer interface to display.</p>
  })}</div>
}
