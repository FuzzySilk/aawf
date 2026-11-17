# Simplified recovery actions (V9)

Implemented November 16, 2026. Experimental and opt-in. A controlled recovery
completed with a live lead/reviewer and scripted workers on November 17; broader
live-worker recovery remains unproven. V1–V8 behavior and existing saved runs retain
their interfaces. Dated trials and their earlier failures are preserved below.

Two live recovery trials failed while the lead confused plans, candidates and
recovery bookkeeping. V9 moves mechanical recording and checking into the host;
the lead chooses its investigation and supplies reasoning and actual work. It
builds on [bounded recovery](lead-recovery.md), without restarting workers or
relaxing verification.

## Enable it

In the GUI, choose an exploration preset, enable **Artifacts only**, and select
**Use simplified recovery actions (experimental; includes lead recovery)**.
Preview CLI configuration without API spending:

```powershell
python -m aawf run "Your objective" --preset collaborative_swarm --artifact-only --simple-recovery --preview
```

Embedding applications can use `OrganizationV9`; preset requests accept
`team.simple_recovery: true`. This includes lead recovery, progress cards,
investigation accounts and reserved final-review capacity. Budgets stay unchanged.
Explicitly disabling an included feature is rejected. Old runs cannot silently
switch organization version during continuation.

Automatic checking requires an embedding application's `CandidateContract`.
The generic GUI does not invent a checker for arbitrary goals. Without that
contract, recovery choice/closure remain available but `submit_candidate` is not
advertised; ordinary task artifacts retain their original acceptance path.
Programming and web research retain their interfaces. V9 currently supports
artifact-only exploration.

## Explicit actions

| Action | Agent supplies | Host does |
| --- | --- | --- |
| `choose_recovery` | Worker ID, current state token, reuse/follow-up/pause choice, rationale, intended change, expected result and allowance | Checks visibility/freshness, cites the worker report and records the decision |
| `submit_candidate` | Title, actual new `content_json`, evidence IDs and nullable repair details | Publishes the contract's deliverable type and checks it; records supplied repair reasoning when required |
| `finish_followup` | Decision ID, findings/inconclusive/blocked outcome, summary and evidence | Cites the decision and closes the investigation through existing evidence gates |

Submission returns the saved artifact and its actual check result. Repair details
contain `check_id`, `diagnosis`, `change` and `expected_result`. The host never
invents those claims or implements the change: the agent must supply the changed
content. A plan passed as content still fails the configured checker. JSON rejects
duplicate keys and nonfinite numbers. Passing checks never approve or complete work.

Submission plus its automatic check consumes one follow-up action. Existing
candidate-check and correction-attempt limits still apply independently. No model
request is made for these host operations. Exact repeats in the same follow-up
(or outside any follow-up) reuse the saved artifact and completed check, without
another candidate or correction attempt. Each call still spends an ordinary turn
and, while open, a follow-up action. Checker errors remain recorded failed check
executions; no success is fabricated.

The final artifact must retain required evidence and obtain independent review.
No final artifact is automatically selected. Inconclusive investigations remain
valid accounts, not successful repairs.

## State and authority

Dedicated functions are advertised for the current state. An open follow-up
offers closure; submission is withheld when its allowance is exhausted or source
changes. Review/completion are withheld until closure. Outside a follow-up,
recovery choice requires a visible eligible worker and remaining capacity. Exact
replay of control records remains idempotent even when not offered as new work.

The root lead cannot bypass the interface by ordinary publication of recovery
records, correction plans or checker-supported candidate types, or by directly
calling `check_candidate`. Dispatch enforces the rules for forged/fallback calls
too. Workers/verifiers keep their existing interfaces and cannot invoke the lead's
typed actions. Peer communication, supporting notes, privacy and evidence checks
are preserved.

V9 replaces manual-bookkeeping instructions in the lead's prompt and context.
The host saves ordinary immutable decision/result/correction artifacts, plus
submission receipts. Reports retain worker accounts, team participation, review
reserves and recovery records. Restore checks submission ownership/hash and the
existing recovery history.

