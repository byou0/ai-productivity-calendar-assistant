export default function ReminderChoice({ value, onChange, disabled = false, label = 'Add an app reminder', dateOnly = true }) {
  const change = (fields) => onChange({ ...value, ...fields })
  return <fieldset className="reminder-choice plain-fieldset" disabled={disabled}>
    <label className="checkbox-label"><input type="checkbox" checked={Boolean(value.enabled)} onChange={(event) => change({ enabled: event.target.checked })} />{label}</label>
    {value.enabled && <div className="field-pair">
      <label>Remind me<select value={value.offset_minutes} onChange={(event) => change({ offset_minutes: Number(event.target.value) })}>
        {![0, 5, 15, 30, 60, 1440].includes(value.offset_minutes) && <option value={value.offset_minutes}>{value.offset_minutes} minutes before</option>}
        <option value={0}>At the scheduled time</option><option value={5}>5 minutes before</option><option value={15}>15 minutes before</option><option value={30}>30 minutes before</option><option value={60}>1 hour before</option><option value={1440}>1 day before</option>
      </select></label>
      {dateOnly && <label>For dates without a time<select value={value.date_hour} onChange={(event) => change({ date_hour: Number(event.target.value) })}>
        {Array.from({ length: 24 }, (_, hour) => <option value={hour} key={hour}>{hour % 12 || 12}:00 {hour < 12 ? 'AM' : 'PM'}</option>)}
      </select></label>}
      <small>Local time: {value.timezone}. In-app reminders work without browser permission.</small>
    </div>}
  </fieldset>
}
