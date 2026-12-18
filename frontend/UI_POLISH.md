# UI polish and interaction refinement

Branch: `experimental/frontend-new`. Starting tracked baseline: `ba7357d`.
The green/white theme, original navigation, Overview composition, temporary Quick
Capture, persistent Ask AI/Chat, and action authorization architecture are retained.
No backend, API, database, migration, or hosted configuration changed.

## Audit and disposition

| Severity | Surface | Finding | Result |
| --- | --- | --- | --- |
| High | Task editor, Calendar, Chat, Archive, routines, reminder notes | Native confirmations broke visual consistency and had inconsistent action labels/focus behavior | All 16 native confirmation call sites use the shared application dialog; consequential decisions still require approval |
| High | Tasks & notes, phone editor | Filter selects widened the page to about 431px at a 390px viewport and displaced top-layer dialogs | Filters now stack within their allotted width; editor footer wraps; browser assertions check the requested width and dialog bounds |
| High | Async confirmation boundaries | Replacing blocking browser confirmation requires safe cancellation during navigation, unmount and account changes | One pending decision; aborts resolve false; no queued destructive actions; tested separately from server authorization |
| Medium | Shared controls | Small secondary text, pale primary controls and uneven heights made actions hard to scan | Existing green and neutral tokens retained; primary contrast, 13px button text, 12px guidance, clearer borders and 44px phone controls |
| Medium | Calendar and routine dialogs | Inconsistent focus return and routine keyboard wrapping | Return to opener, explicit wrap handling; shared confirmation defaults to Cancel |
| Medium | Notifications | No explicit close control; open panel did not focus an available action | Labeled close, focus on open and return to bell, clear unread marker, bounded phone scrolling |
| Medium | Chat, contextual assistant, reviews | Long content and secondary controls needed consistent wrapping and hierarchy | Shared wrapping/spacing, prominent approval action, compact receipt controls; existing action model retained |
| Medium | Import, Archive, empty workspaces | Sparse empty states and picker/control treatments varied | Shared spacing, focus, borders and action treatment; existing recovery controls retained |
| Low | Shared surfaces | Motion was inconsistent and feedback visually quiet | Short entrance/expansion and control transitions; full reduced-motion override; named save feedback remains nonblocking |
| Follow-up | Dense Calendar week grid | Some compact event/time labels remain 8-11px in specialized layouts | Not globally enlarged: requires a focused populated Calendar density review |
| Intentional | Settings | Navigation entry is disabled and marked Soon | No settings or appearance selector added |

The public homepage, policy pages and authentication forms were inspected and
checked at desktop/tablet/phone widths. Their existing structure and routes remain.
Native file and date input pickers remain platform controls; they are not alert,
confirm or prompt dialogs. No native alert/prompt call sites existed in application
source. Existing inline errors and nonblocking named save receipts were reused
rather than adding a competing toast system.

## Implementation boundaries

- `src/components/ConfirmationDialog.jsx`: shared accessible title/description IDs,
  cancellation-first buttons, destructive styling, Escape, Tab wrap and focus return.
  Screenshot replacement keeps its existing default **Keep current review** action.
- `src/utils/confirmAction.jsx`: promise-based confirmation adapter and hook. Dialogs
  are rendered with the same component in a short-lived React root so nested editors
  do not have to duplicate confirmation state/markup. No API or action execution
  occurs here. Caller unmount, workspace abort, hash change and history navigation
  cancel decisions. Root disposal runs after React cleanup. Repeated clicks never
  queue multiple decisions. An unfinished Calendar request says **Close for now**;
  its idempotency key and recovery state are retained.
- Archive, ItemEditor, CalendarPage/EventEditor, ChatPage, ReminderList and
  RoutinesPage await the adapter while preserving their existing services and locks.
- NotificationCenter adds an explicit close control and focus handling.
- ResponseBlocks gives actual confirm controls primary styling; selection, payload
  construction and authorization are unchanged.
- `src/ui-polish.css`, imported by the actual `main.jsx`, provides shared finishing
  rules. Existing component styles still own specialized layout and behavior.

Future appearance themes can change shared color/surface/border, radius, spacing,
shadow and motion variables without replacing dialogs, buttons or workflows. This
is a foundation, not a claim that every legacy component color has been tokenized.
The isolated `design-study/` references remain untouched and are not dependencies.

## Verification

Commands run successfully:

```powershell
npm --prefix frontend run test:auth
npm --prefix frontend run lint
npm --prefix frontend run build
$env:UI_AUTH_REVIEW='1'; node frontend/scripts/ui-polish-browser.mjs after
git diff --check
```

- **107 frontend tests passed**, including 3 added shared-dialog regression tests.
- Lint: no errors or warnings. Production build: passed. No TypeScript/typecheck
  command exists in this JavaScript frontend.
- Browser: real React application, isolated Chromium context, synthetic API replies
  intercepted before application navigation. No preview component/API adapter is
  imported into production. Provider calls and hosted records were not used.
- Seven workspace destinations checked at 1440, 820, 390 and 360 CSS px; 360px
  uses a short 640px viewport. No page-width overflow on those fixtures.
