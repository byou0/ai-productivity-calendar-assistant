# Screenshot import

Quick Capture → Import screenshot works in SQLite and authenticated PostgreSQL modes. OpenAI returns reviewable drafts; extraction never creates workspace resources.

## Images and configuration

- PNG, JPEG and WebP, at most 5 MB, 20 megapixels, one frame. Pillow rejects corrupt/unsupported/animated images before the provider call and re-encodes in memory to strip metadata.
- No backend image files or upload directory. The browser preview stays in memory; tab session storage contains extracted drafts, not images.
- Backend `OPENAI_API_KEY`; optional `OPENAI_VISION_MODEL` overrides `OPENAI_MODEL`. The model must support images and structured outputs. No credentials belong in React.
- Provider timeout: 60 seconds, no automatic extraction retries, `store=False`. This feature does not log image content or extracted text.

## Contracts

All PostgreSQL endpoints require the existing verified Supabase bearer token. The centralized frontend transport attaches it. Owner predicates and forced RLS apply to receipts, conversations, actions, captures and created resources. No SQLite fallback.

- `POST /screenshot-import/extract?timezone=America/New_York`: `{image_base64, context}` → `{suggestions, warnings}`, at most 30. Review tasks, notes, events and scheduled/passive routines. Inferred dates are labeled; missing details remain editable.
- `POST /screenshot-import/batches?timezone=America/New_York`: `{conversation_id, request_id, batch: {proposals}}`. At most 20 actions including attached reminders. Validate independently; keep valid items reviewable and list rejected items with field errors. Nothing executes before confirmation.
- `POST /screenshot-import/batches/{conversation_id}/respond`: existing `MessageCreate` with persisted interaction/control IDs, stable client message ID and optional creation choices (title edits/exclusions). Reuses Chat confirmation, journals, Calendar conflicts and Undo. Excluding a parent excludes its attached reminders.
- `POST /screenshot-import/batches/{conversation_id}/turns/{turn_id}/retry`: `{retry_request_id}`. Recover recorded unfinished Calendar operations, without restaging or invoking extraction. Successful actions do not repeat.
- `POST /screenshot-import/tasks?timezone=America/New_York`: legacy `{request_id, item: ItemCreate}` task-save recovery. Receipt and creation are atomic; same key/body returns the original result, changed details return 409.

PostgreSQL reuses `app.screenshot_task_imports` from migration 0001 and its forced RLS from 0002. **No new migration or privileges required.** Owner-scoped receipts bind request IDs to the conversation, reviewed content fingerprint and timezone. Reviews cannot attach to unrelated conversations. SQLite retains its existing receipt/services.

Reviewed items share a source capture retaining extracted excerpts. Exact task/routine windows remain in descriptions and review metadata, not fake Calendar reservations. Notes remain notes. Recurrence uses existing validators and anchors. Calendar series remain unsupported; no silent substitution of a single event.

Confirmed local actions execute transactionally. Calendar writes use independent idempotency and recovery; no cross-service atomicity is claimed. Each outcome stays visible. Supported Undo uses persisted journal snapshots.

## Recovery and limits

Drafts, pending review bodies and confirmation request IDs persist in tab session storage, namespaced by authenticated account. SQLite retains its local key. Delayed extraction cannot write after account switching. Images are not restored across refreshes.

Reviews use temporary conversations and the normal 24-hour inactivity lifecycle. Expired/retired/import-archived conversations cannot execute stale controls, retries or Undo. Expiration preserves created workspace resources. Complete review/Undo within that window; inspect the workspace before starting a new import after an uncertain expired save.

Notification choices and delivery are supported after migration 0005 and dedicated worker startup (see NOTIFICATIONS.md). Explicit date-only/timed reminders attached to tasks or notes remain distinct from delivery state. No new paid infrastructure.

## Verification

Use `TEST_POSTGRES_ADMIN_URL` only for disposable local PostgreSQL: fixtures create/drop their own generated database/roles, never Supabase. Mock OpenAI and Google.

```powershell
backend\.venv\Scripts\python.exe -m unittest backend.postgres.tests.test_screenshot_postgres -v
backend\.venv\Scripts\python.exe -m unittest discover -s backend/postgres/tests -t .
# SQLite checks: DATABASE_URL must be empty in the test process.
backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests
backend\.venv\Scripts\python.exe -m unittest discover -s tests -p test_screenshot_import.py
cd frontend
node --test tests/*.test.js specs/*.test.js
npm.cmd run lint
npm.cmd run build
```

## Manual acceptance

1. Restart backend/frontend and sign in. Overview → Quick Capture → Import screenshot.
2. Extract a synthetic assignment/reference-note image. Verify nothing was saved. Correct classification/dates and check each review box.
3. Review included items; edit a title/exclude an item; confirm. Verify task/note and attached reminder. Refresh, verify no duplicates, and try supported Undo.
4. Stage another review and cancel. Try corrupt/oversized files and missing dates. Verify clear feedback and no unintended creations.
5. Leave drafts, switch accounts: the second account must not see them. Return to restore the original account's tab session.
6. Live event acceptance requires an explicitly authorized test calendar. Automated tests do not mutate Google.

Real sign-in, image-recognition quality and live Calendar operations remain manual acceptance checks. Mocked tests verify contracts and persistence, not recognition accuracy.
