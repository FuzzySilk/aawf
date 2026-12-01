# Pausing and continuing AAWF runs

Use **Pause run** to stop a GUI task. After calls settle, its files, artifacts,
agent identities, recent histories, mailboxes, pending messages, usage and limits
are saved in an audited checkpoint. Token, dollar, turn or time exhaustion also
pauses the task. Select it in Recent runs and choose **Continue run**.

The form uses **total limits**, not additional credits. A task that has spent
[amount omitted] and is continued with a [amount omitted] limit has [amount omitted] remaining. Token, tool-call,
per-agent turn and lifetime agent counts are retained. Active time accumulates
across segments; paused time does not count. Increasing the global token/dollar
allowance adds that increase to existing child allowances, still bounded by the
shared ancestor ledger. No cumulative limit can decrease during continuation.
Output size and malformed-response retry settings can be adjusted separately.

Continuation preserves the task ID and original run directory. Completed agents
and completed reviews are retained. Unfinished agents make new decisions using
saved context; the controller does not replay their last tool invocation. A
blocked verifier can continue its assigned review; a completed failed review is
not erased. Revised candidates still need fresh independent verification.

On continuation, resumed agents receive a current summary and the whole restored
roster is recorded before any model call. Old stop reasons remain labeled as
historical in `last_result`; old wait results and audit records are preserved.
The OpenAI adapter does not attach a pre-pause action/result as the newest native
tool exchange on the first resumed decision. It still supplies the saved history
and current context. After a new action, normal call/result presentation resumes.

History entries that predate the latest continuation are marked
`before_continuation`. Resumed agents also receive `recovery_state` on every turn,
not only the first: current lifetime capacity, remaining budget/turns and changed
limits. This survives replacement of `last_result` by a normal action result and
is available through `read_context`. Newly created reviewers do not receive another
agent's recovery history. Positive slot counts do not guarantee affordability or
permission; all ordinary gates still apply. A historical model-authored blocker
does not establish that the host's current capacity is exhausted.

This makes recovery state clearer; it does not force an agent to continue or
guarantee that a model reasons correctly about the limits. Original audit events
and saved outcomes remain intact. Restoring a checkpoint does not mutate the
caller-supplied checkpoint object or write audit events during preflight.

Repeated verification requests reuse an existing active or completed reviewer.
If the assigned reviewer is paused or budget-exhausted, another request pauses
the requester for host continuation rather than creating a replacement with fresh
turns and an additional lifetime slot. Increase the relevant total limits and
continue the saved run. Explicit cancellation and failed-agent recovery retain
their existing behavior; completed failed reviews are never cleared by retrying.

Review feedback distinguishes verifier-authored evidence from its reviewed
candidate. If the lead accidentally selects a review note as a final deliverable,
completion still fails, but feedback points back to the candidate for inspection.
The host does not automatically substitute an artifact or approve the review note.
See [continuation and review coordination](review-coordination.md).

Enable **Build & test a Python program** if the task requires Python execution.
The host only adds the two fixed Docker tools, retaining all other permissions.
Source-bound review/test gates apply after this upgrade. A prior passing review
does not bypass current final-source checks. Once enabled, the Python verification
requirement cannot be removed during continuation. The GUI rejects the explicit
test-execution wording used by the to-do task in file-only mode before API spending.
This is a narrow configuration hint, not a general natural-language classifier.

Browser preferences remember the goal, criteria and selected settings locally.
Run state lives in SQLite, not browser storage. Closing the tab does not pause an
active run. Gracefully shutting down the server pauses it. Restarting the server
does not automatically resume or spend API credits. Current .env provider/model
settings are used on continuation; previously recorded charges remain unchanged.
Dollar amounts are accounted estimates, not a reconciliation with provider invoices.

### Explaining admission failures — November 3, 2026

When a model request cannot fit, the agent summary and readable run report show
its required token/dollar reservation, remaining headroom and shortfall. A
`MODEL_BUDGET_BLOCKED` audit event also records the blocking limits and accounts,
including already spent and in-flight reserved amounts. This helps distinguish
an undersized child allocation, a shared ancestor limit and a prior overrun.

These are conservative admission estimates, not billed usage or the price to
finish the task. Token and dollar limits are independent; raising only one may
leave the other blocking. No limits increase automatically. A request blocked
only by unsettled concurrent calls still waits for settlement and retries
admission without spending a model turn. Failed admission adds no usage charge.
Old pause records retain their original wording; new diagnostics are not
invented retroactively. See [validation and limits](repair-admission-2026-11-03.md).

## Recovery limits

