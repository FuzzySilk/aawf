# Bounded lead recovery decisions (V8)

Implemented November 16, 2026. This adds explicit lead choices after an
unsuccessful investigation or stopped worker, building on [investigation
outcomes](investigation-outcomes.md), [progress cards](work-ledger.md) and
[candidate corrections](bounded-corrections.md). It preserves the principle:
every worker accounts for its investigation; every worker need not solve the problem.

## Enable it

For a new artifacts-only exploration run, select **Allow bounded lead recovery
decisions** in the GUI. Restart the server and reload the page after updating.
This includes investigation outcomes, progress cards and the final-review reserve.
It does not change the run's spending, token, agent or time limits.

Free CLI preview:

```powershell
python -m aawf run "Investigate competing approaches" --preset collaborative_swarm --artifact-only --lead-recovery --preview
```

Preset requests accept `team.lead_recovery: true`. Custom hosts may use
`OrganizationV8`, whose default limits are **three recovery decisions per run**
and **four work actions per follow-up**. Each field accepts 1..20; the GUI uses
the defaults. Explicitly disabling the included ledger or investigation outcomes
is rejected. Programming/research tools and adaptive replacement remain outside
this version's scope.

Older runs keep their original organization and behavior. V8 is an explicit new
contract; continuation cannot convert V7 into V8 or change the recovery limits.
Candidate correction limits remain a separate opt-in host candidate contract.

## The lead's choices

Only the lead receives `lead_recovery` context. It lists eligible visible workers:
accounted investigations and stopped workers. Active workers continue their
assignments rather than receiving a competing recovery decision.

| Choice | Effect |
|---|---|
| `reuse_evidence` | Record why the lead selects, modifies or rejects material from an accounted investigation. This approves no claims and changes no worker status. |
| `lead_followup` | Open a small investigation performed by the lead itself, with an explicit action allowance. No worker is restarted, replaced or reassigned. |
| `pause` | Save the decision and pause the run for host continuation, preserving existing artifacts and cumulative accounting. |

A worker stopped without an investigation report cannot be marked accounted by
the lead. The lead may inspect permitted evidence, do a bounded follow-up, or
pause, but missing worker accounting still blocks final synthesis. Continuing
such a worker uses the existing host-controlled continuation path.

Under isolated communication, unfinished worker drafts, stop prose and checks
remain hidden. Recovery context exposes only permitted status and identity
references; it does not open a new read channel. A follow-up does not override
artifact visibility, messaging policy, fixed population or verifier independence.

## Explicit decisions and state freshness

The lead publishes a `recovery_decision` artifact with exactly these content keys:

- `worker_id` and `state_token`: copy the current source entry from `lead_recovery`.
- `choice`: one of the three choices above.
- `reason`: why recovery is being considered, including the failure or uncertainty.
- `change`: the intended different action or decision.
- `expected_result`: the proposed result, explicitly a prediction rather than proof.
- `max_actions`: 1..the configured limit for `lead_followup`; zero for other choices.

All text fields are nonempty strings of at most 2,000 characters. The evidence
list must include the worker's investigation report when one exists. Other cited
artifacts must already be visible through the normal permissions.

The state token binds the worker's last persisted state event, status and
accounted report identity/hash. A changed worker state invalidates a new decision
based on the old token. Text cannot claim a worker finished or authorize a restart.
Exact repeat publication of the same decision content and evidence returns the
original artifact, consuming no additional decision and causing no second pause.

These two artifact types are control records only in V8. Publishing a `pause`
decision is an explicit request to pause, not a passive note. In earlier versions
the names retain their ordinary artifact meaning.

## Bounded follow-up work

Only one follow-up can be open at once. After it starts, each attempted lead work
action consumes one step before executing, including calls later denied by their
normal handler. Publishing recovery records and `report_blocker` are exempt so
the lead can account for a stopped attempt. Invalid recovery-record requests
still consume ordinary model turns and usage, even though they do not create
work steps or accepted decisions.

At the follow-up cap, the lead must close the attempt or report a blocker before
doing more work in that follow-up. A changed source state also prevents further
work on the stale follow-up; it may still be closed honestly as historical work.
This is an additional bound within the existing token, spending, time and turn
limits, not an allocation of new funds or a reset of any allowance.

To close it, publish `recovery_result` with exactly:

- `decision_id`: the open decision's artifact ID.
- `outcome`: `findings`, `inconclusive`, or `blocked`.
- `summary`: what actually happened and what remains unresolved.

Cite the decision in the result's evidence. `findings` additionally requires a
new lead-authored non-recovery artifact published after the decision. That checks
provenance and new work, not truth or semantic quality. A plan containing an
unverified hypothesis is still unverified evidence. Exact repeated results are
idempotent and do not reopen the follow-up.

