const priorities = ['low', 'normal', 'high', 'urgent']
const title = (value) => value[0].toUpperCase() + value.slice(1)

export default function PriorityField({ value = 'normal', onChange }) {
  return <label>Priority<select value={value} onChange={(event) => onChange(event.target.value)}>{priorities.map((priority) => <option key={priority} value={priority}>{title(priority)}</option>)}</select></label>
}

export function PriorityBadge({ priority = 'normal' }) {
  if (priority === 'normal' || !priorities.includes(priority)) return null
  return <span className={`priority-badge priority-${priority}`} aria-label={`Priority: ${title(priority)}`}>{title(priority)}</span>
}
