# Peer waits and stable agent names

Implemented November 4, 2026.

An active solver-peer `wait` now returns when a selected peer finishes, publishes a new
artifact the waiting agent is allowed to see, or the waiting agent receives a
message. Previously, only peer completion released the wait. Agents could send
useful findings and then wait on each other's completion until the run deadline.

The result includes `wake_reason`. A notification means inspect new information;
it does not mean the peer has finished. Messages remain in the recipient mailbox
until its next delivered context. Information arriving during a model request,
before the wait action is registered, also releases that wait.

### Verification timing correction — November 4, 2026

The initial progress-wake implementation also woke a lead on a verifier's notes,
before its formal verdict. That allowed the lead to start revising a candidate
while its review was still running. If the original subsequently passed, the new
revision still needed another review and could exhaust lifetime reviewer capacity.

Verifier-only waits now return on reviewer termination, not preliminary artifacts
or unrelated messages. Mixed waits still allow progress from solver targets, but
ignore reviewer artifact notifications. Messages remain queued for normal delivery.
Termination is not approval: failed, cancelled, blocked or paused reviewers may
have no verdict. Wait results include review status only for visible candidates.

The lead receives a list of its exact reviewed candidates and guidance to complete
with the chosen ID. Publishing a substantive revision remains allowed and requires
fresh review. No approval transfers, automatic rollback, extra reviewers or budget
increases occur. Review-capacity guidance discourages reviewing placeholders unless
intermediate review is part of the task. Reports and the GUI distinguish candidate
review history from run completion and show which artifact each verdict covers.

Eight additional tests cover notes/messages before and during review waits, mixed
waits, missing verdicts, completed reviews, visibility, cancellation/concurrency,
new revisions and report presentation. An event-gated real-controller test holds
the verifier between notes and verdict and checks that the lead makes no extra
model calls. Passed, failed and unresolved verdicts are exercised. A mutation
check restoring early wakes makes this regression fail, confirming that it catches
the timing defect. These tests use scripted providers and spend no API credit.

Validation for this correction: **77 targeted tests passed**, including all 17
peer/reviewer-wait tests. The full suite exercised 484 tests: on the second run,
467 passed, 16 skipped, and one local HTTP test errored with Windows connection
abort 10053. The same HTTP rejection instability was reproduced on the unchanged
published baseline (two errors across 24 repeated checks). This remains a separate
test/server reliability follow-up; a completely clean full-suite run is not claimed.
JavaScript syntax, existing form controls and agent-label checks passed.

The host rejects a closed circular wait with guidance to read available findings,
produce a bounded contribution and complete, or report a concrete blocker. A
wait-for-any group with another active target is allowed. Waiting releases the
solver concurrency permit; cancellation cleans up notification tasks without
cancelling peers. There is no timer-based model polling.

Visibility and messaging policies still apply. Notifications never create or
restart agents, and existing turn, token, dollar and wall-time limits still apply.
Independent verifiers remain outside solver messaging. Wait transitions and cycle
rejections appear in the audit trace, dashboard and human-readable report.

## Agent identity

The host assigns **Lead**, **Worker 1**, **Worker 2**, **Verifier 1**, and so on,
numbered within each role. Agents see their own label and labels for authorized
peers, including message sender/recipient labels. Instructions ask them to use
these exact names rather than relative phrases such as "the second worker".

Opaque agent IDs remain authoritative for action routing. Labels do not grant
access or reveal hidden roster rows. The dashboard, offline trace and report use
the same naming rule. Historical records without labels receive deterministic
fallback labels; continuation gives agents those labels in new context. Existing
model-written prose is preserved, so old ambiguous wording is not rewritten.

## Validation and limits

Nine regression tests cover notifications before and during waits, avoiding
repeated old-message wakeups, visible and hidden artifacts, closed cycles and
external progress paths, concurrency/cancellation, legacy continuation and labels.
A free scripted end-to-end team completes peer handoff, independent verification
and host acceptance with intact accounting and audit history.

Initial implementation suite: **476 tests, 460 passed and 16 skipped**. These checks do not
establish real-model swarm usefulness or guarantee completion within any budget.
Agents can still make poor decisions after a corrective response. Publication
and attribution guidance and separately budgeted live validation remain open.

Restart the GUI server to load the code, then use **Continue** on a saved paused
run. Continuing retains its work and cumulative accounting. Review total limits
before submitting; this change does not automatically resume or increase budgets.