- Dirty close: Escape/cancel preserves draft, discard closes, focus returns to Create
  Task. Tab/Shift+Tab wrap inside the confirmation. Nested mobile dialogs fit.
- Duplicate decision, caller unmount, abort, account change and route change reject
  stale decisions. Cancelled deletion sends zero DELETE requests. A mocked 503
  preserves the record/editor; explicitly retrying once produces one successful
  mocked deletion. The test never reaches a real backend.
- Temporary Quick Capture restores its populated conversation and unsent draft after
  collapse and navigation. Persistent Ask AI displays a different conversation with
  pending approval, at desktop and phone widths. None of those proposals execute.
- Notification close restores bell focus. Reduced-motion disables transitions.
- Public homepage, Privacy, Terms, sign-in and registration checked at all four
  widths using harmless local Supabase configuration; no real login was attempted.
- Existing tests cover selection/exclusion, partial outcomes, task editing,
  recurrence reopening, screenshot validation, account isolation and capture expiry.
  These are automated/mocked checks, not new live-service acceptance.

Backend tests were not rerun: no backend code, contract or authorization changed.
No paid AI request, real Google mutation, deployment, commit or push was performed.

## Screenshots

These are actual application components with explicitly synthetic records. Before
images were captured before the shared finish stylesheet was introduced; dialog
migration work had already begun. They are visual comparisons, not a complete
checkout of the starting commit. After images wait for finite animations to finish.

| Workflow | Before | After |
| --- | --- | --- |
| Overview desktop | [Before](ui-review/before-overview-desktop.png) | [After](ui-review/after-overview-desktop.png) |
| Create Task desktop | [Before](ui-review/before-editor-desktop.png) | [After](ui-review/after-editor-desktop.png) |
| Overview phone | [Before](ui-review/before-overview-mobile.png) | [After](ui-review/after-overview-mobile.png) |

Additional evidence:

- [Mobile dirty-close confirmation](ui-review/after-dirty-confirmation-mobile.png)
- [Failed deletion retained](ui-review/after-failed-deletion-mobile.png)
- [Expanded temporary capture](ui-review/after-expanded-capture-desktop.png)
- [Ask AI desktop](ui-review/after-assistant-desktop.png), [phone](ui-review/after-assistant-mobile.png)
- [Pending approval phone](ui-review/after-approval-mobile.png)
- [Screenshot picker](ui-review/after-import-mobile.png)
- [Empty Archive](ui-review/after-archive-390.png)
- [Public homepage](ui-review/after-home-390.png)
- [Sign-in](ui-review/after-signin-390.png), [registration](ui-review/after-signup-390.png)

Other route screenshots are in `ui-review/`. This folder is review evidence, not a
public route or production asset dependency.

## Repeat the browser check

Normal application review continues to use the existing local authentication and
backend configuration. Do not use the fixture settings for real account acceptance.
For the isolated browser test, start Vite in a separate PowerShell terminal:

```powershell
$env:VITE_AUTH_MODE='sqlite'
$env:VITE_API_URL='/api'
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5189
```

Use an isolated Chromium/Edge profile with remote debugging on 9342, then run:

```powershell
node frontend/scripts/ui-polish-browser.mjs after
```

The script creates/disposes its own incognito browser context. It fulfills only
application `/api/` requests with fixtures, never sends them to a database, and
fails if a native alert/confirm/prompt is used. The saved before images must not be
regenerated against the polished styles and described as baseline evidence.

For optional signed-out page checks, start another Vite terminal with:

```powershell
$env:VITE_AUTH_MODE='supabase'
$env:VITE_API_URL='/api'
$env:VITE_SUPABASE_URL='http://127.0.0.1:59999'
$env:VITE_SUPABASE_PUBLISHABLE_KEY='sb_publishable_ui_polish_fixture'
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5190
```

Then set `UI_AUTH_REVIEW=1` for the browser script. These values deliberately do not
connect to Supabase. Do not enter real credentials into this fixture server.

## Remaining evidence gaps

- Authenticated Supabase, real notification delivery, OCR extraction, connected
  Google Calendar and real model acceptance were not run in this UI-only task.
- Calendar browser screenshots cover disconnected state; populated week grids,
  DST-heavy schedules, large routine histories and real-account labels need a
  focused acceptance pass with authorized fixtures/account.
- Keyboard checks are not a full screen-reader or WCAG certification. No manual
  VoiceOver/NVDA, real soft-keyboard, zoom or low-vision acceptance was available.
- Exit animation is deliberately not delayed: Close/Cancel removes the surface
  promptly and retains existing lifecycle semantics. Motion is restrained entrance
  and expansion feedback, not a workflow rewrite.

## Fluidity follow-up

The subsequent interaction pass rechecked these gaps and addressed capture/panel
continuity, closing transitions, pending task feedback and Calendar refresh
retention. See [UI_FLUIDITY.md](UI_FLUIDITY.md) for current results and remaining
limits. The earlier screenshots and staged implementation remain preserved.
