import assert from 'node:assert/strict'
import { directions } from './tokens.js'

function luminance(hex) {
  const values = hex.slice(1).match(/../g).map(value => parseInt(value, 16) / 255).map(value => value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4)
  return values[0] * .2126 + values[1] * .7152 + values[2] * .0722
}
function contrast(first, second) { const values = [luminance(first), luminance(second)].sort((a, b) => b - a); return (values[0] + .05) / (values[1] + .05) }

for (const direction of Object.values(directions)) {
  const t = direction.tokens
  const pairs = [['body', t.ink, t.canvas, 4.5], ['secondary', t.muted, t.surface, 4.5], ['primary action', t.onAccent, t.accent, 4.5], ['links', t.accent, t.surface, 4.5], ['control border', t.control, t.surface, 3], ['focus', t.focus, t.surface, 3]]
  if (direction.letter === 'C') pairs.push(['brief gradient secondary', t.muted, '#35364e', 4.5], ['brief gradient text', t.ink, '#2b4a4d', 4.5])
  console.log(direction.name)
  for (const [label, foreground, background, minimum] of pairs) { const ratio = contrast(foreground, background); assert.ok(ratio >= minimum, `${label}: ${ratio.toFixed(2)} is below ${minimum}`); console.log(`  ${label}: ${ratio.toFixed(2)}:1`) }
}
console.log('PASS: proposed solid token pairs and ambient gradient endpoints meet the checked WCAG AA text/control thresholds. This is not a full accessibility certification.')