- V3 communication policy and limits are immutable across continuation. Delivery
  and canonical-byte usage are reconstructed from audited message records; reading
  messages or restarting does not refund them. See [communication policies](communication-policies.md).
- V2 role usage counts all saved agents, including completed/cancelled ones.
  Solver permits/queues are reconstructed empty after a clean pause; no model
  or tool action is replayed merely to restore concurrency. Role pools remain
  immutable even when the global budget increases. See [execution admission](execution-admission.md).
- Explicit [versioned organization settings](organization.md) are immutable for
  a saved run. Continuing may increase ordinary budgets but cannot change or
  remove that contract. Older runs without it retain legacy interpretation.
- Newly captured [worker regression baselines](worker-regressions.md) and their
  actor/source/environment-bound results survive clean continuation. Unchanged
  completed checks can be reused; interrupted checks need another execution.
  Old handoffs without baselines are not automatically backfilled or regraded.
- Checkpoints are written after orderly stop and settled accounting, not after
  every instruction. Unclean process crashes with an unknown action outcome are
  refused. Files and traces remain available for investigation.
- Interrupted API calls with unknown usage retain their full conservative charge.
  An accounting overrun or unsettled reservation blocks continuation.
- A failed external tool whose effects may have happened blocks continuation.
  Confined file operations and disposable sandbox runs can be inspected again;
  they are never automatically replayed. This is not an exactly-once guarantee
  for decisions an LLM independently chooses later.
- Pre-checkpoint runs can be imported only when they stopped cleanly and their
  usage can be reconstructed exactly. Older lead-plus-verifier runs qualify;
  older worker runs with unrecorded custom child budgets are refused.
- Scripted demo continuation is not exposed in the dashboard. The resume UI is
  for supported live tasks, including file/Python, research and artifact-only
  workflows. There is no general-purpose `aawf resume` command. Specialized
  experiment runners support explicitly bounded continuation with their own
  matching host contracts; see below.
- Use one dashboard writer per run directory. Multi-process and remote hosting
  require additional locking and authentication work.

Regression coverage includes preserved IDs/history/accounting across restart,
no automatic duplicate tool calls, inherited review results, uncertain API usage,
legacy ledger reconstruction, audit failures, incomplete checkpoints, ambiguous
external actions, cumulative limits and role-specific verifier feedback.

V4 exploration also preserves each worker's full objective and declared approach.
Completed attempt submissions remain in the audit store; completed workers do not
run again. Changing approaches or strategy requires a new run. Restoration rejects
missing, duplicate or inconsistent exploration assignments.

Preset selections resolve to a saved organization and remain unchanged on resume.
Explicit artifacts-only execution is also immutable: enabling Python or other
shared tools requires a new run. Existing runs retain their original capabilities.

## Specialized experiment continuation

Some experiments supply custom candidate/acceptance contracts that the ordinary
dashboard does not install. Use their matching runner rather than attempting to
resume them as a generic task:

- `examples.continue_recovery_probe`: bounded lead calls or explicit finalization
  of the focused recovery probe; see [V9 recovery](simple-recovery.md).
- `examples.continue_worker_trial`: finalization of a saved checked live-worker
  draft with its unfinished assigned reviewer; see [transport and continuation](transport-and-worker-continuation.md).

Both default to read-only preflight; `--live` enables paid execution within the
explicit shared call and cumulative dollar caps. They retain original model
settings, unlike the general GUI's use of current provider configuration. The
worker-trial runner also preserves or explicitly overrides the saved socket
timeout. Neither restarts completed workers, refunds uncertain usage or weakens
the original acceptance contract. Completed examples are historical results and
cannot be resumed again. These scripts are available from the source checkout.

## An interrupted edit with a pending peer call

When the dashboard can verify the saved file against the write intent and identify all pending peer model requests, open the interrupted run and choose **Settle pending call** and select the worker. Settle the requests in any order, including after closing and reopening the dashboard. The run stays interrupted until the last one is settled. Use the provider's reported total tokens and cost with a short receipt reference, or explicitly charge the full reservation as uncertain. Use a reference you can safely keep in the run trace.

Each partial settlement saves its charge and the remaining reservations together. The final settlement saves its charge with the continuation checkpoint. Submitting the same settlement again returns its existing outcome. Conflicting amounts or changed file contents require inspection. Once the run is eligible, choose **Continue** to resume the same team. If the editor repeats the identical recovered action, the host checks the file digest and acknowledges the existing change. Read-only turns and saved checkpoints preserve that protection until a fresh mutation to that path succeeds. An overrun remains recorded and blocks automatic continuation.
