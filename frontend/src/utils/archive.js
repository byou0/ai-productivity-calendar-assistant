// Only explicit, currently archived selections may enter a manual deletion batch.
export function selectedArchivedItems(items, selected) {
  return items.filter((item) => item.archived_at && selected.has(item.id))
}

export function archiveDeletionPrompt(items) {
  const names = items.slice(0, 5).map((item) => `• ${item.title}`).join('\n')
  return `Permanently delete ${items.length === 1 ? `"${items[0].title}"` : `${items.length} archived items`}?\n\n${items.length > 1 ? `${names}${items.length > 5 ? `\n…and ${items.length - 5} more` : ''}\n\n` : ''}This cannot be undone. Attached reminders and recurrence history will also be deleted. Original capture text will be kept.`
}

export async function deleteArchivedItems(items, remove) {
  const succeeded = [], failed = []
  // Sequential requests bound load and retain exact outcomes without automatic retries.
  for (const item of items) {
    try {
      if (!item.archived_at) throw new Error('This item is no longer archived. Refresh before deleting.')
      await remove(item)
      succeeded.push(item.id)
    } catch (error) {
      failed.push({ id: item.id, title: item.title, message: error.message || 'Deletion failed. Try again.' })
    }
  }
  return { succeeded, failed }
}
