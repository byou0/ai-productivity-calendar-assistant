// One representative dataset shared by all three studies. No real account data.
export const stamp = '2026-12-18T15:00:00Z'
export const tasks = [
  { id: 901, title: 'Finish the materials report', type: 'task', section: 'in_focus', priority: 'high', due_date: '2026-12-19', description: 'Bring the test results together before submitting.' },
  { id: 902, title: 'Book the prototype lab', type: 'task', section: 'in_focus', priority: 'normal', due_date: '2026-12-21' },
  { id: 903, title: 'Review the design feedback', type: 'task', section: 'in_focus', priority: 'normal', due_date: null },
  { id: 904, title: 'Outline the next research phase', type: 'task', section: 'on_horizon', priority: 'normal', due_date: '2027-01-05' },
  { id: 905, title: 'Collect ideas for the portfolio', type: 'note', section: 'on_horizon', priority: 'normal', due_date: null },
]
export const brief = 'Your materials report is due tomorrow. Keep your evening reading routine in mind as you plan the rest of the day.'
export const conversation = [
  { role: 'user', text: 'I’m feeling a little scattered. Help me choose where to start.' },
  { role: 'assistant', text: 'The materials report is due tomorrow. You could start there, then leave the reading routine for this evening. Nothing has been changed.' },
]
export function approval(direction) {
  return { type: 'interaction', kind: 'confirmation', status: 'pending', interaction_id: `visual-study-${direction}`,
    question: 'Review these changes', controls: [{ id: 'confirm', kind: 'confirm', label: 'Confirm' }, { id: 'cancel', kind: 'cancel', label: 'Cancel' }],
    preview: [
      { action_id: 'study-task', title: 'Prepare the prototype review', operation: 'create_item', creation_batch: true,
        arguments: { action_key: 'study_task', item: { title: 'Prepare the prototype review', type: 'task', section: 'in_focus', due_date: '2026-12-21' } } },
      { action_id: 'study-event', title: 'Prototype review', operation: 'create_calendar_event', creation_batch: true,
        arguments: { action_key: 'study_event', calendar_id: 'sample-calendar', _calendar_name: 'University',
          event: { title: 'Prototype review', start: { dateTime: '2026-12-21T14:00:00-05:00', timeZone: 'America/New_York' }, end: { dateTime: '2026-12-21T15:00:00-05:00', timeZone: 'America/New_York' } } } },
    ] }
}

export function installStudyClock() {
  const NativeDate = Date
  globalThis.Date = class extends NativeDate { constructor(...args) { super(...(args.length ? args : [stamp])) } static now() { return new NativeDate(stamp).getTime() } }
}