The lead must close an open follow-up before requesting final review or completing
the task. Recovery decisions/results are not final deliverables or review targets;
the lead publishes a separate candidate, preserves required worker evidence, and
passes all existing candidate checks, independent review and host acceptance.

These limits govern recorded recovery episodes. They are not a universal detector
for all repeated reasoning or a bound on the lead's entire assignment. Outside an
open follow-up, normal lead work remains authorized under the original task budgets.
Recovery decisions are optional; this does not impose a ceremony on every task or
force workers to manufacture successful outcomes.

## Immediate recovery guidance

The lead-only context now includes `guidance_version: 1` and `current_decision`.
The host derives this guidance from saved artifacts and action/check records; it
does not call the model, execute a check, spend a follow-up action or mutate the
run. Existing configuration and saved records keep their original versions.

The guidance distinguishes choosing recovery, recorded evidence reuse, an open
follow-up, mandatory closure when its source changes or actions run out, closed
follow-ups and exhausted decision capacity. Evidence reuse explicitly opens no
follow-up and cannot be closed with a recovery result. An open follow-up names
its decision, remaining actions and up to eight recent own evidence IDs. With a
candidate contract, it identifies the latest own follow-up candidate and that
exact artifact's unchecked, failed or passed status. Failed checks point back to
the existing correction policy; passing checks suggest honest closure when the
evidence is sufficient, rather than another identical check.

Closure guidance separates content fields from evidence IDs. Final-submission
guidance names the configured deliverable type and explains that control records
and plans are not final deliverables. Provider instructions also distinguish a
proposed repair from the actual structured content of a new publication.

This is protocol guidance, not an automatic selection of a worker, approach,
repair or final artifact. It does not infer whether arbitrary prose matches
arbitrary data, certify findings, or strengthen a deterministic checker beyond
its configured contract. Worker/verifier visibility, limits and acceptance rules
are unchanged. Continuation reconstructs guidance without resetting allowances.

## Persistence, reporting and continuation

Decisions and results are immutable artifacts with ordinary publication audit
events. `RECOVERY_ACTION_STARTED` records each work step and limit. The readable
run report includes a **Lead recovery decisions** section, and the artifacts and
events remain inspectable in the GUI and JSON exports.

Exact replay returns the original control record even after host continuation;
it does not repeat its pause or create new work. Read-only continuation preflight
validates historical source tokens, decision/result ordering, ownership, evidence
provenance and action counts. Limits and used steps remain cumulative. Completed
worker investigations keep their identities and are not rerun.

A pause uses existing controller cancellation/accounting behavior for other active
agents. Completed work remains completed, unfinished work is preserved for host
continuation, and uncertain in-flight API usage follows existing accounting rules.
This adds no distributed lease, retry of unknown external effects or protection
against a hostile owner rewriting the database.

## Validation and remaining work

Free tests cover explicit opt-in and legacy behavior, stale source tokens,
duplicate decisions/results, action and decision caps, rejected-action counting,
new evidence requirements, isolated-team privacy, verifier restrictions, paused
continuation and unchanged final acceptance. An end-to-end scripted run performs
a follow-up, pauses, resumes without repeating worker investigations, and reaches
independent final review. Usage in that control is synthetic; no paid API calls
were made for this implementation. CLI preview and form controls exercise the
selection path without starting agents.

Validation on November 16: the full suite ran 574 tests, with 558 passed and
16 optional skips. An additional open-follow-up continuation control passed:
an exhausted follow-up survives continuation without resetting its allowance
or repeating its evidence publication, then completes independent final review.
CLI preview, JavaScript syntax and the form-selection checks passed. The form
checks use a DOM stub, not a visual browser inspection.

Live V8 effectiveness is not established. The earlier successful correction probe
covered one solver repair, not these lead decisions. The first lead recovery trial
below did not complete. Next work should clarify immediate recovery transitions
and test them offline before another separately authorized live trial.
Automatic worker restarts, adaptive reassignment, broad programming/research
recovery and the incident/discovery library remain planned.

### Recovery trial runner

`python -m examples.lead_recovery_trial` runs a free preflight. An authorized
`--live --max-cost ... --output ...` invocation uses two zero-cost scripted worker
fixtures (negative and partial investigations), then the configured model for the
lead and its isolated verifier. It explicitly requests a bounded lead follow-up,
preservation of both reports and recovery evidence, a separate final candidate,
and independent final review. A host acceptance gate checks the final schedule
and recovery evidence lineage. No worker restart or spontaneous peer coordination
is claimed. It has no automatic rerun or cap increase and rejects nonempty output
directories.

Four free runner tests pass: the complete recovery/review path with a scripted
provider, budget refusal before an unaffordable call, honest blocker handling,
and offline preflight without credentials/network.

### First live recovery trial — November 16, 2026

