# Bounded candidate corrections

Implemented November 16, 2026. This is the first narrow recovery policy from the
[swarm direction](swarm-purpose-and-recovery-direction-2026-11-04.md), following
[investigation outcomes](investigation-outcomes.md) and the [work ledger](work-ledger.md).

## Scope and activation

An opt-in host candidate contract can require an explicit plan after a solver's
candidate fails deterministic checks, and bound the number of correction checks
that solver may start. This applies to V7 artifacts-only exploration. It uses
existing publication/check actions and does not change the organization population.

Configure a trusted host contract in Python:

```python
from dataclasses import replace

contract = replace(existing_candidate_contract, correction_limit=2)
# Pass contract to Controller(..., candidate_contract=contract).
# The task must use OrganizationV7 with context['artifact_only'] == True.
```

The limit must be an integer from 1 to 10. The default `None` preserves existing
behavior and descriptor hashes. The descriptor records correction policy version 1
and its limit; continuation requires the identical host contract and checker.
Generic GUI presets do not invent a checker or enable this policy. The existing
Progress checkbox by itself does not enable correction enforcement.

### Immediate correction guidance

Guidance version 2, added November 16 after the first live probe, exposes a
read-only `current_decision` in the solver's correction-policy context. It names
the exact failed check and artifact hash, includes that check's violations, and
includes the exact failed source content when it is at most 6,000 UTF-8 bytes.
Larger source content remains available through an explicit `read_workspace`
reference. The check's existing 16 KB violation limit still applies. Only the
latest unresolved failure is expanded; an omitted-type count identifies other
failed types. This adds bounded context, not a claim of lower input cost.

The guidance distinguishes planning a correction, publishing a revision,
checking a published revision, an unsupported artifact type, and exhausted
allowance. It follows recorded plan use and check history; a new candidate is
not assumed valid. Provider instructions explicitly distinguish a repair
assignment from final investigation accounting and explain that artifact
revisions do not require editable source files.

The agent retains the option to stop with an honest non-candidate account.
These cues add no completion gate, spending allowance or permission. They do
not write events or change saved cards. Existing checkpoints retain their
records and policy limits; newly constructed solver context receives the newer
guidance. Verifiers and other agents do not receive another solver's source
through this field. Local validation: 564 tests exercised, 548 passed and 16
optional skips. A focused live correction subsequently passed as recorded below;
broader reliability remains unvalidated.

## Workflow

1. Publish a candidate and run `check_candidate`.
2. If it fails, inspect its exact violations. Publish `correction_plan` with
   exactly these content fields, each a nonempty string of at most 2,000 characters:
   `check_id`, `diagnosis`, `change`, `expected_result`. Cite the failed candidate
   artifact in the plan's evidence.
3. Publish a changed candidate that cites exactly one of your correction plans.
   The plan must reference your latest failed check for that artifact type.
4. Check the new candidate. Each uncached correction check consumes one allowance
   before the host checker runs, including a checker exception. The check-start
   event records the attempt, limit, source check, source artifact hash, and plan.
5. If the candidate passes, proceed through existing submission and independent
   verification requirements. If correction fails, a new plan may be submitted
   within the remaining allowance. Exhaustion allows honest non-candidate worker
   accounting or a blocker, not relaxed acceptance.

The source artifact and check remain immutable. Cached checks do not consume another
allowance or rerun the checker. A new title or ID does not permit identical failed
content. Checking a candidate published before the failure does not bypass the plan
requirement. A plan already used to start a check cannot be consumed again. A failed
checker invocation does not grant a free retry with the same plan.

Allowances are cumulative per solver across checkable artifact types, derived from
audit events. A passing finding of another type cannot clear a failed candidate.
Failure state is tracked per artifact type; a later passing candidate of that same
type resolves its current correction requirement. A future failure starts another
correction decision but does not reset the cumulative allowance. Previously passing
immutable artifacts remain reusable with their cached checks.

## Boundaries and visibility

- A correction plan is a model-authored hypothesis. The host validates references,
  shape, freshness, ownership, changed content and allowance; it does not certify
  that the diagnosis is true or the proposed change is useful.
- Exact content comparison catches literal repetition, not paraphrased mistakes.
  Changing prose can pass the changed-content test while still failing the checker.
  This policy is not a semantic progress detector.
- The limit bounds correction checker starts, not all model turns or publications.
  Existing token, cost, turn, message and global check limits remain authoritative.
  Repeated denied requests may still consume model turns until those limits stop them.
- No automatic retry, worker restart, replacement, reassignment or budget increase
  occurs. Exhaustion does not automatically complete or pause the entire swarm.
  Agents can preserve work, and the lead still has its own bounded investigation
  and final-synthesis responsibility.
- Solver context includes its own remaining allowance. Progress cards and readable
  reports record used allowance after the first correction starts. Isolated leads
  cannot see unfinished workers' correction details. Verifiers receive no solver
  recovery guidance and independently check their assigned candidate as before.
- Passing deterministic checks still does not accept claims, finish an investigation,
  waive contribution provenance, or replace independent final verification.
