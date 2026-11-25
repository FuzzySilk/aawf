# Complementary evidence and peer-use controls

Implemented November 17, 2026. The previous all-live trial produced two correct
candidates but no peer messages. This profile gives the workers complementary
jobs: a proposal and a constraint audit, with an explicit bounded exchange.
It does not make task inputs private or require artificial failure.

## Task and evidence

The seven-job release example now includes an app-resource maintenance window
`[12,13)` and deadline 16. A valid reference starts smoke at 13 and cutover at 15;
the former deadline-15 reference violates maintenance. The default baseline
profile and its historical runs retain their original constraints.

Worker 1 constructs a proposal and evaluates the peer audit. Worker 2 can audit
the baseline immediately, check a concrete `constraint_finding`, send it with
artifact references to Worker 1, and account for a partial investigation without
building a complete plan. It does not wait for Worker 1 or demand a reply.
Worker 1 may use an event-driven wait, reads the actual finding, and distinguishes
a revision from confirmation of an already-correct proposal. All outcomes remain
agent choices; reports and final acceptance remain mandatory.

The lead retains both reports and submitted contributions, including rejected
alternatives, and submits a separate final plan for independent review. Review
checks the maintenance window as well as dependencies, resources and deadline.
Missing peer exchange does not turn a correct final plan into a false task failure;
it leaves the communication experiment unsuccessful or untested.

## Observed peer evidence chain

The host records IDs actually returned by `read_artifacts` or `read_workspace`.
Assessment requires the following ordered events and immutable records:

1. A worker publishes a true baseline counterexample and passes its own check.
2. That worker sends it directly to another worker.
3. The host delivers the message, and the recipient reads the finding.
4. The recipient later publishes a valid plan citing it and passes the plan check.
5. That plan is retained in the completed final evidence graph.

If a previous recipient plan existed before delivery and violated the specific
finding, the chain is labeled `revision_addresses_finding`. Otherwise it records
`confirmation_or_other_change` or `new_candidate_after_read`. Confirmation is
useful evidence handling, but is not reported as a repaired earlier mistake.

These records show an observed use sequence, not causal benefit. Public inputs,
shared artifact visibility and checker feedback are alternative sources for the
same correction. Whether the explanations actually use the finding remains a
manual semantic check. The assessment always leaves `causal_peer_benefit_established`
false; a message count or a citation alone never establishes this stronger claim.

## Run preparation

Free preflight (no key, network or run directory):

```powershell
python -m examples.live_worker_recovery --profile complementary
```

Proposed live command, requiring separate call/cost approval:

```powershell
python -m examples.live_worker_recovery --profile complementary --live --max-cost 1 --max-live-calls 30 --model gpt-5.4 --reasoning-effort medium --input-price 2.5 --output-price 15 --output runs/saved_trial
```

This uses the preceding baseline's model/accounting settings. Call and dollar
limits are shared across all roles. There are no automatic action retries, reruns
or budget increases. Output must be fresh; clean checkpoints remain saved and the
separate [finalization runner](transport-and-worker-continuation.md) can resume a
checked draft with its unfinished assigned verifier. The previous completed
trial's unused budget is not authorization for this new run.

## Free validation

Eleven targeted tests pass across this profile and the baseline runner. The
end-to-end control completes with a candidate worker, a partial audit worker,
a delivered/read/cited checked finding, independent final review and retained
contributions. Its already-correct proposal is recorded as confirmation, not
revision. Separate controls cover actual revision classification and reject
missing/reordered stages, false findings, failed checks, invalid or uncited plans,
wrong recipients and evidence absent from the completed result.

These fixtures validate the host and metrics, not live model effectiveness.

The first full-suite run encountered one aborted localhost HTTP connection in an
existing GUI test (Windows error 10053). All five GUI HTTP tests passed unchanged
on recheck. This was not a new-profile assertion failure; the original failure
log is retained alongside the recheck.

The complete rerun passed: 624 tests run, 608 passed and 16 optional skips.
No paid API calls were made for this implementation or validation.

## First live trial — November 17, 2026

The bounded trial paused before independent acceptance. The auditor completed a
partial report with a checked maintenance counterexample; the proposer completed
a checked candidate report citing it. The lead retained both contributions in a
valid checked final draft. Separate local arithmetic and evidence traversal agree.
The auditor sent one direct message, but the proposer had already read its finding
through the shared workspace before message send/delivery. Its later report
explicitly described confirmation of an already-correct plan, not a peer-caused
revision. It did not need to republish the same plan.

The strict automated chain remains false: delivery did not precede the read,
there was no later candidate publication, and no completed final result exists.
This records shared-workspace discovery and report-level confirmation, not the
predefined delivered-message-to-candidate sequence. Future reporting should show
those categories separately without weakening the original metric or claiming
causality. No lead recovery follow-up was needed.

Finalization stopped because the verifier's second API request failed with a
connection/timeout error and no reported usage. The adapter default timeout is
30 seconds; the timing is consistent with that limit, but saved diagnostics lack
the transport subtype and do not prove the exact cause. Conservative accounting
charged the uncertain reservation. The next lead request could not fit under the
unchanged cap, so the run paused. This was not a rejected plan or communication
deadlock. The checkpoint, draft, worker outcomes and reviewer state remain saved;
accounting and audit checks pass, with one uncertain charge and no overrun.

Follow-up implementation: safe transport diagnostics and explicit timeout
configuration are available, along with matching saved-run continuation using the
same contract, agents and accounting. Eight new free tests pass, including
successful finalization and another conservatively charged transport failure.
The actual saved run passes read-only preflight. Obtain a separate allowance before
any further calls. Add broader observation categories separately; do not rewrite
this trial as successful final acceptance.

## Saved continuation — November 17, 2026

Following separate approval, the same run completed with four additional API calls:
lead wait, verifier inspection publication, verifier verdict and lead completion.
The existing reviewer independently approved the original checked lead draft.
Both worker reports and every submitted contribution remain in its evidence graph.
No worker restarted, no replacement reviewer spawned, and no duplicate lead draft
was published. The framework's final acceptance and an additional host inspection
both pass. The host independently recalculated all intervals, dependencies,
maintenance exclusion and deadline, checked the final evidence graph and compared
the worker states before and after continuation.

No new uncertain call or budget overrun occurred. All earlier uncertain accounting
was retained, and the audit chain and cumulative cost reconciliation pass. The
original incomplete reports are archived before the continuation; they have not
been rewritten into a successful first attempt.

The first resumed reviewer request took approximately 36 seconds under the explicit
90-second socket timeout. The longer allowance was useful on this request, but
the original transport subtype is still unknown. One successful continuation does
not establish a network root cause or broad reliability.

The research distinction remains unchanged: Worker 1 discovered the audit through
the shared workspace before message delivery and later described confirmation in
its report. It had already produced a correct candidate and did not revise it.
The strict delivered-message/read/later-candidate chain remains false even though
final acceptance now passes. This is a useful successful synthesis of candidate
and partial work, not demonstrated message-caused correction or live recovery from
a failed investigation. [Broader observation reporting](collaboration-reporting.md)
is now implemented: it separates explicit read order, report-only citations,
candidate content changes and final retention. Semantic interpretation and live
failed-investigation recovery remain separate open work.
