# Peer waits and stable agent names

Implemented November 4, 2026.

An active `wait` now returns when a selected peer finishes, publishes a new
artifact the waiting agent is allowed to see, or the waiting agent receives a
message. Previously, only peer completion released the wait. Agents could send
useful findings and then wait on each other's completion until the run deadline.

The result includes `wake_reason`. A notification means inspect new information;
it does not mean the peer has finished. Messages remain in the recipient mailbox
until its next delivered context. Information arriving during a model request,
before the wait action is registered, also releases that wait.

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

Full offline suite: **476 tests, 460 passed and 16 skipped**. These checks do not
establish real-model swarm usefulness or guarantee completion within any budget.
Agents can still make poor decisions after a corrective response. Publication
and attribution guidance and separately budgeted live validation remain open.

Restart the GUI server to load the code, then use **Continue** on a saved paused
run. Continuing retains its work and cumulative accounting. Review total limits
before submitting; this change does not automatically resume or increase budgets.