- No API calls are added by the host policy. Additional planning actions and context
  can increase a live run's input/output cost; normal budget accounting applies.

Clean continuation retains the same policy and cumulative attempts. It does not
rerun completed workers or erase failed candidates. A damaged or unclean checkpoint
is still governed by the existing continuation checks. This is not distributed
exactly-once execution or reconciliation of unknown external side effects.

## Free correction control

```powershell
python -m examples.correction_control
```

This drives real host publication/check actions with scripted candidates and prints
JSON. It does not load credentials, call a model, or support a paid/live switch.
Temporary traces are deleted after checking audit integrity.

| Scheduling case | Observed result |
|---|---|
| Smoke starts before index finishes; correct to the legal touching endpoint | One correction check passes, cached repeat consumes no additional allowance. |
| Republish the same invalid content under a new plan | Rejected before another check. |
| Make two different but ineffective corrections | Both fail; another correction plan is rejected at the cumulative limit. |

All three enforcement controls passed locally. None claims final solution acceptance
or evaluates model reasoning. Regression tests additionally cover an unsuccessful
branch retaining evidence, independent review, role isolation, checker exceptions,
stale/cross-owner plans, continuation, and synthetic usage accounting. A scripted
end-to-end run repairs one worker candidate, preserves another worker's negative
investigation, resumes, and completes a separately reviewed final answer.

Validation on November 16: the full Python suite ran 555 tests, with 539 passed
and 16 optional skips. JavaScript syntax and the local Progress rendering control
passed. The rendering control uses a DOM stub, not a visual browser inspection.
No live model calls or API credit were used.

## Next experiment and broader recovery

Before another full paid swarm, use one separately budgeted live correction probe:
give a solver one explicit dependency violation, its original artifact and exact
check, and request a plan plus correction under this policy. Measure valid revised
candidates, unchanged mistakes, plan relevance, total calls/tokens/cost, and stop
reason. A control pass or model agreement is not a successful live reasoning result.
Any later comparison of compact/full context, reasoning effort or models should
vary one factor at a time and retain failed attempts in the cost totals.

The focused runner is now available as `python -m examples.correction_probe`.
Without `--live` it runs only the free controls. A paid invocation requires an
explicitly authorized `--max-cost` and a fresh `--output` directory. Only Worker 1
after its two host-seeded actions uses the configured model; the lead and Worker 2
are zero-cost scripted scaffolding required by the V7 fixed-population contract.
It stops at a passing correction check, two failed correction checks, or the
existing budget/turn/time boundary. Protocol retries are disabled for this probe.
The run intentionally does not complete a final solution or create a reviewer.
Its framework status can therefore be blocked even when the focused correction
passes; `assessment.md` distinguishes those outcomes and records actual usage.
The runner's five free tests cover passing/failed correction stops, reservation
denial before an unaffordable call, fresh-directory enforcement and offline mode
without credential or network access, plus consistency of the public baseline,
seed and checker inputs.

### First live probe, November 16

The first probe did not reach correction: the solver published a negative
investigation report and completed after two API calls. It produced no plan,
revised candidate or correction check. Its report also quoted incorrect times
and treated unavailable editable files as a limitation in an artifact-only task.
Investigation accounting did not certify those claims; no final solution or
independent review was completed.

Inspection found a test-fixture confound: runner version 1 included the old swarm
baseline in task context as well as the new single-defect seed. The report's
incorrect numbers match that old baseline. Version 2 now shares one baseline
between public context, seed and checker inputs, with a regression check. The
original run remains unchanged and no automatic paid rerun was performed.

Generic worker-completion/accounting guidance may also have competed with the
specific repair assignment; that remains a hypothesis. This result does not
demonstrate that the model cannot repair the candidate, because it never tried.
The follow-up added immediate recovery guidance and used the corrected fixture,
preserving the option to account honestly for unsuccessful work.

### Follow-up live probe, November 16

With the single-baseline fixture and guidance version 2, the live solver made
three API requests: it published a correction plan referencing the failed check,
published a new schedule changing only smoke's start from 11 to 12, then checked
that exact candidate. The first correction passed. The plan's diagnosis and
proposed change matched the actual revision. Separate local recalculation of the
saved candidate confirmed dependencies, resources, integer starts and deadline.

The probe intentionally stopped at that check, leaving the framework blocked;
no final synthesis or independent-verifier agent ran. This demonstrates one
successful focused repair, not full swarm success. Both the fixture and guidance
changed since the previous run, so neither their individual causal effects nor
general model reliability can be inferred. No automatic repeat was performed.
Next: bounded lead-directed decisions for unsuccessful or stopped investigations,
with contribution preservation and final verification unchanged.

The larger recovery policy remains pending: lead-directed continuation or
reassignment of stopped workers, permission-aware capability blockers, semantic
no-progress judgments, checked recombination of contributions, and incident/lesson
memory. Fixed-population experiments must not gain replacement workers silently.
Missing permissions and budget must be handled by the host, not by correction
plans. Uncertain external side effects require reconciliation before retrying.
