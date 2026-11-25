# Recovery from a restricted live investigation

Implemented November 17, 2026; the first live trial paused before final acceptance.
See the dated assessment below. This is the next Section
2A experiment. The earlier live workers produced reusable solutions, so their
successful final results did not demonstrate recovery. The earlier accepted
recovery trial used scripted workers. Both results remain valid within that scope.

This new `failed-approach` profile gives two actual model workers bounded public
investigations. Worker 1 examines whether the baseline smoke-test start can remain
fixed. Worker 2 investigates useful dependency bounds and interval semantics.
The fixed start is an investigational hypothesis, not a final release requirement.
A dependency chain refutes that restricted approach while the overall release
remains feasible. Workers derive and report their own findings; the runner does
not inject worker responses or force negative outcomes. A worker may supply a
complete solution if it finds one.

The lead can reuse a complete solution, pause, or open the existing bounded
follow-up to construct and check a plan from incomplete contributions. This is
an explicitly designed recovery opportunity, not a claim of spontaneous failure,
spontaneous collaboration, or improved performance caused by multiple agents.

## Checks and interpretation

The new candidate contract checks structured dependency paths, their edges,
duration sums and scope. A `hypothesis_refutation` must prove a lower bound above
the hypothesized start for the correct job. `dependency_bound` can preserve useful
partial work. Neither artifact is a final deployment plan. Prose still requires
independent inspection: a valid bound does not certify every sentence or establish
that the bound is achievable.

Final acceptance still requires a valid schedule, both accounted worker reports,
all submitted contributions, and independent review of the exact final artifact.
The new reporting metric is separate from acceptance. It requires this recorded
chain before calling the result an accepted recovery:

1. A worker checks its own valid refutation before publishing a negative report
   that retains it.
2. The lead chooses a bounded follow-up referring to that worker and report.
3. Within its allowance, the lead publishes and checks a valid changed plan.
4. The lead closes the follow-up with findings citing that new plan.
5. A separate later final plan retains the closure and worker evidence and passes
   independent review and host acceptance.

`accepted_recovery_chain` records this chain. `live_worker_recovery_observed`
additionally requires the runner's real OpenAI provider, so scripted controls are
never advertised as live evidence. Neither field proves causal benefit or checks
all prose; the assessment retains a pending manual semantic review. Successful
reuse without a follow-up is reported as task success without demonstrated recovery.

## Running and spending

Free preflight, without credentials, network or a run directory:

```powershell
python -m examples.live_worker_recovery --profile failed-approach
```

Live execution requires a separately authorized dollar cap, shared API-call cap,
fresh output directory, model/reasoning settings and explicit accounting prices.
Use `--request-timeout 90` for the planned GPT-5.4/medium trial, based on the prior
review continuation. This does not change application defaults. All roles share
the same caps; failed or uncertain usage remains accounted. No automatic rerun,
action retry or budget increase is added.

The runner saves the task/contract manifest, usage, result, trace and readable
assessment. Existing saved runs and candidate contracts remain unchanged. The
specialized `continue_worker_trial` runner now supports this profile, with
[host finalization and a distinct review of any new final](recovery-finalization.md).
Its preflight is read-only; paid continuation needs separate authorization.
A pause is not permission to start a replacement trial.

## Free validation

Nine test methods cover real controller execution with scripted negative/partial
investigations, bounded recovery, independent verification, retained evidence,
successful reuse without falsely claiming recovery, malformed proofs, wrong scope,
invalid finals, missing reports and unfinished workers. Projection mutations reject
unchecked/unsupported refutations, wrong-worker decisions, nonnegative reports,
missing closure, missing/excess follow-up actions, late repair checks and reused
finals. Shared call and dollar cutoffs, audit/usage reconciliation, keyless preflight
and refusal to overwrite output are also checked. These controls use no API credit.

Full suite: **652 tests run, 636 passed, 16 optional skips**. The keyless preflight
passes and 433 local documentation links resolve. Local test log:
`build/failed-approach-suite-20261117.log`.

Generalization beyond this small schedule remains unproven.

The later [saved finalization continuation](recovery-finalization.md#live-continuation--november-17-2026)
produced the separate final and passed its independent review. The run remains
paused before the lead's last completion call; the original trial below is retained
as history, and its strict negative-source metric remains false.

## First live trial — November 17, 2026

One separately authorized GPT-5.4/medium trial used two live workers, a live lead
and an independent verifier. It stopped within its dollar and call limits; no
rerun, cap increase, provider failure, uncertain charge or audit failure occurred.
Accounting used the documented standard input/output rates from the
[official model page](https://developers.openai.com/api/docs/models/gpt-5.4).

The workers produced genuine checked negative/partial investigations. The first
proved smoke cannot remain at minute 11; the second established cutover's lower
bound of 14. Neither claimed a complete solution. The lead read both reports,
opened a bounded follow-up, constructed a valid schedule with smoke at 12, and
closed with findings after one work action. Independent local arithmetic agrees
with both bounds and the complete schedule; the draft preserves both reports
and both supporting artifacts.

The run did **not** complete. The lead chose the partial worker as the formal
follow-up source, although it explicitly used and retained the negative finding.
The original strict negative-source metric therefore remains false. This is
useful mixed-evidence synthesis, not the exact predefined recovery chain.

The lead also sent its follow-up draft directly to review rather than publishing
the requested separate final artifact retaining the closure. The generic host
schedule and worker-retention gates allowed that review; the extra experimental
finalization requirement was prompt guidance and an assessment condition, not a
review-start guard. The verifier published sound schedule inspection evidence but
did not address that lifecycle omission and had not issued a formal verdict when
budget admission paused the run. Positive review prose is not final acceptance.

Remaining allowance could not reserve the next reviewer or lead request. The
reservation requirement is an admission estimate, not an additional charge. All
work and the original assessment remain saved; an incomplete trial is not marked
successful merely because the local schedule arithmetic passes.

The follow-up implementation adds and tests an opt-in finalization guard for tasks requiring a separate
final retaining closed recovery evidence, while preserving ordinary reuse. A
compatible saved continuation now passes free controls and actual read-only
preflight; [details and remaining limits](recovery-finalization.md). Do not force
the lead to select a particular source solely for a metric; preserve the original
metric and consider broader mixed-evidence observations separately. Review context
size and reservation headroom before setting another live cap. This trial does not
establish causal swarm benefit or unattended recovery reliability.
