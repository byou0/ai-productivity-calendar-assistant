# UI fluidity follow-up

Continues `UI_POLISH.md` on `experimental/frontend-new`. All previously staged
work was preserved. This pass adds unstaged changes; it does not stage, commit,
merge, deploy, alter the design study, or change hosted data.

## Rechecked audit findings

| Finding | Verified behavior and disposition |
| --- | --- |
| Abrupt capture collapse / lost transcript position | Confirmed: inactive ChatPage returned null. Retain its DOM inside an inert, animated grid disclosure; inactive polling still stops. Scroll events while hidden no longer overwrite the saved position. Explicit Clear/expiry and account teardown retain existing behavior. |
| Ask AI continuity during responsive mode changes | Confirmed: effect always closed/reopened the dialog. Only change native dialog mode when required; retain transcript and restore the previously focused control across the desktop/modal boundary. |
| Closing panel/popover animation | Added CSS discrete display/top-layer exits with immediate inert/aria-hidden state and pointer exclusion. Rapid reversal requires no timers, delayed callbacks or cloned controls. Older engines close immediately. |
| Calendar content flicker while refreshing | Confirmed: refresh was part of the visible-data key. Retain data for the same account/calendar/date during reload and failure; changing date/calendar or disconnecting hides it. Keep pagination tied to the exact fresh query. |
| Calendar density / tablet toolbar space | Rechecked with connected, all-day and timed synthetic events. Increased small time/event labels to 10-11px; organized tablet toolbar groups into natural rows. Week scroll and event semantics are unchanged. Overlapping/DST-heavy live calendars remain unverified. |
| Task pending feedback / repeated interactions | Existing synchronous request lock already prevents duplicates. Added a busy-row treatment and progress ring. Three immediate completion clicks were verified to produce one PATCH. No artificial minimum busy duration. |
| Routine and notification refresh | Routines already preserve loaded rows; notifications already preserve their loaded data and errors. Kept these patterns. Notification DOM now remains available for exit, but is hidden and inert immediately when closed. |
| Errors resetting input | Existing editor behavior preserves drafts and failed-deletion records; regression checks still pass. No new reset or retry mechanism introduced. |
| Confirmation closing before execution finishes | A confirmation authorizes a request; it is not its receipt. Kept immediate decision resolution and existing busy/editor/action-result presentation. Delaying consequential-dialog unmount solely for an exit animation is intentionally deferred to avoid stale controls, delayed authorization or changed focus guarantees. |
| Settings and live-service acceptance | Settings remains the intentional disabled Soon entry. No new settings/theme selector or service integration was added. |

## Motion foundation

Shared tokens in `src/ui-polish.css`:

- `--motion-feedback`: 120ms for small feedback/menu fades.
- `--motion-panel`: 200ms for panels and receipts.
- `--motion-layout`: 240ms for capture disclosure and desktop assistant space.
- Existing `--motion-fast` / `--motion-enter` alias these shared values.
- `--ease-ui` for entrance/settling; `--ease-exit` for leaving.

Transforms/opacity handle panels, popovers, menus and receipts. Capture uses an
explicit grid-track transition for height continuity, without measuring content in
JavaScript. Desktop assistant space transitions its existing margin; no routing or
layout structure is replaced. Reduced motion removes transitions and animation;
the pending ring remains a static busy indicator with aria-busy semantics.

Native file/select/date controls are preserved. Modal editors that unmount on save,
and immediately dismissed named receipts, still disappear promptly; this pass does
not introduce a generic delayed-unmount system. No animation gates an API write.

## Changed implementation

- `App.jsx`, `QuickCapturePanel.jsx`, `ChatPage.jsx`: retained inactive transcript
  presentation, inert collapse and immediate scroll restoration. The temporary
  conversation and persistent conversation remain independent.
- `AssistantSurface.jsx`: avoid unnecessary dialog reopens, preserve focused control,
  and make inactive/closing content inert and hidden to assistive technology.
