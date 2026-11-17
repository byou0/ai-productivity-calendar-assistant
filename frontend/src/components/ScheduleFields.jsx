export default function ScheduleFields({ value, onChange, reminder = false, id = 'due' }) {
  const set = (key, next) => onChange({ ...value, [key]: next })
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone
  return <div className="schedule-fields">
    <label htmlFor={`${id}-precision`}>{reminder ? 'When to remind you' : 'Deadline'}<select id={`${id}-precision`} value={value.mode} onChange={(e) => set('mode', e.target.value)}>
      {!reminder && <option value="none">No deadline</option>}
      <option value="date">A date, without a time</option><option value="exact">A specific date and time</option>{!reminder && <><option value="window">A flexible date window</option><option value="text">Just a thought about when</option></>}
    </select></label>
    {value.mode === 'date' && <label>Date<input type="date" required value={value.date} onChange={(e) => set('date', e.target.value)} /></label>}
    {value.mode === 'exact' && <label>Date and time <small className="muted">{timezone} · hours and minutes</small><input type="datetime-local" step="60" required value={value.instant.slice(0, 16)} onChange={(e) => set('instant', e.target.value)} /></label>}
    {value.mode === 'window' && <div className="field-pair"><label>From<input type="date" required value={value.start} max={value.end || undefined} onChange={(e) => set('start', e.target.value)} /></label><label>Through<input type="date" required value={value.end} min={value.start || undefined} onChange={(e) => set('end', e.target.value)} /></label></div>}
    {value.mode !== 'none' && <label>{value.mode === 'text' ? 'Timeframe' : 'Original wording (optional)'}<input required={value.mode === 'text'} value={value.text} onChange={(e) => set('text', e.target.value)} placeholder={value.mode === 'text' ? 'For example, when the semester settles down' : 'For example, sometime next week'} /></label>}
    {reminder && value.mode !== 'exact' && <p className="field-hint">A date-only reminder stays visible on that date. Notifications are not sent yet.</p>}
  </div>
}
