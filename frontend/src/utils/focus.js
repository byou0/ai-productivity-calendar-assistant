export function wrapModalFocus(event, root) {
  if (event.key !== 'Tab') return
  const controls = [...root.querySelectorAll('button, a[href], input, select, textarea, summary, [tabindex]')]
    .filter((element) => !element.matches(':disabled') && element.tabIndex >= 0 && element.getClientRects().length)
  if (!controls.length) { event.preventDefault(); root.focus(); return }
  const first = controls[0], last = controls.at(-1)
  if (event.shiftKey && (document.activeElement === first || !root.contains(document.activeElement))) { event.preventDefault(); last.focus() }
  else if (!event.shiftKey && (document.activeElement === last || !root.contains(document.activeElement))) { event.preventDefault(); first.focus() }
}

export function revealInvalidField(element) {
  requestAnimationFrame(() => {
    element?.focus({ preventScroll: true })
    // Include the persistent error associated with the field, not just the input.
    const group = element?.closest('.weekday-options') || element?.closest('label, fieldset')
    group?.scrollIntoView({ block: 'center', behavior: 'instant' })
  })
}
