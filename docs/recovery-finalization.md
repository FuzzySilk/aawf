# Host-enforced recovery finalization

**November 25, 2026. The saved run completed.** One lead call selected the previously
reviewed final, and the controller accepted it with both worker reports and the
closed follow-up. The live audit recorded one model action, `complete_agent`.
The lead had anchored recovery to the partial worker, so the strict metric for
a decision anchored to a negative worker remains false.

Two historical artifact records each repeated the 3,636-character task objective.
The continuation also repeated the latest wait result. The request now refers to
the exact objective and wait result already present in the same request. The
provider still reserves for the serialized payload, protocol headroom and the
full output allowance. Read-only continuation preflight projects the lead request
against an in-memory copy. The runtime performs its own admission check at dispatch.
Paused reports list the saved artifacts with passing reviews alongside run status.

Implemented November 17, 2026. This addresses the restricted-investigation trial
that sent its follow-up draft to review instead of creating the requested final
artifact. The original trial, candidate contract and strict recovery metric are
unchanged. No paid continuation was run during this implementation.

## Opt-in host rule

A trusted host enables `task.context.recovery_finalization = {"version": 1}` for
tasks that require a separate final after bounded lead recovery. The controller
rejects malformed settings and requires the bounded recovery capability. The
restricted-investigation runner now enables this policy for fresh trials; existing
presets and tasks without the setting retain their behavior.

Before the lead can request review or complete, each submitted final must:

- Be authored by the lead and published after every closed follow-up result.
- Retain all those results through its evidence graph, directly or transitively.
- Pass the existing candidate, worker-retention, permission and independent-review
  requirements. Provenance is not proof of quality.

An old draft or a new artifact missing closure evidence is rejected before a
reviewer is spawned. The diagnostic identifies the needed closure artifacts;
the lead's recovery context also explains the next step. Decisions, results and
earlier reviews do not become final deliverables. Ordinary evidence reuse with no
follow-up does not require a duplicate artifact. An open follow-up still must
close before review, as before.

The policy is saved with checkpoints. Generic continuation cannot silently remove
or change it. This is a provenance/finalization rule, not a choice of recovery
source, a semantic correctness guarantee or a new swarm success metric.

## Saved restricted-investigation continuation

`examples.continue_worker_trial` now recognizes the unchanged `failed-approach`
candidate contract. Its read-only preflight checks the saved audit, settled
checkpoint, two completed workers, checked lead draft, evidence retention,
closed recovery and available lifetime reviewer capacity. It identifies whether
a new final is required. It loads no credentials and writes no run events.

When separately authorized to execute a legacy continuation:

1. Archive prior reports and retain the same task, workers, artifacts and charges.
2. Resume the assigned reviewer on the old draft, preserving its inspection and
   honest verdict. Do not retarget that reviewer or transfer its approval.
3. Enable the host finalization policy with an explicit audit event. This enforces
   the original prompt requirement without changing the saved candidate checker.
4. Let the lead create one new final, citing closed recovery and required worker
   evidence. Review of that new target waits for the old review to finish.
5. Obtain a fresh independent review of the new exact artifact, using an existing
   unused lifetime slot. Only that new final can complete this repair continuation.

The shared additional-call cap covers lead and both reviewers. Workers never rerun,
uncertain charges are never refunded, and the historical strict negative-source
metric remains unchanged. The runner admits at most one new review target per
repair continuation and preserves ordinary same-target finalization for the
baseline and complementary profiles. It also supports a settled pause after a
review finishes but before the lead submits/completes its final. Already completed
runs are rejected.

Default preflight for a saved directory:

```powershell
python -m examples.continue_worker_trial <saved-run-directory> --max-live-calls 10
```

This command is read-only without `--live`. `--max-cost` denotes a cumulative
cap including all prior spending, not an incremental allowance. The actual saved
restricted-investigation run passes preflight and needs a new final. Its old
cap cannot reserve the next calls; live continuation requires separate approval.
There is no automatic rerun, cap increase, worker replacement or review bypass.

## Validation and limits

Seven new free tests exercise review/completion rejection of old drafts, missing
closure, transitive retention, multiple closed investigations, opt-out and
no-follow-up behavior, invalid settings, policy persistence, and a complete legacy
continuation through distinct old/new reviewers. They verify unchanged workers
and audit prefixes, archive creation, retained uncertain accounting, the shared
call cutoff and rejection of completion when only the old draft has approval.

Full-suite result: **651 tests run, 635 passed, 16 optional skips**. All 442 local
documentation links resolve. The saved live trial's audit digest and candidate
contract are unchanged after read-only preflight. Local validation logs are
`build/recovery-finalization-suite-20261117.log` and
`build/recovery-finalization-targeted-final.log`.

The model still decides how to synthesize and explain the final. These tests prove
host enforcement and scripted continuation, not live effectiveness. Context size
and conservative admission reservations still affect budget headroom; this change
does not reduce reservations or increase the configured model-output allowance.

## Live continuation — November 17, 2026

One separately authorized continuation preserved the two completed workers and
resumed the original reviewer. After that old-draft review passed, the lead tried
to complete with the old draft. The new host guard rejected that action with the
specific finalization diagnosis. The lead then published a separate final citing
both reports, both proofs and the closed recovery result.

A different verifier independently inspected the new exact final and issued a
passing formal verdict. Read-only host readiness and independent schedule
arithmetic also pass. The original audit prefix, worker state, candidate contract
and all charges remain intact; there were no uncertain calls or budget overruns.
This validates the guard's corrective effect in one live example, not general
reliability or causal swarm benefit.

The run nevertheless remains **paused**: the lead's final completion request could
not reserve enough budget under the approved cumulative cap. Both review results
and the reviewed final are saved. A conservative reservation is not an additional
charge; admission was not weakened to force completion. The original strict
negative-source recovery metric remains false because the lead's earlier recovery
decision referenced the partial worker while using both findings.

Next: examine reservation headroom and duplicated context, and distinguish a
passing final review from completed-run status in reporting. Then separately
authorize a narrow continuation of the already reviewed final if appropriate.
Do not rerun workers, repeat reviews or republish that final merely to complete.
