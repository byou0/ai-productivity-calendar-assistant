import { newSchedule } from '../utils/recurrence'
import { useId } from 'react'

export default function RecurrenceFields({ value, onChange, initialSchedule, label = 'Repeat on a schedule', submitted = false }) {
  const errorId = useId()
  function change(fields) { onChange({ ...value, ...fields }) }
  const startWeekday = value?.start_date ? (new Date(`${value.start_date}T12:00:00Z`).getUTCDay() + 6) % 7 : (new Date().getDay() + 6) % 7
  return <fieldset className="recurrence-fields">
    <legend>Recurrence</legend>
    <label className="checkbox-label"><input type="checkbox" checked={Boolean(value)} onChange={(event) => onChange(event.target.checked ? initialSchedule || newSchedule() : null)} />{label}</label>
    {value && <>
      <div className="field-pair"><label>Repeat<select value={value.frequency} onChange={(event) => change({ frequency: event.target.value, day_of_month: event.target.value === 'monthly' ? Number(value.start_date.slice(-2)) : null, weekdays: event.target.value === 'weekdays' ? [startWeekday] : [] })}><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="weekdays">Selected weekdays</option><option value="monthly">Monthly</option></select></label>
        <label>Starting (required)<input type="date" required aria-invalid={submitted && !value.start_date || undefined} value={value.start_date} onChange={(event) => change({ start_date: event.target.value })} />{submitted && !value.start_date && <span className="inline-error">Choose a recurrence start date.</span>}</label></div>
      {value.frequency === 'weekdays' && <fieldset className="weekday-options" aria-describedby={submitted && !value.weekdays.length ? errorId : undefined}><legend>Days (at least one required)</legend>{['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((day, index) => <label key={day}><input type="checkbox" checked={value.weekdays.includes(index)} onChange={(event) => change({ weekdays: event.target.checked ? [...value.weekdays, index].sort() : value.weekdays.filter((entry) => entry !== index) })} />{day}</label>)}{submitted && !value.weekdays.length && <p className="inline-error" id={errorId}>Choose at least one weekday.</p>}</fieldset>}
      {value.frequency === 'monthly' && <label>Day of month<select value={value.day_of_month || ''} onChange={(event) => change({ day_of_month: Number(event.target.value) })} required><option value="" disabled>Choose a day</option>{Array.from({ length: 31 }, (_, index) => <option key={index + 1} value={index + 1}>{index + 1}</option>)}</select><small>Shorter months use their last day. Your selected day stays unchanged.</small></label>}
      <label>Time (optional)<input type="time" value={value.scheduled_time || ''} onChange={(event) => change({ scheduled_time: event.target.value || null })} /></label>
      <small>Local schedule · {value.timezone}. Weekly repeats on the starting date’s weekday.</small>
    </>}
  </fieldset>
}
