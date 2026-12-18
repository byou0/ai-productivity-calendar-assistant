# Dehaze: three visual directions

Visual exploration only, against the approved workspace at `ba7357d` on
`experimental/frontend-new`. Production navigation, components, API contracts,
authentication and behavior have not been modified. No direction is approved or
automatically applied by this study.

## Open the comparisons

From the repository root:

```powershell
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5188
```

- [A — Calm Editorial](http://127.0.0.1:5188/design-study/?direction=editorial&scene=overview)
- [B — Precision Workspace](http://127.0.0.1:5188/design-study/?direction=precision&scene=overview)
- [C — Ambient Intelligence](http://127.0.0.1:5188/design-study/?direction=ambient&scene=overview)

Use the top direction buttons and Show selector to compare Overview, Expanded
capture and Ask AI + approval. All directions use identical sample records and a
December 18, 2026 clock. Temporary and persistent composers have independent local
state. Capture expansion, draft input, completion marks, context removal and action
selection work locally. Approval/Undo receipts are explicitly illustrative; no
actual task, routine or Calendar record is created or changed.

Navigation labels remain the existing Overview / Thought Inbox / Tasks & notes /
Routines / Calendar / AI Chat / Archive. Navigation buttons identify their unchanged
production destination without implementing a second workspace. Import screenshot
is a visual entry point, not an upload/extraction service in this study. Open the
normal application for authenticated operations.

## Current-interface audit

Strengths: familiar navigation, a recognisable sage identity, direct task controls,
an inline scratchpad and shared review/receipt components. The temporary/persistent
distinction and server approvals are valuable interaction contracts to preserve.

Observed visual issues in current source:

- Base controls and many secondary labels are 9–11px. They are difficult to scan
  and become especially weak in dense task/Calendar surfaces.
- Many sections share similar borders, radii and emphasis, making Capture, the
  brief, task groups and action receipts compete visually.
- Control styles and colors mix shared tokens with hardcoded sage values. A
  whole-theme implementation would need a deliberate token pass, not recoloring
  one stylesheet.
- The priority badge's spacing/style is defined in RoutinesPage.css despite being
  used by task rows. Isolated reuse exposes that implicit global-style dependency.
- Toolbar controls and long confirmation/date strings need wrapping at narrow
  widths. A full Chat header must not simply be compressed into the assistant.
- Empty states are warm and useful but should have fewer decorative containers
  and keep one obvious next action. Populated states dominate this comparison;
  empty/error/offline surfaces need a later design pass after direction approval.

These are visual/maintainability findings, not an authorization or backend audit.

## A — Calm Editorial

**Concept:** a personal working notebook, with hierarchy carried by type and
spacing rather than a box around every section.

- Palette: paper `#F5F2E9`, surface `#FFFDF7`, ink `#292E2A`, secondary `#626258`,
  forest `#365B48`, soft olive `#E9ECDF`, control border `#858779`.
- Type: Georgia headings (Overview 47px, section headings 25px), Calibri/Segoe UI
  body 15px, secondary 12–13px, controls 13px. Heading weight 400; body 400/600.
- Navigation: quiet paper rail, original labels, soft selected row with clear text.
- Overview: full-width Capture, open brief with a forest rule, then vertically
  grouped Focus/Horizon alongside routines/agenda. The order remains familiar.
- Capture: an outlined writing surface; transcript expands inside it. Temporary
  label and conversational styling stay distinct from the persistent panel.
- Brief: serif prose with a restrained left rule; references and update controls
  remain small but legible. No extra planning composer.
- Tasks/routines: open rows, subtle dividers, explicit completion vs management
  controls. Priority is a spaced label, not a large attention-grabbing badge.
- AI: a paper side panel, soft user-message inset, bordered context pills.
  Approval gets a forest rule and quiet olive surface; receipts retain named status.
- Responsive: groups stack, navigation uses Menu, assistant becomes a modal sheet;
  inputs use 16px text, important mobile controls are at least 44px high.
- Tradeoff: strongest calm/brand fit; greater vertical length and slightly slower
  bulk scanning. Serif hierarchy should be tested with real long titles.

## B — Precision Workspace

**Concept:** a clear, aligned workbench that makes repeated task operations easy.

- Palette: cool canvas `#F1F4F8`, white `#FFFFFF`, navy ink `#17243A`, secondary
  `#506078`, cobalt `#244CC4`, light blue `#E8EEFC`; navigation `#18263D`.
- Type: Segoe UI/Arial throughout. Overview 34px/650; sections 18px/650; task text
  14px; secondary 12px; controls 13px. System sans, no remote font dependency.
- Navigation: dark rail, light labels, selected surface and a visible edge marker.
- Overview: compact Capture and brief band; Focus/Horizon share a measured grid
  at wide desktop sizes, stacking as width decreases. Routines align to the grid.
- Capture: precise border, reduced padding and compact toolbar without hiding fields.
- Brief: small blue-accented band that is clearly below Capture in the hierarchy.
- Tasks/routines: compact white sections, stable row alignment and strong headings.
  Long titles wrap; the title remains the open-detail control.
- AI: a compact single-column panel. Selected/excluded rows, approval buttons and
  named receipts favor clarity over ornament; chips are explicit bordered references.
- Responsive: columns collapse before text becomes compressed. Mobile is a single
  task column and a full-width assistant, with a reachable composer.
- Tradeoff: best scan speed and operational clarity; more conventional enterprise
  character, more boxed grouping, and less of Dehaze's personal warmth.

## C — Ambient Intelligence

**Concept:** a calm dusk workspace with AI surfaces distinguished by soft layers.

- Palette: dusk `#19262E`, solid surface `#25343E`, light ink `#F0F2ED`, secondary
  `#BDC9CC`, mint `#A2DECB`, action text `#173B32`, control border `#82959F`.
  Brief gradients run between `#2B4A4D` and `#35364E`; they are not text backgrounds
  with uncontrolled transparency.
- Type: Trebuchet MS/Arial, Overview 42px/600, sections 21px/600, body 15px,
  secondary 12–13px. Softer sans shapes and a deliberate rounded surface language.
- Navigation: dark translucent rail over a subtle field, outlined selected pill.
- Overview: solid rounded Capture, a restrained AI brief gradient, then layered
  task groups and routines. Original information order and controls remain.
- Capture: solid readable surface; it remains an in-page temporary conversation.
- Brief: the most expressive AI surface; factual text stays high contrast.
- Tasks/routines: rounded solid groups, separated completion and management actions.
- AI: a complementary dusk panel, distinct assistant-message edge and context pills.
  Approval uses a high-contrast teal outline; status uses text as well as color.
- Responsive: same column/assistant behavior as the other directions, with no blur
  or animated background. Reduced-motion preferences are respected.
- Tradeoff: most distinctive and strong AI identity; more visual weight, greater
  theme-maintenance cost and more daylight/long-session validation needed.

## Tokens and accessibility

`tokens.js` is the source of truth for palettes, font stacks, radii, row spacing and
panel widths. `study.css` defines composition-specific overrides. No production
tokens were changed. All fonts are local/system stacks for a reproducible comparison.

`node frontend/design-study/check.mjs` verifies proposed token-pair contrast:

| Checked pair | Editorial | Precision | Ambient |
| --- | --- | --- | --- |
| Body/canvas | 12.35:1 | 14.10:1 | 13.72:1 |
| Secondary/surface | 6.06:1 | 6.39:1 | 7.56:1 |
| Primary action text | 7.65:1 | 7.23:1 | 8.11:1 |
| Control border/surface | 3.60:1 | 3.37:1 | 4.12:1 |

Ambient gradient endpoint text checks also pass. Selection/status use labels and
shape, not color alone. Visible focus, native modal containment, Escape, reduced
motion, wrapping and 360/390px overflow were checked. Disabled controls are visually
subordinate. These targeted checks are not an accessibility certification; real
screen-reader, touch-keyboard, zoom and extended-use acceptance remain untested.

## Comparison and recommendation

| Criterion | Editorial | Precision | Ambient |
| --- | --- | --- | --- |
| Coherence | Strong notebook identity | Strong measured grid | Strong layered identity |
| Readability | Comfortable prose | Best dense scanning | Strong contrast; daylight testing needed |
| Hierarchy | Type and whitespace | Alignment and contrast | Surface and edge emphasis |
| AI clarity | Quiet, explicit | Clearest operational states | Most expressive AI distinction |
| Tasks/routines | Spacious; more scrolling | Most efficient desktop density | Clear groups; more visual weight |
| Distinctiveness | Warm personal character | Familiar professional interface | Most memorable direction |
| Accessibility | Strong checked tokens | Strong checked tokens | Strong checked tokens; more surfaces to audit |
| Responsive | Simple stacking | Requires intentional grid breakpoints | Simple stacking; modal contrast checked |
| Maintenance | Lowest conceptual complexity | Moderate layout/token work | Highest theme/surface work |
| Dehaze fit | Strongest default | Strong secondary influence | Promising optional future theme |

**Recommendation: Editorial as the base, borrowing Precision's control alignment,
consistent input heights and compact metadata.** Keep Editorial's open task groups,
serif brief and warmer tone. Do not mix in Ambient gradients by default; that would
weaken the deliberate identity. Ambient merits a separate optional-theme exploration
if users prefer it. This recommendation has not been implemented in production.

## Screenshot gallery

Desktop viewport is 1600×1120; mobile 390×844. Overview images include the full
scrollable page so Focus, Horizon, routines and agenda can be compared together.
Capture/assistant images are viewport captures; the assistant is scrolled to show
the complete selected-action review and its composer.

| Direction | Overview desktop | Expanded Capture | Ask AI + approval | Overview mobile | Mobile approval |
| --- | --- | --- | --- | --- | --- |
| Editorial | [View](shots/editorial-overview-desktop.png) | [View](shots/editorial-capture-desktop.png) | [View](shots/editorial-assistant-desktop.png) | [View](shots/editorial-overview-mobile.png) | [View](shots/editorial-assistant-mobile.png) |
| Precision | [View](shots/precision-overview-desktop.png) | [View](shots/precision-capture-desktop.png) | [View](shots/precision-assistant-desktop.png) | [View](shots/precision-overview-mobile.png) | [View](shots/precision-assistant-mobile.png) |
| Ambient | [View](shots/ambient-overview-desktop.png) | [View](shots/ambient-capture-desktop.png) | [View](shots/ambient-assistant-desktop.png) | [View](shots/ambient-overview-mobile.png) | [View](shots/ambient-assistant-mobile.png) |

## Verification and isolation

- `npm --prefix frontend run test:auth`: 104 tests passed.
- `npm --prefix frontend run lint`: passed.
- `npm --prefix frontend run build`: passed. The study entry/sample strings are
  absent from `dist`; no public production route references this folder.
- `node frontend/design-study/check.mjs`: contrast checks passed.
- `node frontend/design-study/capture.mjs`: 15 screenshots and interaction checks
  passed using local Vite 5188 and isolated Chromium CDP 9342. Tests cover local
  manual capture, expansion/collapse continuity, exact selection counts, disabled
  empty confirmation, skipped receipts, context removal, modal Escape and overflow.
  Network inspection found zero application API requests. Module/asset downloads
  are allowed; no service client is invoked by the study.
- `git diff --check`: passed. No backend/provider/authenticated integration tests
  were needed or claimed for these illustrative surfaces. No accounts were created.

Reused unchanged production components: Sidebar, ItemRow, ResponseBlocks,
QuickCapture's manual form and Icon. Other surfaces are minimal sample presentations,
not new chat, recurrence, authentication or backend implementations. The isolated
entry uses a fixed clock and `visual-study-only` browser-state namespace. Only this
folder was added. It can be removed as one unit after review, without altering the
application. Do not deploy it or treat its simulated receipts as provider evidence.
