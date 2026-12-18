export const defaults = { appearance:'light', motion:'system', default_placement:'automatic', upcoming_window_days:7, task_sort:'default', organization_timezone:null, response_style:'balanced', assistant_tone:'calm', reminder_offset_minutes:0, reminder_date_hour:9, event_duration_minutes:60 }
let snapshot = defaults
export const currentPreferences = () => snapshot
export const organizationZone = () => snapshot.organization_timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
export function clearAccountPreferences() { snapshot = {...defaults, appearance:snapshot.appearance, motion:snapshot.motion} }
export function applyPreferences(values = defaults) {
  snapshot = { ...defaults, ...values }
  if (typeof document === 'undefined') return
  const dark = snapshot.appearance === 'dark' || snapshot.appearance === 'system' && matchMedia('(prefers-color-scheme: dark)').matches
  document.documentElement.dataset.appearance = dark ? 'dark' : 'light'
  document.documentElement.dataset.motion = snapshot.motion
  try { localStorage.setItem('dehaze.device.appearance',JSON.stringify({appearance:snapshot.appearance,motion:snapshot.motion})) } catch { /* Appearance still works in memory. */ }
}

export function initializeAppearance() {
  let visual={}
  try{visual=JSON.parse(localStorage.getItem('dehaze.device.appearance'))||{}}catch{/* Optional device-only cache. */}
  applyPreferences({...defaults,appearance:['light','dark','system'].includes(visual.appearance)?visual.appearance:'light',motion:visual.motion==='reduce'?'reduce':'system'})
  const media=matchMedia('(prefers-color-scheme: dark)')
  const update=()=>applyPreferences(snapshot)
  media.addEventListener('change',update)
  return ()=>media.removeEventListener('change',update)
}

// Defaults seed a new, disabled reminder; saved rules always supply their own values.
export function newReminderTiming(timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC') {
  return {enabled:false,offset_minutes:snapshot.reminder_offset_minutes,date_hour:snapshot.reminder_date_hour,timezone}
}
