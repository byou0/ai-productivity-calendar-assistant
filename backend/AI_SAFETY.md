# AI interaction safety

Chat and Quick Capture use the shared Responses adapter in `ai/provider.py`.
`ai/safety.py` supplies interaction boundaries at developer-instruction priority,
before the existing productivity instructions. The policy remains present during
tool continuations and final summaries. It covers harmful assistance (including
turning harmful intent into a schedule), privacy and credentials, prompt injection,
supportive responses to distress, and uncertainty in high-stakes advice. Harmless
learning, defensive work and normal capture should remain available.

Refusals should be brief, respectful and offer a safe alternative. Users can
continue in the same conversation. Native provider refusals receive a readable
fallback rather than an empty-reply error.

These are model-facing behavioral safeguards, not a deterministic content filter
or a guarantee against jailbreaks. No keyword blacklist, paid moderation service,
account punishment, new conversation logging or additional user confirmation was
introduced. Existing authentication, authorization and action-approval controls
remain independent and unchanged. Screenshot extraction has its own existing
untrusted-input instructions; this change does not add a separate OCR classifier.

## Verification

Run without paid provider requests:

```text
python -m unittest backend.postgres.tests.test_interaction_safety
```

The mocked tests verify instruction priority and delivery, continuation/summary
coverage, native refusal presentation, and benign follow-up handling. They do
**not** measure real model refusal quality. Before release, a separately authorized
model evaluation should cover harmful scheduling, credential requests, malicious
saved content, impersonation, distress, benign security study and ordinary capture.
Check both inappropriate compliance and over-refusal; never use real secrets or
perform external mutations for these checks. Changing model instructions requires
the backend to restart/redeploy, not a database migration.
