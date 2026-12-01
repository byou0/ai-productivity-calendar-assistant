import { newSchedule } from '../utils/recurrence'

export default function RecurrenceFields({ value, onChange, label = 'Repeat on a schedule' }) {
  function change(fields) { onChange({ ...value, ...fields }) }
  return <fieldset className="recurrence-fields">
    <legend>Recurrence</legend>
    <label className="checkbox-label"><input type="checkbox" checked={Boolean(value)} onChange={(event) => onChange(event.target.checked ? newSchedule() : null)} />{label}</label>
    {value && <>
      <div className="field-pair"><label>Repeat<select value={value.frequency} onChange={(event) => change({ frequency: event.target.value, weekdays: event.target.value === 'weekdays' ? [new Date().getDay() === 0 ? 6 : new Date().getDay() - 1] : [] })}><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="weekdays">Selected weekdays</option></select></label>
        <label>Starting<input type="date" required value={value.start_date} onChange={(event) => change({ start_date: event.target.value })} /></label></div>
      {value.frequency === 'weekdays' && <fieldset className="weekday-options"><legend>Days</legend>{['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((day, index) => <label key={day}><input type="checkbox" checked={value.weekdays.includes(index)} onChange={(event) => change({ weekdays: event.target.checked ? [...value.weekdays, index].sort() : value.weekdays.filter((entry) => entry !== index) })} />{day}</label>)}</fieldset>}
      <label>Time (optional)<input type="time" value={value.scheduled_time || ''} onChange={(event) => change({ scheduled_time: event.target.value || null })} /></label>
      <small>Local schedule · {value.timezone}. Weekly repeats on the starting date’s weekday.</small>
    </>}
  </fieldset>
}