## Repeated-action pause

By default three identical reads or rejected actions without new recorded
progress trigger a host pause. Repeated typed-action replays are covered too.
`max_repeated_actions` accepts 2–10. Observations persist across continuation;
the host does not grant budget or retry automatically. Reports explain the pause.

The comparison includes visible artifacts, peer statuses and incoming messages.
Reading after new peer evidence arrives is not an unchanged read. Turn/spending
counters do not count as new information. Successful publication, a new check
result or a sent message resets this narrow sequence. Waiting for active peers
is excluded.

This is a mechanical guard, not a semantic progress detector. Different futile
actions, novel but useless notes or message traffic can avoid it; overall budgets
still bound the run. It is not a distributed transaction system or protection
against a hostile owner rewriting storage. Negative findings are not automatically
labeled a failure to make progress.

## Validation and next step

Free controls cover typed/fallback transport, role and privacy boundaries, stale
sources, failed candidates and repairs, duplicates, automatic checks, repeated
action pause, new peer evidence, continuation and independent final acceptance.
The scheduling control retains both scripted worker reports, checks the changed
schedule and reaches independent review and host acceptance. Scripted controls
do not demonstrate model reliability.

Validation on November 16: the final full suite ran 595 tests, with 579 passed
and 16 optional integrations skipped. Six runner/scheduling controls also passed
after the preflight was updated to report the selected interface version. CLI
preview resolved V9 without model calls; JavaScript syntax and DOM-stub form
checks passed with budgets unchanged. The form check is not visual browser QA.
Native schemas and live model behavior have not yet been tested against the API.

The trial runner accepts `--simple-recovery` for a separately authorized live
experiment. Spending and turn limits are unchanged; it keeps both scripted
workers and requires a fresh output directory. No live run was started for this
implementation. Next is a small capped validation, followed by a focused model or
configuration comparison if failures remain. Tool-based recovery and adaptive
reassignment remain planned.

## First live V9 trial — November 16, 2026

One separately authorized test failed without exercising the new actions. Both
scripted workers completed, but the lead used ordinary publication, context and
workspace reads, a claim, and an invalid review request. It never called
`choose_recovery`, `submit_candidate` or `finish_followup`. The host rejected
reserved-type publications, worker-only reports and review of a worker-owned
candidate. No final acceptance or independent review occurred.

After 15 parsed live actions, the sixteenth response contained invalid nested
artifact JSON in ordinary publication. The completed response was rejected before
dispatch, and the configured zero retry allowance ended the run as failed. Its
known usage was fully charged. This was not exhaustion of the spending/turn limit.
Accounting and audit checks passed, with no uncertain charges or budget overrun.
No automatic rerun or continuation occurred.

Offline reconstruction from a copy of the checkpoint confirms choose/submit are
advertised and manual-recovery instructions are replaced. Saved host diagnostics
also list them as available. This is not a captured original wire request. The
API returned completed responses without schema rejection, but successful native
recovery-action use remains untested. Reported reasoning tokens were zero, with
no explicit reasoning effort in the saved configuration; that is not a diagnosis
of internal model reasoning or proof that a setting change would help.

The repeat guard did not fire because the unsuccessful actions used different
arguments. It correctly remains a narrow repeated-action guard, not a detector of
all unproductive activity. The result is a failed capability validation, not a
successful V9 recovery.

**Current next step:** isolate action selection in a minimal probe. Validate the
actual advertised payload and dispatch locally, then use a separate small live
cap if approved. Compare compact/full context or a verified reasoning/model
configuration one factor at a time before another full recovery run. Keep all
host validation and independent review intact.

## Three-call GPT-5.4 probe — November 16, 2026

A separately authorized probe used `gpt-5.4` with explicit `medium` reasoning,
the same full V9 task/context, and a hard limit of three live lead calls. Paid
verifier calls were disabled. Eight runner controls passed before execution.
The run read both worker reports, successfully called native `choose_recovery`,
and then attempted a combined artifact-ID search. That last read returned no
artifacts because `read_workspace.query` is a literal substring search.

