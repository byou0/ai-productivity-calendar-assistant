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
