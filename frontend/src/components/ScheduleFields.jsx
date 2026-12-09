import { useState } from 'react'
import { changeScheduleMode } from '../utils/itemEditor'

export default function ScheduleFields({ value, onChange, reminder = false, id = 'due', errors = {} }) {
  const [wordingOpen, setWordingOpen] = useState(Boolean(value.text))
  const set = (key, next) => onChange({ ...value, [key]: next })
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const [date = '', time = ''] = (value.instant || '').split('T')
  const field = (key) => ({ id: `${id}-${key}`, 'aria-invalid': Boolean(errors[key]) || undefined, 'aria-describedby': errors[key] ? `${id}-${key}-error` : undefined })
  const issue = (key) => errors[key] && <span id={`${id}-${key}-error`} className="inline-error field-validation">{errors[key]}</span>
  return <div className="schedule-fields">
    <label htmlFor={`${id}-precision`}>{reminder ? 'When to remind you' : 'Deadline'}<select id={`${id}-precision`} value={value.mode} onChange={(event) => onChange(changeScheduleMode(value, event.target.value))}>
      {!reminder && <option value="none">No deadline</option>}
      <option value="date">A date, without a time</option><option value="exact">A specific date and time</option>{!reminder && <><option value="window">A flexible date window</option><option value="text">Just a thought about when</option></>}
    </select></label>
    {value.mode === 'date' && <label htmlFor={`${id}-date`}>Date (required)<input {...field('date')} type="date" required value={value.date} onChange={(event) => set('date', event.target.value)} />{issue('date')}</label>}
    {value.mode === 'exact' && <div className="field-pair"><label htmlFor={`${id}-instantDate`}>Date (required)<input {...field('instantDate')} type="date" required value={date} onChange={(event) => set('instant', `${event.target.value}T${time}`)} />{issue('instantDate')}</label><label htmlFor={`${id}-instantTime`}>Time (required)<input {...field('instantTime')} type="time" step="60" required value={time.slice(0, 5)} onChange={(event) => set('instant', `${date}T${event.target.value}`)} />{issue('instantTime')}</label></div>}
    {value.mode === 'window' && <div className="field-pair"><label htmlFor={`${id}-start`}>From (required)<input {...field('start')} type="date" required value={value.start} max={value.end || undefined} onChange={(event) => set('start', event.target.value)} />{issue('start')}</label><label htmlFor={`${id}-end`}>Through (required)<input {...field('end')} type="date" required value={value.end} min={value.start || undefined} onChange={(event) => set('end', event.target.value)} />{issue('end')}</label></div>}
    {value.mode === 'text' && <label htmlFor={`${id}-text`}>Timeframe (required)<input {...field('text')} required value={value.text} onChange={(event) => set('text', event.target.value)} placeholder="For example, when the semester settles down" />{issue('text')}</label>}
    {['date', 'exact', 'window'].includes(value.mode) && <details className="schedule-wording" open={wordingOpen} onToggle={(event) => setWordingOpen(event.currentTarget.open)}><summary>Original wording (optional)</summary><label>Timeframe wording<input value={value.text} onChange={(event) => set('text', event.target.value)} placeholder="For example, sometime next week" /></label></details>}
    {value.mode !== 'none' && <p className="field-hint">Timezone: {timezone}.{value.mode === 'date' && ' Date-only deadlines do not assign a time.'}{value.mode === 'exact' && ' Choose a time; none is filled in automatically.'}</p>}
    {reminder && <p className="field-hint">Reminder notes keep your instructions. Scheduled app alerts and optional browser pop-ups are managed separately.</p>}
  </div>
}