The host paused at the intentional call boundary. There was no protocol or policy
error, but no candidate submission, check or independent final review either.
The open follow-up has one action used and three remaining. All usage reconciled
and the audit verified. The model reported 1,196 reasoning tokens; earlier mini
runs had no explicit effort and reported zero. Official documentation identifies
mini's default effort as `none`.

This establishes successful native recovery choice in one live sample. Changing
both model and effort prevents attributing the difference to either alone; useful
checked recovery remains open. The default .env model was not changed. Next:
explicit permission-checked multi-artifact retrieval and local controls, then a
separately authorized continuation to demonstrate candidate submission/checking.
The saved run's dollar headroom does not authorize more than its three live calls.

For these focused probes, the runner accepts `--max-live-lead-calls 1`, `2` or `3`.
It checks the cutoff before provider estimation/invocation, disables paid verifier
calls and pauses after the final dispatched lead action. Errors still account for
known usage. Probe results separately report passing candidates and closed
follow-ups, while final acceptance remains an independent, untested milestone.

## Exact artifact lookup and continuation — November 16, 2026

`read_artifacts(artifact_ids=[...])` retrieves 1–20 distinct exact artifact IDs in
request order. It uses the same workspace visibility rules as existing reads;
verifiers and isolated workers gain no extra access. Missing and hidden IDs both
appear in `unavailable_ids`, without revealing whether hidden records exist.
Native structured transport and provider-neutral actions share host validation.
`read_workspace.query` remains a literal substring search. Older exact-read
results are compacted like workspace reads, and repeated identical reads can
trigger the existing V9 pause guard.

The focused runner can continue a clean saved V9 probe whose two scripted workers
have completed. Read-only preflight needs neither credentials nor network:

```powershell
python -m examples.continue_recovery_probe runs/saved_trial --additional-lead-calls 3
```

After explicit approval for additional calls, append `--live --max-cost 0.50`.
The dollar amount is cumulative, including prior spending. The runner retains the
original model, prices and reasoning effort, disables automatic action retries
and paid verifier calls, and pauses after the authorized additional lead calls.
Remaining task, token, turn and follow-up limits still apply. Existing completed
workers do not rerun; neither earlier charges nor unsuccessful actions are erased.
Dollar headroom alone is not authorization for more calls.

Earlier root JSON/Markdown/HTML reports are copied to
`continuations/0001/before/` (incremented for later continuations). The audit is
appended in place; continuation metadata and the new outcome are saved beside
that archive. An exclusive continuation lock and checkpoint recheck prevent
competing uses of this runner; they are not a general lock for every external
writer. A stale lock requires host inspection. Unclean checkpoints fail closed.

Fifteen focused tests passed, covering exact lookup and visibility, transport
validation, preserved history/worker identities, cumulative costs and call counts,
budget reservation refusal, locking and unclean traces. A scripted continuation
reads both reports, submits a passing candidate and closes the follow-up. The
actual saved probe passes read-only preflight with its open allowance intact.
This establishes the host path, not successful live candidate generation or
independent final acceptance. No additional API calls have been made for this
implementation.

Final validation for this section: 605 tests run, 589 passed and 16 optional skips.
The first full run exposed four old exact tool-list expectations; those were
updated to include the new read function, and all 49 protocol controls and the
full suite then passed. Existing permission assertions remain intact.

## Live continuation — November 16, 2026

After separate approval, exactly three additional GPT-5.4/medium lead calls used
native `read_artifacts`, `submit_candidate` and `finish_followup`, in that order.
The candidate passed host checking; separate local arithmetic confirms the actual
schedule delays smoke from 11 to 12, preserves the other starts, satisfies
dependencies and resource constraints, and finishes by minute 15. The explanation
correctly distinguishes inspection from an executed deployment.

The existing follow-up closed with findings and the checked candidate. Its evidence
graph transitively retains both worker reports and the original recovery decision.
Completed workers were not rerun. The host paused at the deliberate call boundary;
all usage reconciled and the audit passed, with no model failures, uncertain
charges or budget overrun. Earlier reports remain archived. No further calls ran.

