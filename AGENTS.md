# Project agent guidance

Inspect the current code and the user's requested scope before selecting skills.
Use the smallest relevant set, not every installed skill. Read each selected
`SKILL.md` before applying it; load supporting references as needed. Briefly name
the selected skills when starting work. Explicit user instructions take precedence
over skill advice, and a skill does not expand the authorized task.

## Skill selection

| Work | Select when relevant |
| --- | --- |
| Any UI implementation or review, including small styling fixes | `senior-frontend` is required. Reuse existing components/tokens and verify in a real browser; disclose any browser checks you could not perform. |
| React components, hooks, composition, data fetching or performance | `react-patterns` for structure; `react-best-practices` for rendering, fetching and performance. Apply React/Vite guidance; do not introduce Next.js assumptions. |
| Loading, empty, error, offline, pending or long-content behavior | `ui-states`. Include recovery, keyboard access and partial failures where relevant. |
| New visual direction or a requested layout/design improvement | `frontend-design` for direction; `ui-ux-pro-max` for focused design/accessibility guidance. Preserve the existing design during functional fixes. |
| Frontend requests, cancellation, stale data or duplicate submissions | `frontend-api-integration-patterns`. Reuse centralized API helpers. |
| Request/response schema changes or frontend/backend compatibility | `api-contract-testing`. Check both consumers and providers. |
| Python tests, fixtures, mocks or backend regression coverage | `python-testing-patterns`. Preserve the existing test framework; examples do not justify migrating to pytest. |
| OAuth, sessions, identity, authentication or authorization | `auth-implementation-patterns`. Distinguish the local-development account model from actual user isolation. |
| Explicit security guidance, audit or secure-by-default coding request | `security-best-practices`. Do not invoke a full security workflow for ordinary debugging. |
| External API throttling, 429s, transient 5xx errors or backoff | `api-rate-limit-handler`. Preserve bounded retries and mutation idempotency; distinguish provider rate limits from agent tool budgets. |
| Browser acceptance tests or reproducing an interactive failure | `browser-automation`. Reuse available tooling, isolate test data and verify observed outcomes. |
| Requested code, diff, branch, commit or pre-merge review | `code-reviewer` is required. Scope the review and verify concrete failure scenarios. |
| Deeper behavioral, concurrency or regression investigation | `bug-hunter` when its structured investigation is warranted or explicitly requested. Default to one scan-only pass; a review does not authorize fixes or commits. |
| PostgreSQL/Supabase schema, migrations, policies or query diagnostics | `supabase-postgres-best-practices` before relevant work. PostgreSQL serves authenticated workspaces; SQLite remains a local-development option. Keep backend-specific changes in their respective persistence implementations. |

Combine skills only where concerns overlap. For example, a Chat retry bug may
need UI, API integration and contract/testing guidance; it does not automatically
need a visual redesign, security audit or repository-wide bug hunt.

## Project boundaries

- Modify the root `README.md` only when explicitly requested; preserve its EGR404
  requirements, verified project facts, and reproducible setup instructions.
- Preserve the React/Vite and FastAPI architecture, authenticated PostgreSQL mode,
  and SQLite development compatibility. Reuse shared services,
  repositories, editors and API helpers rather than creating parallel workflows.
- Protect conversation identity, persisted questions, action journals, revisions,
  confirmations and Edit/Undo behavior. Never silently replay successful mutations.
- Use synthetic records and mocked OpenAI/Google calls for automated tests.
  Live account changes require authorization within the task's scope.
- Run checks appropriate to the change and report what actually ran, including
  any limits on browser or live-service verification.
- Skill examples do not authorize new dependencies, framework migrations,
  destructive operations or unrelated refactoring.
- Do not commit, push or create a PR unless explicitly requested.

Project skills live in `.agents/skills/`. `security-best-practices` and `bug-hunter`
are currently user-level installations; verify availability on another developer's
machine rather than assuming they are bundled with this repository.
