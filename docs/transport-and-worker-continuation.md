# Transport visibility and saved worker-trial continuation

November 17, 2026.

The complementary-evidence trial reached a valid checked lead draft with both
worker investigations retained, then paused during independent review. A verifier
request failed with unknown usage; conservative charging left insufficient room
for the next reservation. This was not evidence that the schedule failed review.
The roughly 33-second interval is consistent with the previous 30-second socket
timeout, but the old trace omitted the subtype. We cannot establish the exact
network cause retrospectively.

## Transport changes

`OpenAIProvider` now records a fixed failure category, request phase (`opening` or
`reading_response`), elapsed seconds and configured socket timeout. Categories
cover timeout, DNS, TLS, reset/refusal/abort, remote disconnect, incomplete reads,
HTTP protocol, response encoding and response JSON decoding, with an unknown
fallback. It never logs arbitrary exception messages, URLs, bodies, keys or task
content through these diagnostics. HTTP rejection diagnostics also receive timing
and phase; existing HTTP error and usage classification remain unchanged.

Use `--request-timeout 90` or `AAWF_REQUEST_TIMEOUT=90` in `.env`. CLI overrides
process environment, which overrides the file. Values must be finite, above zero
and at most 300 seconds. Unset means the existing 30-second provider default.
This is a **socket-operation timeout**, not an overall request deadline. The task's
wall-time budget is separate. Cancellation cannot recall an accepted remote
request; unknown usage is still conservatively charged. No transport retries were
added and no validation or permission boundaries were relaxed.

## Saved finalization

This section describes same-target baseline/complementary finalization. The later
[restricted-investigation extension](recovery-finalization.md) also handles a
missing separate final: it retains the old review and requires a distinct
independent review of the new artifact, without rerunning workers.

The default command performs a read-only preflight without credentials or network:

```powershell
python -m examples.continue_worker_trial runs/saved_trial --max-live-calls 8 --max-cost 1.50 --request-timeout 90
```

Adding `--live` makes paid calls and requires the owner's allowance for these
cumulative limits. The command above alone authorizes or spends nothing.

The runner requires a clean V9 checkpoint with automatic retries disabled, two
completed workers, a checked lead draft that retains their evidence, a closed
recovery state and exactly one unfinished verifier assigned to that draft. It
rejects a changed candidate contract, reduced cumulative budget, completed task,
unclean trace or existing continuation lock. Read-only SQLite access can create
transient WAL coordination sidecars; it does not change events or reports.

Only lead and verifier calls are allowed, sharing an explicit one-to-ten-call
session limit. The lead must finalize the same saved draft; the host prevents
replacement review and final acceptance of a different draft in this focused
path. The reviewer retains its ID, target, history and prior usage and must still
independently inspect evidence. A new failed verdict remains a failed verdict.
Completed workers never restart. No previous side-effecting action is replayed.

The original model, prices and reasoning effort are retained. Timeout defaults
to the saved value (30 seconds for historical manifests without one), or the last
continuation's explicit value. The current `.env` cannot silently override it.
The chosen value is recorded in continuation metadata. For fresh live-worker
trials, the manifest now records even the default timeout explicitly.

Before execution, the runner takes an exclusive lock and rechecks the checkpoint.
Existing JSON, Markdown and HTML reports are archived under
`continuations/NNNN/before`; the original experiment manifest remains unchanged.
New events append to the same audit chain. Reports separate session calls/cost
from cumulative totals and preserve prior uncertain accounting. Interrupted work
still requires the ordinary clean-checkpoint safety checks before another resume.

## Validation and remaining limits

Eight new offline tests cover safe diagnostics and timeout precedence, body-read
failure, successful same-reviewer finalization, preserved event history and
charges, no worker rerun or duplicate draft, another uncertain failure, call-limit
race protection, immutable preflight outputs, lock ownership, changed contracts,
reduced budgets and unclean traces. The scripted finalization passes independent
host acceptance; this is a control, not a live model result.

The full automated suite passed: **632 tests run, 616 passed, 16 optional skips**.
The first targeted run exposed a transport exception multiple-inheritance case
and two test-fixture issues (SQLite sidecars and a misspelled store method); these
were corrected before the passing new-test run and complete suite. No live API
calls were involved. Optional integrations remain untested by this default suite.

The actual saved complementary run passed preflight with its original contract,
workers, draft and reviewer. After separate approval, a live continuation completed
independent review and final acceptance in four calls. Both workers remained
unchanged, the same draft was accepted by the same reviewer, and no new uncertain
request occurred. The first resumed review request took about 36 seconds, within
the explicit 90-second socket timeout. Prior uncertain accounting remains charged.

This validates one saved continuation. A longer timeout cannot guarantee completion
or prevent network failures, and the original failure's precise subtype remains
unknown. The previous strict peer-influence metric and its historical false result
are unchanged. [Broader collaboration observations](collaboration-reporting.md)
now report explicit read order, report citations and candidate changes without
automatically inferring confirmation or causality.
