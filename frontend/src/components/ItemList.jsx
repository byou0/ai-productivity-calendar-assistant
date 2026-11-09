import { useState } from 'react'
import Icon from './Icon'
import { scheduleLabel, sections } from '../utils/dates'

export function ItemRow({ item, onSelect, onToggle, busy, showSection = false }) {
  const due = scheduleLabel(item)
  return <div className={`item-row ${item.completed_at ? 'is-complete' : ''}`}>
    {item.type === 'task' ? <button className={`task-check ${item.completed_at ? 'checked' : ''}`} disabled={busy} onClick={() => onToggle(item)} aria-label={`${item.completed_at ? 'Reopen' : 'Complete'} ${item.title}`} aria-pressed={Boolean(item.completed_at)}>{item.completed_at && <Icon name="check" size={13} />}</button> : <span className="note-mark"><Icon name="note" size={17} /></span>}
    <button className="item-body" disabled={busy} onClick={() => onSelect(item)}><span className="item-title">{item.title}</span>{item.description && <span className="item-description">{item.description}</span>}<span className="item-meta">{due && <span><Icon name="clock" size={12} />{due}</span>}{showSection && <span className="section-tag">{sections[item.section]}</span>}{item.type === 'note' && <span>Note</span>}</span></button>
    <button className="item-open" disabled={busy} onClick={() => onSelect(item)} aria-label={`Open ${item.title}`}><Icon name="arrow" size={15} /></button>
  </div>
}

export default function ItemList({ title, subtitle, tone = 'neutral', icon = 'tasks', items, onSelect, onToggle, busyIds, onViewAll, preview = false, emptyText = 'Nothing here yet.', showSection = false }) {
  const [expanded, setExpanded] = useState(false)
  const shown = preview && !expanded ? items.slice(0, 4) : items
  return <section className={`section-box tone-${tone} ${expanded ? 'expanded' : ''}`}>
    <header className="section-heading"><span className="section-icon"><Icon name={icon} size={19} /></span><div><h2>{title}<span className="section-count">{items.length}</span></h2><p>{subtitle}</p></div>{preview && items.length > 4 && <button className="icon-button" onClick={() => setExpanded(!expanded)} aria-expanded={expanded} aria-label={`${expanded ? 'Collapse' : 'Expand'} ${title}`}><Icon name={expanded ? 'close' : 'expand'} size={16} /></button>}</header>
    <div className="section-items">{shown.length ? shown.map((item) => <ItemRow key={item.id} item={item} onSelect={onSelect} onToggle={onToggle} busy={busyIds.has(item.id)} showSection={showSection} />) : <div className="empty-section"><span className="empty-line" />{emptyText}</div>}</div>
    {(onViewAll || (preview && items.length > 4)) && <footer className="section-footer">{preview && items.length > 4 && <button className="text-button" onClick={() => setExpanded(!expanded)}>{expanded ? 'Show less' : `Show ${items.length - 4} more`}</button>}{onViewAll && <button className="text-button view-all" onClick={onViewAll}>View all<Icon name="arrow" size={14} /></button>}</footer>}
  </section>
}
