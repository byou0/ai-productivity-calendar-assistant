export function publicRoute(pathname, hash, signedIn) {
  const path = pathname.replace(/\/$/, '') || '/'
  if (['/home', '/privacy', '/terms'].includes(path)) return path.slice(1)
  if (path === '/signin' || path === '/signup') return signedIn ? null : path.slice(1)
  if (path === '/' && (!hash || ['#public-main', '#how-it-works'].includes(hash)) && !signedIn) return 'home'
  return null
}
