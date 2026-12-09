export const screenshotLimit = 5 * 1024 * 1024
export function screenshotFileIssue(file) {
  return !file || !['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > screenshotLimit || file.size === 0
    ? 'Choose a PNG, JPEG, or WebP image up to 5 MB.' : ''
}