This demonstrates a useful live recovery step across explicit continuations.
It does not complete independent final review or final task acceptance. The
automated `recovery_evidence_retained` flag evaluates completed final-result
evidence, so remains false while the task is paused without a final result; the
saved closure graph was separately checked and does retain both reports.

Next is bounded finalization: submit a separate final candidate citing the closure
and both reports, independently verify that exact artifact, then complete through
host acceptance. The focused probe runner disables paid review; finalization needs
an explicitly scoped continuation allowing it and separate API-call approval.
One successful example does not establish broad reliability, spontaneous swarm
collaboration, or which model/effort/interface change caused the improvement.

## Bounded finalization — November 17, 2026

The same continuation runner now has an explicit `--finalize` mode. It requires
a clean checkpoint, completed worker fixtures, a closed follow-up with findings,
and a checked lead candidate in that follow-up's evidence. Preparation is read-only:

```powershell
python -m examples.continue_recovery_probe runs/saved_trial --finalize --max-live-calls 8 --max-cost 0.75
```

This previews a proposed cumulative cap; it does not increase the saved cap or
authorize spending. Add `--live` only after the host approves that continuation.
The eight-call allowance is shared across lead and verifier API calls, including
failures. It is checked before estimation and again before provider invocation,
with an atomic slot increment before any await. Concurrent roles cannot each use
the last slot. Existing budget reservations still protect cumulative dollar and
token limits. There is no automatic retry, rerun or cap increase.

The lead receives a continuation note identifying saved checked candidates and
closed follow-ups. It chooses its actions and submits the final content/evidence;
the host does not invent a final answer or grant approval. The ordinary independent
verifier, exact-artifact review, evidence-retention and final acceptance checks
remain mandatory. At the call limit, saved work can be continued later; a task
that completes successfully on its last permitted call remains completed.

The original three-call probe mode continues to disable paid reviewers. Finalization
must be explicitly selected with its own shared call allowance. Both modes archive
earlier reports and retain the original agents, model settings and audit history.
The GUI and general-purpose task runner are unchanged by this experiment entry point.

Validation: 12 focused controls pass, including full acceptance, rejection of
failed review or missing worker evidence, same-verifier continuation, shared call
contention and known failure accounting. Full suite: 613 tests run, 597 passed,
16 optional skips. The saved live repair passes read-only finalization preflight;
no new paid calls have run at this implementation milestone.

## Live finalization — November 17, 2026

One separately approved continuation completed in seven live calls: four lead
calls and three verifier calls. The lead submitted a separate final candidate
with both worker reports and the closed follow-up as evidence, requested review,
waited for it, and completed. The independent verifier read the target and its
direct evidence, published its own calculations, and passed each criterion for
that exact final artifact. Host acceptance passed with the required evidence
retained. No worker fixtures restarted.

Separate local arithmetic confirms the actual schedule change and every dependency,
resource interval and deadline. A separate evidence traversal confirms both
worker reports, recovery decision, checked repair and closure survive in the
final graph. The reviewer explicitly disclosed not traversing nested closure
evidence; host checks cover that retention. Audit integrity and usage reconciliation
passed with no uncertain calls, overrun, policy rejection or model failure.
The original source checkpoint is preserved; earlier reports remain archived.

This completes a controlled recovery from negative/partial worker fixtures to
accepted output across explicit continuations. It supports the principle that
every worker must account for its investigation, while not every worker must
solve the task. It does not prove broad reliability, spontaneous recovery or
benefit from any one model/effort/interface change. Both workers were scripted,
and the required recovery workflow was explicit.

Subsequent work added mixed-outcome controls and [actual live-worker trials](live-worker-recovery.md).
The baseline and [complementary-evidence trial](complementary-evidence.md) completed
through evidence reuse, without a recovery follow-up. Live recovery from an actual
unsuccessful worker investigation remains a separate open milestone.
