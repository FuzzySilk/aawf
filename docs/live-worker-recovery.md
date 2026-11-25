# Live-worker recovery experiment

Implemented November 17, 2026. This extends the accepted scripted-worker baseline
with an entry point that sends every lead, worker and verifier model turn to the
selected provider. It does not change existing GUI presets or acceptance rules.

The new [restricted-investigation profile](failed-approach-recovery.md) provides
an explicit recovery opportunity and checks its evidence chain separately from
final acceptance. Its free controls pass; the first live trial produced useful
mixed findings and a valid plan but paused before final acceptance. Completed
live-worker recovery remains open.

Two workers investigate the same small fictional deployment schedule through
different declared approaches: dependencies, and resource/deadline constraints.
Direct peer messaging is available; workers should send concrete useful findings
without waiting for agreement or exchanging endless acknowledgments. The task
does not require messages merely to meet a metric. Up to two solvers can run
concurrently under the existing controller.

Workers choose truthful investigation outcomes: candidate, partial, negative,
inconclusive or blocked. No worker is instructed to invent a failure, and not
every worker must solve the whole task. Every worker still must account for its
investigation. A completed blocked report records a bounded investigation; an
unfinished `report_blocker` does not silently satisfy that requirement.

The lead inspects evidence and may reuse it, perform a bounded follow-up, or pause.
A valid supported solution does not need an artificial follow-up. The final
schedule must satisfy every deterministic constraint, retain both worker reports
and every submitted contribution, and obtain independent review of that exact
artifact. References to rejected work preserve the investigation history; they do
not make its assertions true. The verifier and host acceptance remain separate.

## Commands and spending controls

Free preflight needs no key and creates no run:

```powershell
python -m examples.live_worker_recovery
```

A proposed live invocation, requiring its own API allowance:

```powershell
python -m examples.live_worker_recovery --live --max-cost 1 --max-live-calls 30 --model gpt-5.4 --reasoning-effort medium --input-price 2.5 --output-price 15 --output runs/saved_trial
```

The input/output prices are the explicit per-million-token accounting settings
used by the preceding approved GPT-5.4 baseline. Recheck model pricing before
reusing them in a later experiment. This command does not alter `.env` defaults.

The total API-call limit is shared across all roles, including failed calls. It
is checked before estimating a request and atomically before provider invocation.
Existing hierarchical reservations protect cost and tokens concurrently. There
are no automatic action retries, reruns or budget increases. An existing output
directory is rejected before network access; the runner never overwrites a trial.

The trial writes its manifest, cumulative usage, result, assessment and trace.
Settled checkpoints preserve work if a limit stops execution. This entry point
currently starts fresh trials only: a subsequent continuation requires a matching,
separately authorized host runner with the same candidate contract and saved
organization. Do not restart into a fresh folder and describe it as continuation.
The previously accepted baseline and its continuation runner remain unchanged.

## What the measurements mean

Assessment reports final acceptance, evidence retention, actual worker outcomes,
recovery choices, closed follow-up outcomes, peer-message count, calls by role,
accounting and audit checks separately. Peer-message counts do not prove useful
influence. A valid final plan with no follow-up is successful task completion but
does not demonstrate recovery from an unsuccessful investigation. Manual semantic
inspection remains necessary; record those limits alongside any live result.

Six free tests cover multiple mixed-outcome combinations, reuse without forced
follow-up, rejection of invalid final schedules/missing reports/unfinished workers,
call and dollar cutoffs, concurrent last-slot contention, keyless preflight and
refusal to overwrite output. These use scripted fixtures to exercise the host
paths; they are not live-worker performance evidence.

Full validation: 619 tests run, 603 passed, 16 optional skips. No API calls were
made during implementation or these checks. Live validation needs a separate cap.

## First live trial — November 17, 2026

One separately authorized fresh trial completed with two live workers, a live
lead and one independent verifier. Both workers published checked candidates and
completed candidate reports. The lead reused their evidence, submitted a separate
final schedule retaining both plans and both reports, and completed after review
of that exact artifact. All three candidate checks, host acceptance, evidence
retention, audit integrity and usage reconciliation passed.

Separate local arithmetic confirms the sole actual change: smoke starts at 12
instead of 11, after index finishes. The rest of the schedule stays unchanged and
meets the deadline. This is inspection only, not deployment execution.

There were no peer messages and no recovery follow-up. This is successful live
synthesis and reuse, not demonstrated live-worker recovery or peer influence.
Shared workspace access also prevents inferring independent generation merely
from matching outputs. The small common-input task did not create much need for
peer exchange or partial outcomes.

One lead message to a stopped worker was denied by the existing policy; the lead
continued without repeating it. Manual review found inaccurate prose in Worker
1's initial change summary and imprecise gap/touching language in the verifier's
notes, despite correct schedule values and calculations. The later worker report
and final change summary correctly identify smoke as the only changed job.
Passing deterministic checks and review do not certify every sentence of evidence.

The subsequent [complementary-evidence trial](complementary-evidence.md) added a
proposer/auditor exchange and completed with candidate/partial worker outcomes,
including a saved continuation through independent acceptance. Its observed use
was shared-workspace discovery and report-level confirmation, not a demonstrated
message-caused revision. [Broader observation reporting](collaboration-reporting.md)
now separates read order, report citations and candidate content changes. Semantic
interpretation and live failed-investigation recovery remain open; final
correctness, reuse, peer influence and recovery are assessed separately.
