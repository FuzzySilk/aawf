# Candidate self-checks and review readiness

Implemented November 4, 2026. These are optional, host-owned checks of immutable
artifacts. They let agents inspect concrete defects before spending independent
review capacity. Existing runs without a contract keep their existing rules.

## Behavior

The host supplies a `CandidateContract` to `Controller(candidate_contract=...)`.
The provider advertises `check_candidate` only when that capability is enabled.
The action accepts an `artifact_id`; agents cannot install a checker, change its
rules, run arbitrary code or select a reference answer through this action.

Solvers can check their own visible artifacts. A verifier can check only its
assigned target and receives its own check history, not the producer's results.
Each result records the artifact hash, contract hash, requesting agent, verdict
and structured violations in the audit chain. Repeating the same check for the
same agent reuses its result. Revisions are new artifacts and need new checks.

Before creating or reserving a verifier, the controller requires a passing check
on the requesting agent's own artifact of the contract's deliverable type.
Findings can be supporting evidence but cannot consume a final-plan review slot.
Final completion rechecks readiness alongside all existing verification and host
acceptance gates. An optional worker-submission requirement also prevents workers
from completing with only a finding or someone else's plan.

An additional opt-in `completed_attempts_required=True` setting requires a host
exploration population. It gates lead review and completion on **all completed
worker submissions**, using host-recorded attempt IDs and artifact evidence
lineage. A worker's intermediate note, a misleading title, an unsubmitted revision
or the lead's own finding cannot stand in for a completed worker submission.
Transitive references are accepted, including rejected alternatives. Coverage
does not prove the lead read, understood or usefully incorporated the work.

The lead sees readiness for its latest candidate, with pending worker names,
statuses and exact missing artifact IDs. Readiness distinguishes workers still
running from workers that stopped or paused and need attention. It is recomputed
before each review request and completion; old snapshots cannot authorize review.
Verifier contexts do not inherit the lead's readiness history or self-check results.
New release-planning trials enable this option. Existing contracts omit it and
retain their original hashes; continuation cannot turn it on or off.

**Passing these checks never grants independent approval.** Review evidence,
criterion checks, exact-artifact approval, final acceptance and communication
permissions remain mandatory according to the original task configuration.

Readable HTML/Markdown reports include a candidate self-check section, clearly
separated from independent verdicts. Original events and JSON remain available.

## Coordination diagnostics and available actions

The host now adds a small structured diagnosis to denied actions. It distinguishes
premature synthesis, incomplete workers needing attention, missing submission
references, unavailable tools/spawning, and other policy/readiness denials. It
does not infer a timing fault from an arbitrary error. Readable reports summarize
these recorded causes alongside token/cost admission pauses and prevented closed
wait cycles. Historical counts are not claims that those problems remain active.

This is ordinary host code with no additional model calls. It does not restart
agents, retry actions, change budgets, grant tools or erase reviews. Existing
event-driven waits remain responsible for notifications and wait-cycle detection;
this is not a new watchdog that can identify every slow or stalled task.

The OpenAI adapter omits tool calls when no tools are granted, spawning for fixed
or single-agent modes and verifiers, and review requests where verification is
disabled. Verifiers are not offered peer messaging, waiting or ordinary completion;
their typed review-report action appears after they publish their own evidence.
Program file assignment appears only in the producer's program workflow. Host
validation still rejects forged or historical unavailable calls. Advertisement
does not grant authority or prove that a particular invocation will succeed.

## Host contract and limits

Import `CandidateContract` from `aawf`. Its fields declare a name/version, final
deliverable type, checkable types, description, implementation SHA-256, public
inputs, callback, optional worker/attempt requirements and cumulative check limit.
The callback receives `(artifact_type, content, inputs)` and returns a list of
violations, each containing a string `rule`; an empty list means no covered
violations were found. Content and inputs are copied before calling it.

Callbacks are trusted host implementation code, not an execution sandbox. Use
pure, deterministic, bounded checks without file access, network requests, model
calls or other side effects. The host must fingerprint the actual implementation
and its dependencies. The framework cannot prove that a supplied fingerprint
matches a callable, or enforce a CPU timeout on a synchronous Python callback.
Do not register untrusted or expensive callbacks.

Inputs are limited to 64 KB; results to 100 violations and 16 KB. A cumulative
attempt cap (default 100, maximum 1,000) includes failed calls and survives clean
continuation. Matching cached results remain reusable at that cap. Callback
exceptions or malformed output fail closed with a generic diagnostic rather than
raw host exception text. Returned violation text is deliberately agent-visible;
host implementations must not include secrets or hidden evaluation answers.

Checks themselves make no API requests and do not pretend to be sandbox tool
executions. Model turns selecting actions retain normal token/cost accounting.
This capability is currently an embedding API and planning-example option, not
a general GUI editor for uploading validators.

## Release-planning example

`examples/swarm_schedule.py` enables the contract for new executions. It checks
candidate schedules for missing jobs, invalid start times, dependency violations,
resource conflicts and missed deadlines. It checks a baseline finding's declared
rule/job pair against the supplied baseline. It returns defects and rule guidance,
not the known solution or an automatically repaired plan.

The finding check does not establish every assertion in prose. Schedule validity
does not establish good explanations, correct attribution or useful collaboration.
The independent reviewer and peer-use assessment still examine those questions.
The example's implementation fingerprint conservatively hashes its runner file;
changing that file changes its contract identity.

## Continuation and validation

Saved task settings bind the descriptor and hashes. To resume, reconstruct the
same host contract/checker and use the existing checkpoint restoration API.
Omitting it, changing inputs/implementation/limits, or attaching a new contract
to an older run fails closed. Generic GUI/CLI continuation does not recreate
custom host callbacks and therefore cannot resume these example runs by itself.
Do not edit saved descriptors to bypass this restriction.

Free regression controls cover malformed schedules and false findings, denied
review before verifier creation, ownership, verifier isolation, callback failures,
bounded attempts, cache reuse, continuation and unchanged legacy behavior. A
scripted two-worker run exercises bad-plan rejection, repair, independent review,
final acceptance, observed peer evidence and cost reconciliation end to end.
These controls do not establish real-model reliability; paid swarm validation
remains a separate, budgeted milestone.

Validation on November 4, 2026: 51 focused tests passed; the full offline suite
exercised 504 tests, with 488 passed and 16 optional integration tests skipped.
No paid API call was made for this implementation.

The subsequent synthesis-readiness/diagnostic implementation passes 79 focused
tests. The full offline suite exercises 513 tests: 497 passed and 16 optional
integration tests skipped. Paid validation of the new readiness gate is pending.

## December 2, 2026 validation

Candidate check records identify the artifact producer and the agent requesting
the check. A verifier can recompute its assigned candidate, publish review
evidence and issue a verdict. A replacement deliverable must come from a solver.
A deterministic pass leaves the independent verdict pending.

A live GPT-5.4/medium release-planning trial finished with two workers, a lead
and an independent verifier. Host checks accepted the final schedule and the
verifier approved it. The verifier did not request a duplicate host check. The
recorded actions did not establish the benchmark's peer-use chain. A separate
local control exercised verifier recomputation and refused a replacement plan.
