# Repair submission and budget admission — November 3, 2026

The first implementation after the swarm roadmap revision addresses avoidable
repair submissions and opaque budget pauses. It changes no team mode or default,
and leaves existing verification, permission, accounting and continuation gates intact.

## Problem

A program lead could select `record_repairs` through the generic JSON-string
action envelope even though the host already knew the valid candidate, rejected
review, changed files and evidence IDs. In the latest controlled repair, the lead
claimed changes relative to earlier work rather than the latest rejected source.
Host validation correctly rejected those claims, but the extra calls cost usage.
The eventual review paused with only a generic token-or-cost budget error.

## Implementation

- `aawf/repair_protocol.py` defines a strict typed repair function with host-known
  choices. It is advertised only to the program lead when candidate, criteria and
  producer evidence prerequisites exist. The agent supplies its own explanation
  and relevant evidence. No fabricated notes, automatic review or automatic dispatch.
- Known empty file/check lists accept empty arrays; a historical unknown file
  baseline stays unknown. Updated feedback explains the latest-rejection baseline
  and permits honest no-file-change claims supported by new evidence.
- The provider parses the typed action and retains usage on malformed submissions.
  Legacy generic actions remain compatible. All dispatch still passes the repair
  workflow's authoritative permission, provenance, source and coverage checks.
- Failed budget reservations carry numeric diagnostics: request, available tokens
  and cost, shortfalls, blocking dimensions and limiting accounts with spent and
  reserved amounts. Final model admission failures emit `MODEL_BUDGET_BLOCKED`.
  The readable reason travels through existing agent summaries and reports.
- In-flight reservation waits, settlement, retry accounting and overrun stopping
  are unchanged. An estimate is not a charge, and denied admission charges nothing.

The schema follows the existing typed-function approach and the official
[OpenAI function-calling strict-mode requirements](https://developers.openai.com/api/docs/guides/function-calling).
No provider/model settings, token caps or API keys are changed.

## Validation and limitations

`python -m unittest discover -s tests -q` ran **364 tests: 349 passed and 15 opt-in
integration tests skipped**. No Docker integration or live provider test was run
for this change. Nine new regression tests cover the new behavior; existing tests
continue covering continuation and the old transport. The saved checkpoint was
also restored read-only for next-request estimates, with unchanged original
state and an intact audit chain.

Regression coverage includes schema choices/empty sets, historical unknown
baselines, role/prerequisite advertisement, native and legacy parsing, usage on
malformed claims, safe error categories, host rejection of forged references and
stale source, atomic note submission, and no execution caused by history encoding.
Budget cases distinguish token/cost/both failures, child/ancestor limits, concurrent
reservations, no-charge admission failure and readable audit-backed pause reasons.
Existing continuation, accounting, verifier-isolation and full repair-cycle tests
remain part of the offline suite.

No paid API call was made for the implementation itself. A separately authorized
later continuation completed the saved repair in three calls costing [amount omitted],
including formal independent review and host acceptance. It reused accepted repair
notes, so it did not call the new repair function. Real-API acceptance of
the new dynamic schema, fewer rejected actions, and lower total task cost still
need live validation. Dynamic schemas add request bytes and may add provider
processing latency; this is not a demonstrated net token saving. Meaningful
semantic repair and verification remain the agents' responsibility. Historical
pause records are preserved, not rewritten with inferred diagnostics.