- `NotificationCenter.jsx`: retain a hidden/inert panel for CSS exit transitions.
- `ItemList.jsx`: expose row busy state and a lightweight pending ring.
- `CalendarPage.jsx`: scoped view retention and nonblocking refresh/failure feedback.
- `ui-polish.css`: shared motion, Calendar readability and tablet toolbar refinement.
- `specs/ui-foundations.test.js`: inactive temporary-chat and pending-row tests.
- `scripts/ui-polish-browser.mjs`: opt-in fluidity fixtures and assertions.

## Verification

```powershell
npm --prefix frontend run test:auth
npm --prefix frontend run lint
npm --prefix frontend run build
$env:UI_REVIEW_DIR='frontend/ui-review/fluidity'
$env:UI_FLUIDITY_REVIEW='1'
node frontend/scripts/ui-polish-browser.mjs after
git diff --check
```

109 frontend tests passed. Lint and production build passed. This JavaScript
frontend has no separate typecheck command. Backend tests were not rerun because
no backend or API contract changed.

The browser runner uses the real App, a fresh browser context and intercepted
synthetic API replies. Interception starts before application navigation. It does
not bypass a hosted authentication boundary or contact a real provider/backend.
Use the local fixture-server instructions in `UI_POLISH.md` (Vite 5189, Chromium
CDP 9342). `UI_AUTH_REVIEW=1` additionally checks placeholder-auth pages on 5190;
that optional pass also succeeded during this task.

Verified:

- Seven workspace routes at 1440, 820, 390 and 360 CSS px, including short height.
- Repeated capture collapse/reopen retains the same transcript node, draft and
  scroll; navigation and pending approvals remain intact.
- Repeated Ask AI close/reopen, including real pointer reopening during exit;
  responsive modal conversion retains composer focus.
- Closed capture, assistant and notification content is inert immediately.
- Cancel/discard, Tab wrap, Escape, caller unmount, account change and stale
  confirmation cancellation retain their previous regression coverage.
- Failed deletion retains the record; an explicitly requested retry succeeds using
  only mocked transport. No real records are removed.
- Three immediate task clicks produce one pending request, with visible feedback.
- Calendar same-view refresh and synthetic 503 retain events. Changing date while
  the response is held hides previous-date events. Successful refresh recovers.
- Connected Calendar schedule/week views, all-day and timed events, mobile
  horizontal containment, and actual mobile-menu pointer navigation.
- Reduced-motion transitions are disabled. Existing authorization/selection/receipt
  tests remain green. No new Calendar write path was added.

## Review evidence

All new images are isolated under `ui-review/fluidity/`; previous staged screenshots
were not overwritten. Representative screenshots:

- [Repeated panel reversal](ui-review/fluidity/after-rapid-panel-reversal.png)
- [Pending task](ui-review/fluidity/after-task-saving.png)
- [Calendar refresh pending](ui-review/fluidity/after-calendar-refresh-pending.png)
- [Calendar refresh failed, agenda retained](ui-review/fluidity/after-calendar-refresh-failed.png)
- [Connected week view](ui-review/fluidity/after-calendar-week-connected.png)
- [Phone week view](ui-review/fluidity/after-calendar-week-mobile.png)

Screenshots document settled states, not animation quality by themselves. The
interruption, focus, inertia and continuity assertions are browser checks. No
production visual replacement or preview dependency was introduced.

## Still deferred / evidence gaps

- Real authenticated Supabase, live Calendar/provider results, actual OCR/model
  requests and native notification delivery were not exercised in this UI task.
- No VoiceOver/NVDA, real mobile soft keyboard, high zoom or full contrast audit.
- Heavy overlapping Calendar schedules, large routine histories and real-account
  labels still merit a dedicated acceptance session. Existing DST/date-only unit
  fixtures pass; these browser fixtures use December 18, 2026.
- Exit transition appearance depends on modern CSS support; functional fallback is
  immediate close. No dependency/polyfill was added for cosmetic parity.
- Unmounting editors and toast-like save receipts remain immediate, as explained
  above. This preserves safe result/focus semantics rather than adding a timer.

No regression was observed in the executed checks. No claim of production or
live-service verification is made. Final artifact cleanup remains intentionally
unperformed.