The configured `gpt-5.4-mini` lead did not complete the requested recovery. It
reached the 20-turn allowance (two scripted waits and 18 live requests), and the
run paused. Both scripted worker reports were retained. The lead recorded two
`reuse_evidence` decisions, but opened no `lead_followup`, executed no bounded
follow-up actions and produced no valid `recovery_result`. No verifier was invoked
and no final deliverable was accepted. This is an unsuccessful quality trial,
not a successful recovery demonstration.

Observed failures:

- The lead described evidence reuse as a follow-up, although reuse opens no
  follow-up and cannot produce its closing result. A malformed result was rejected.
- It tried to complete with a recovery decision and request review of a status
  artifact. Both were rejected as the wrong deliverable type.
- Its first schedule violated a dependency and resource exclusivity; deterministic
  checks rejected it before review. After writing a correction plan, it rechecked
  the unchanged failed artifact and received the cached failure.
- A later correction plan specified the correct starts, but the final published
  schedule still had `smoke: 11` while its prose claimed smoke ran from 12 to 14.
  That last artifact was not checked in-run before the turn limit. Separate host
  inspection confirms it still starts smoke before index finishes at 12.

The trace shows workflow and artifact-content errors, not evidence of a network
failure or peer-wait race. It cannot establish the model's internal cause or a
general model capability limit. Accounting reconciled, the audit chain remained
intact, and no uncertain charge or budget overrun was reported. No automatic
continuation, rerun or limit increase was performed. The local run retains its
original trace, checkpoint, usage and a separate readable host assessment.

**Follow-up implementation, November 16:** the immediate guidance above is now
implemented. Free controls cover reuse without an open follow-up, exact-candidate
status, source changes, exhausted allowances, read-only context and continuation.
A scripted regression publishes a schedule with correct-sounding repair prose
but invalid structured starts, writes a repair plan and rechecks the old candidate.
The checker rejects the actual data, the cached failure remains a failure, and
the follow-up runs out of actions without invoking a verifier. This proves the
host still refuses that sequence, not that a model will stop making the mistakes.

Validation: 20 focused recovery/runner tests passed. The full suite ran 584 tests:
568 passed and 16 optional integrations were skipped. No live API test was run.

**Next:** a separately authorized focused live trial of this guidance. Demonstrating
useful recovery with real model decisions remains open; raising the turn allowance
alone would not address these findings. No paid run was made for this implementation.

### Guidance live trial — November 16, 2026

A subsequent separately authorized trial did not complete. The lead opened one
bounded follow-up but used only two context reads, then closed it as inconclusive
without new evidence. It made 18 live requests plus two scripted waits and paused
at the unchanged 20-turn limit. No verifier was invoked and no final candidate
was accepted. Accounting reconciled with no uncertain charges or budget overrun;
the audit remained intact. No automatic rerun or continuation occurred.

The new guidance is visible in saved context-read results, including the open and
closed follow-up states. Nevertheless the lead attempted completion while the
follow-up was open and tried another closure after it had closed. It twice checked
correction-plan artifacts rather than publishing and checking a revised schedule.
It also claimed infeasibility incorrectly; separate host calculation confirms a
valid schedule, while the final plan's proposed warm start still breaks a dependency.
Host checks rejected the malformed candidate and unsupported artifact types.

Opening and closing a follow-up is procedural progress compared with the first
trial, but it did not produce useful recovery. Two non-identical runs do not
establish a causal benefit or a reliability rate. The visible errors concern
reasoning and action selection; there is no evidence of a network or timing cause.

**Next step recorded after this trial:** inspect and simplify the model-facing action interface and
competing workflow guidance. Exercise the plan-to-new-candidate transition in free
controls before another paid trial. Dedicated typed recovery actions and a smaller
role-specific action surface are candidates to evaluate, not proven fixes. Keep
autonomy, honest inconclusive outcomes and all host gates. A later focused model
comparison may help distinguish reasoning limits from interface difficulty.

**Subsequent implementation, November 16:** [V9 simplified recovery](simple-recovery.md)
now provides dedicated actions, automatic candidate checking under a host contract,
state-aware availability and a persisted repeated-action pause. Free controls reach
independent schedule acceptance; no new live run has been made. V8 stays available
unchanged. The next experiment should test V9 under a separate cap rather than
repeat this V8 trial with more turns.

**Subsequent validation, November 17:** the [V9 controlled recovery](simple-recovery.md#live-finalization--november-17-2026)
completed with a live lead and reviewer using scripted negative/partial workers.
Later [live-worker trials](live-worker-recovery.md) and [complementary synthesis](complementary-evidence.md)
also completed, but reused existing evidence rather than recovering from a failed
live investigation. These results do not retroactively make the V8 trials pass.
The current open work is tracked in the [roadmap](ROADMAP.md).
