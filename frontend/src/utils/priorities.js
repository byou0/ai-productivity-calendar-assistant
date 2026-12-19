import { sortFocus } from './items.js'

export const priorityLevels = ['low', 'normal', 'high', 'urgent']
export function taskViewOptions(hash = '') {
  const query = new URLSearchParams(hash.split('?')[1] || '')
  return { priority: [...priorityLevels, 'important'].includes(query.get('priority')) ? query.get('priority') : 'all',
    sort: ['priority', 'deadline'].includes(query.get('sort')) ? query.get('sort') : 'default' }
}

export function withTaskOptions(hash, { priority = 'all', sort = 'default' }, preserveDefaultSort = false) {
  const query = new URLSearchParams()
  if (priority !== 'all') query.set('priority', priority)
  if (sort !== 'default' || preserveDefaultSort) query.set('sort', sort)
  return hash.split('?')[0] + (query.size ? `?${query}` : '')
}

export function selectTaskPriorities(items, { priority = 'all', sort = 'default' } = {}, now = new Date()) {
  const shown = items.filter((item) => priority === 'all' || item.type === 'task' && (
    priority === 'important' ? ['high', 'urgent'].includes(item.priority) : (item.priority || 'normal') === priority))
  if (sort === 'default') return shown
  const deadlines = sortFocus(shown, now)
  if (sort === 'deadline') return deadlines
  const rank = (item) => item.type === 'task' ? priorityLevels.indexOf(item.priority || 'normal') : -1
  return deadlines.sort((a, b) => rank(b) - rank(a))
}

export function importantTasks(items, now = new Date()) {
  return selectTaskPriorities(items.filter((item) => !item.archived_at && !item.completed_at && item.section !== 'cleared'),
    { priority: 'important', sort: 'priority' }, now)
}
