# Screenshot import

Quick Capture > Import screenshot accepts PNG, JPEG or WebP up to 5 MB and 20 megapixels. Clicking Extract details sends the image to OpenAI. Extracted tasks/events are drafts; no records are created until the user reviews and saves an individual suggestion.

The backend reads the existing root .env OPENAI_API_KEY. Optional OPENAI_VISION_MODEL overrides OPENAI_MODEL for extraction. The selected model must support image inputs and strict structured outputs. Do not put credentials in frontend code. No new frontend dependencies are required. Install backend/requirements.txt; Pillow validates and normalizes images before sending them.

## Contracts

POST /screenshot-import/extract takes {image_base64, context}. It returns {suggestions, warnings}; missing source information stays null. At most 30 suggestions. No automatic extraction retries. Metadata is stripped by reencoding. Source images are not stored by this feature on the backend or in browser session storage.

POST /screenshot-import/tasks?timezone=America/New_York takes {request_id: UUID, item: ItemCreate}. Task creation and the request receipt share a SQLite transaction. Repeating the exact request returns its original result. Reusing a key with different details returns 409. This additive receipt table is initialized at startup. Existing task mutation/organization logic is reused.

Events use the existing CalendarEventEditor and Google Calendar write endpoints, including calendar selection, validation and idempotency keys. All-day extraction end dates are inclusive; the editor converts to Google's exclusive end. Timed events require both start and end. Foreign source timezone times are cleared with an explicit conversion warning; the user enters local times. Recurrence is preserved as descriptive text with a manual-setup warning, not expanded into guessed occurrences.

Drafts and pending save requests are retained in session storage in the same browser tab. Exact pending keys/bodies survive reload. Closing the tab clears this recovery data according to browser session behavior. A new extraction is blocked while a save is unresolved. Each suggestion saves separately; partial success is displayed per suggestion.

This extends the project's existing local-development account model. It does not add user authentication or multi-user isolation.

## Verification performed

- Python unittest: five test methods cover draft-only extraction, corrupt images, incomplete/empty/invalid model output, invalid task dates/types, and same-key retries/conflicts against temporary SQLite.
- JavaScript checks: draft initialization, missing event times, invalid dates, DST gap validation and source timezone warnings.
- Vite production build and ESLint on changed JavaScript files pass.
- OpenAI and Google calls were not exercised live. Browser automation could not run: no functional Chromium executable; browser download returned HTTP 403.

From project root:

    python -m unittest discover -s tests -p test_screenshot_import.py -v
    npm.cmd --prefix frontend run build

The JavaScript test expects America/New_York. On PowerShell:

    $env:TZ = 'America/New_York'
    node tests/screenshot_utils.mjs
    Remove-Item Env:TZ

## Local acceptance checklist

1. Restart backend and refresh frontend. Open Overview > Quick Capture > Import screenshot.
2. Upload a synthetic screenshot saying 'Test lab due December 4, 2026'. Extract; verify no task exists yet.
3. Edit the draft title/date, check its review box, save once. Verify the Tasks list updates.
4. Upload a synthetic flyer with explicit event start/end and year. Review in the calendar editor, choose the calendar, save once. Verify Calendar updates.
5. Try unreadable text, a corrupt image, and an event missing its end time. Ensure clear errors or editable missing fields and no automatic saves.
6. Reload with unsaved drafts. Reopen import; ensure drafts remain. For an interrupted save, use Retry rather than start a separate import.
7. Check a narrow/mobile viewport and keyboard navigation. Confirm existing Quick Capture chat/manual entry and ordinary calendar editing still work.
