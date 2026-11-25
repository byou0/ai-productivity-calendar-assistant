import { localDateKey } from './dates.js'

// Match the backend's newest-created-first order. Editing/reopening does not
// promote an existing item, including when it returns from Archive.
export function sortItems(items) {
  return [...items].sort((a, b) => new Date(b.created_at) - new Date(a.created_at) || b.id - a.id)
}

export function completionPatch(item, retainedCompletions = {}) {
  if (!item.completed_at) return { completed: true }
  // Current APIs restore persisted state; do not turn reopening into a manual move.
  if (item.section_mode) return { completed: false }
  const origin = [retainedCompletions[item.id], item.previous_section]
    .find((section) => ['in_focus', 'on_horizon'].includes(section))
  return {
    completed: false,
    section: ['in_focus', 'on_horizon'].includes(origin) ? origin : 'in_focus',
  }
}

export function itemsInSection(items, section, retainedCompletions = {}) {
  return items.filter((item) => !item.archived_at && (
    item.section === section
    || (item.completed_at && retainedCompletions[item.id] === section)
  ))
}

export function filterTasks(items, section = 'all', retainedCompletions = {}) {
  return items.filter((item) => !item.archived_at && item.type === 'task'
    && (section === 'all'
      ? (!item.completed_at && item.section !== 'cleared') || Boolean(retainedCompletions[item.id])
      : item.section === section || (item.completed_at && retainedCompletions[item.id] === section)))
}

// Organization and type are independent; narrowing by type is always explicit.
export function filterWorkspaceItems(items, section = 'all', retainedCompletions = {}, type = 'all') {
  const organized = section === 'all'
    ? items.filter((item) => !item.archived_at && (!item.completed_at && item.section !== 'cleared' || retainedCompletions[item.id]))
    : itemsInSection(items, section, retainedCompletions)
  return organized.filter((item) => type === 'all' || item.type === type)
}

export function organizationDraft(item, type = item.type) {
  return {
    type,
    section: item.section === 'inbox' ? (type === 'task' ? 'in_focus' : 'on_horizon') : item.section,
  }
}

// Compare dates in the user's local calendar; approximate windows stay windows.
export function deadlineState(item, now = new Date()) {
  if (item.completed_at || item.type !== 'task') return null
  const date = item.due_date || (item.due_at ? localDateKey(new Date(item.due_at)) : null)
  if (!date) return null
  const today = localDateKey(now)
  return date < today || item.due_at && new Date(item.due_at) < now ? 'Overdue' : date === today ? 'Today' : null
}

export function sortFocus(items, now = new Date(), retainedCompletions = {}) {
  const today = localDateKey(now)
  const key = (item) => {
    const date = item.due_date || (item.due_at ? localDateKey(new Date(item.due_at)) : null)
    const overdue = date && (date < today || item.due_at && new Date(item.due_at) < now)
    // Retained completions keep their place until navigation, including previews.
    return [item.completed_at && !retainedCompletions[item.id] ? 4 : !date ? 3 : overdue ? 0 : date === today ? 1 : 2,
      date || '', item.due_at || '']
  }
  return [...items].sort((a, b) => {
    const x = key(a), y = key(b)
    return x[0] - y[0] || x[1].localeCompare(y[1]) || x[2].localeCompare(y[2])
  })
}

export function completedThisWeek(items, now = new Date()) {
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  start.setDate(start.getDate() - (start.getDay() + 6) % 7)
  return items.filter((item) => item.completed_at && new Date(item.completed_at) >= start && new Date(item.completed_at) <= now).length
}
