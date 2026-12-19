import { useState } from 'react'
import Icon from './Icon'
import { occurrenceDeadline } from '../utils/dailyBrief'
import { deadlineState } from '../utils/items'
import { scheduleLabel, sections } from '../utils/dates'
import { recurrenceLabel } from '../utils/recurrence'
import { PriorityBadge } from './PriorityField'
import ClearedRecurringTask from './ClearedRecurringTask'

export function ItemRow({ item, onSelect, onToggle, busy, showSection = false, onProcess, onDiscuss, selected, onSelection, onRestore, onDelete }) {
  const effective = occurrenceDeadline(item)
  const due = scheduleLabel(effective)
  const urgency = deadlineState(effective)
  return <div aria-busy={busy || undefined} className={`item-row ${item.completed_at ? 'is-complete' : ''}`}>
    {onSelection ? <label className="archive-selection"><input type="checkbox" aria-label={`Select ${item.title}`} checked={selected} disabled={busy} onChange={(event) => onSelection(event.target.checked)} /></label> : item.type === 'task' ? <button className={`task-check ${item.completed_at ? 'checked' : ''}`} disabled={busy} aria-busy={busy || undefined} onClick={(event) => { if (!item.recurrence || event.detail <= 1) onToggle(item) }} onKeyDown={(event) => { if (item.recurrence && event.repeat && ['Enter', ' '].includes(event.key)) event.preventDefault() }} aria-label={`${item.completed_at ? 'Reopen' : 'Complete'} ${item.title}`} title={item.recurrence?.schedule ? 'Complete the outstanding or next scheduled occurrence' : undefined} aria-pressed={Boolean(item.completed_at)}>{busy ? <span className="pending-ring" aria-hidden="true" /> : item.completed_at && <Icon name="check" size={13} />}</button> : <span className="note-mark"><Icon name="note" size={17} /></span>}
    <button className="item-body" disabled={busy} onClick={() => onSelect(item)}><span className="item-title">{item.title}{item.type === 'task' && <PriorityBadge priority={item.priority} />}</span>{item.description && <span className="item-description">{item.description}</span>}<span className="item-meta">{due && <span className={urgency ? `deadline-badge ${urgency.toLowerCase()}` : ''}><Icon name="clock" size={12} />{urgency && `${urgency}: `}{due}</span>}{showSection && <span className="section-tag">{sections[item.section]}</span>}{item.type === 'note' && <span>Note</span>}</span></button>
    {item.recurrence?.schedule && <small className="recurrence-status">Repeats · {recurrenceLabel(item.recurrence)}</small>}
    {onRestore && <div className="archive-actions"><button className="button secondary" disabled={busy} onClick={onRestore} aria-label={`Restore ${item.title}`}>Restore</button><button className="button secondary danger" disabled={busy} onClick={onDelete} aria-label={`Permanently delete ${item.title}`}>Delete</button></div>}
    {item.section === 'inbox' && onProcess && <div className="inbox-actions">
      {item.type !== 'task' && <button className="text-button" disabled={busy} onClick={() => onProcess(item, 'task')}>Make task</button>}
      <button className="text-button" disabled={busy} onClick={() => onProcess(item, 'note')}>Keep as note</button>
      <button className="text-button" disabled={busy} onClick={() => onDiscuss(item)}>Discuss with AI</button>
    </div>}
    <button className="item-open" disabled={busy} onClick={() => onSelect(item)} aria-label={`Open ${item.title}`}><Icon name="arrow" size={15} /></button>
  </div>
}


export default function ItemList({ title, subtitle, tone = 'neutral', icon = 'tasks', items, onSelect, onToggle, busyIds, onViewAll, preview = false, emptyText = 'Nothing here yet.', showSection = false, onProcess, onDiscuss, onReopenOccurrence, onEmptyAction, emptyActionLabel }) {
  const [expanded, setExpanded] = useState(false)
  const shown = preview && !expanded ? items.slice(0, 4) : items
  return <section className={`section-box tone-${tone} ${expanded ? 'expanded' : ''}`}>
    <header className="section-heading"><span className="section-icon"><Icon name={icon} size={19} /></span><div><h2>{title}<span className="section-count">{items.length}</span></h2><p>{subtitle}</p></div>{preview && items.length > 4 && <button className="icon-button" onClick={() => setExpanded(!expanded)} aria-expanded={expanded} aria-label={`${expanded ? 'Collapse' : 'Expand'} ${title}`}><Icon name={expanded ? 'close' : 'expand'} size={16} /></button>}</header>
    <div className="section-items">{shown.length ? shown.map((item) => item.entry_kind === 'recurring_task' ? <ClearedRecurringTask key={item.id} item={item} onSelect={onSelect} onReopenOccurrence={onReopenOccurrence} busy={busyIds.has(item.parent_item_id)} /> : <ItemRow key={item.id} item={item} onSelect={onSelect} onToggle={onToggle} busy={busyIds.has(item.id)} showSection={showSection} onProcess={onProcess} onDiscuss={onDiscuss} />) : <div className="empty-section"><span className="empty-line" />{emptyText}{onEmptyAction && <button className="button secondary" onClick={onEmptyAction}>{emptyActionLabel}</button>}</div>}</div>
    {(onViewAll || (preview && items.length > 4)) && <footer className="section-footer">{preview && items.length > 4 && <button className="text-button" onClick={() => setExpanded(!expanded)}>{expanded ? 'Show less' : `Show ${items.length - 4} more`}</button>}{onViewAll && <button className="text-button view-all" onClick={onViewAll}>View all<Icon name="arrow" size={14} /></button>}</footer>}
  </section>
}
