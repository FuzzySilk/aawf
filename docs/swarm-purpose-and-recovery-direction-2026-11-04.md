# AAWF swarm purpose, communication, and recovery direction

Date: **November 4, 2026**

Status: **Agreed design direction and proposed experiments. Implementation remains pending.**

This summarizes the owner's discussion with the coding assistant following the [harness and communication research](swarm-harness-communications-research-2026-11-04.md). It records what we want to build and investigate, while preserving the distinction between an idea, an implemented capability, and a demonstrated result. It supplements the [roadmap](ROADMAP.md); it does not remove earlier commitments or rewrite completed milestones.

## The central principle

> **Allow varied outcomes, preserve useful evidence, let the lead adapt the search, and keep final verification strict.**

An exploratory swarm should require **every worker to account for its investigation**, not **every worker to solve the problem**.

A worker can finish an investigation honestly without discovering a successful solution. Its contribution might be a tested component, a supported observation, a counterexample, a rejected approach, or a clear account of what remains unknown. The swarm can use those contributions to produce a result that no individual worker produced alone.

Accepting an investigation report is not accepting its claims as true, and neither is acceptance of the final deliverable. These must remain separate decisions.

## What the swarm is supposed to do

AAWF remains a practical harness for individual agents, coordinated teams, and communicating swarms doing programming, research, writing, and other useful work. Controlled comparisons help us understand the harness; comparison itself is not its sole purpose.

In exploratory swarm mode, agents should be able to:

- Investigate different approaches to the same objective, including overlapping work where authorized.
- Communicate directly, share evidence, challenge assumptions, and use each other's discoveries.
- Preserve useful results from approaches that do not solve the whole problem.
- Revise or abandon approaches when evidence warrants it.
- Combine compatible contributions into a new candidate and check that combination.
- Finish with an independently checked deliverable, or pause with useful work and an honest explanation of what remains.

Different approaches are permitted, but labels alone do not establish diversity. Similarly, sending messages or citing a peer artifact does not establish useful collaboration. We want evidence that a contribution informed a decision, correction, test, or synthesis; a supported explanation for rejecting a peer suggestion also counts as meaningful handling.

Exploration does not guarantee eventual success. The harness should make unsuccessful work informative and recoverable while limiting unproductive repetition.

## The mismatch we identified in current exploration behavior

Current exploration assigns the full objective to each worker and requires recorded completed attempts before final synthesis. Its guidance says a critique alone is insufficient when the task also requests a proposed solution. Its completion policy rejects unresolved blockers, missing artifacts, or artifacts owned by another agent with one combined message. Relevant code is in [`aawf/exploration.py`](../aawf/exploration.py).

These rules, together with candidate-validation contracts, can make an exploratory run brittle when a worker reaches an honest dead end. They can also confuse a worker's submission obligations with the lead's final acceptance obligations.

The precise finding is **not** that every worker completion currently passes through a universal successful-solution check. The policy already mentions bounded findings. The problem is that unsuccessful but accountable investigations do not yet have a sufficiently explicit outcome contract and consistent route through the workflow.

We want to separate:

| Decision | Meaning |
|---|---|
| Investigation accounted for | The attempt has a usable report of its work, evidence, outcome, and limits. |
| Contribution checked | Specific claims or components have the stated supporting checks. |
| Contribution selected | The lead chooses to use the contribution, with a reason and dependencies. |
| Final deliverable accepted | The assembled result satisfies the original requirements and configured independent verification. |

No required feature disappears merely because the worker assigned to it could not finish. An unsuccessful branch may close while the corresponding objective remains open for reassignment or repair. A crashed worker is recorded as interrupted, not credited with a completed investigation it never submitted.

## Varied worker outcomes

| Outcome | Required account | Possible lead response |
|---|---|---|
| Candidate solution | Candidate artifact, checks performed, known limits | Check it, compare it, or request repair. |
| Useful partial result | Component or finding, evidence, dependencies, untested aspects | Reuse a checked portion or assign follow-up work. |
| Disproved approach | The particular approach and supporting counterexample or failed check | Avoid that approach under those conditions; preserve the evidence. |
| Inconclusive investigation | What was tried, what remains unknown, useful artifacts, suggested next step | Continue, redirect, or close the branch. |
| Execution blocker | Specific capability, dependency, permission, or resource preventing work | Resolve within authority, reassign if allowed, or pause. |

A negative result must not overclaim: failing to find a solution does not prove none exists. A failed test may disprove a candidate without disproving the whole approach. The report should state the narrow conclusion the evidence supports.

## Communication and host-managed coordination

Preserve direct peer communication in modes that permit it. Add a consistent host-owned work ledger so agents do not have to reconstruct workflow state from conversation alone.

The ledger should identify the obligation, owner, assignment attempt, dependencies, state version, artifact revisions, checks, remaining defects, and permitted next actions. A compact progress card should be refreshed at action boundaries. Long-running operations can report host activity without spending a model call on a conversational check-in.

Track three distinct properties:

1. **Liveness:** a request or worker is still active.
2. **Progress:** new evidence, a meaningful revision, a narrowed uncertainty, or another substantive change occurred.
3. **Validity:** a result satisfies its applicable checks.

Message delivery is not proof of understanding. A heartbeat is not proof of progress. Agreement between agents is not proof of correctness.

Communication should have bounded queues and explicit intent, such as a question, finding, revision request, or informational update. Routine acknowledgements must not create endless acknowledgement exchanges. Work and message identities should support duplicate detection; version checks should prevent stale results from replacing current work. Future remote workers may need leases and retry-safe delivery, but an external message broker is not a prerequisite for improving the current local runtime.

The host should explain the exact reason a transition was denied, including the relevant artifact revision and unmet obligation. It should distinguish a real dependency wait from a stopped dependency that waiting cannot resolve.

## Reasoning and combining useful pieces

Communication repairs alone will not fix invalid reasoning. The latest assessed trial showed resumed waits alongside repeated invalid candidates and confusing completion feedback. We need to investigate those causes separately, as documented in the earlier research report.

The proposed workflow is:

**Independent proposals → bounded discussion → execution → checks → recovery → reusable lessons.**

This is an experiment to evaluate, not a mandatory ceremony for every task. Simple tasks should remain simple. For suitable exploratory tasks, a short planning phase could expose assumptions and competing approaches before expensive execution. Independent initial proposals may help preserve alternatives before peer discussion; we need to test whether that helps in practice.

For synthesis, retain contribution provenance, scope, artifact revisions, dependencies, and validation status. The lead should explain what it adopted, modified, or rejected. Validate the assembled result again: individually useful pieces can be incompatible or introduce failures when combined.

Different models, different reasoning-effort settings, and selective escalation to a stronger diagnostic model are proposed experiments. They are not established fixes. Change one factor at a time where practical, and measure accepted outcomes against total cost, including failed attempts and review. More tokens or more agents should not be treated as success criteria.

The coding assistant's ability to diagnose a saved run is not a controlled model comparison. Access to code, selected logs, executable checks, and hindsight changes the task substantially. We must not infer a model advantage from that difference alone.

## Failure and recovery policy

The lead should be able to make reasoned recovery decisions within the configured authority and remaining budget. It may continue an existing worker, redirect an approach, request a focused test, combine findings, close a branch, or launch another agent when the selected mode permits it.

Each recovery should record the failure category, evidence, intended change, expected result, and bounded allowance. “Keep going” without a changed hypothesis or action is not an adequate recovery strategy.

| Failure category | Intended handling |
|---|---|
| Candidate violates a known requirement | Give concrete feedback and repair the affected part. Preserve the previous candidate and its check result. |
| Repeated ineffective correction | Change approach or use a bounded diagnostic step; pause if further effort is not justified. |
| Productive dead end | Record the supported negative result and redirect resources if appropriate. |
| Missing tool, permission, or input | Report the specific blocker; do not repeat a denied action or invent evidence. |
| Required worker stops | Reassess the unmet obligation; do not leave agents waiting indefinitely for an impossible event. |
| Temporary transport failure | Retry only under bounded, duplicate-safe semantics; retain complete accounting. |
| Uncertain side effect | Reconcile the operation before repeating it. |
| Exhausted budget or turn allowance | Save progress and expose remaining work for authorized continuation. |

Adaptive exploration and controlled fixed-population experiments need different permissions. A lead must not silently replace workers in an experiment whose population is fixed. New recovery behavior must be explicit and versioned, preserve lifetime and concurrency limits, reserve necessary verification capacity, and never automatically increase the user's spending cap.

## A library of incidents and discoveries

We want to explore reusable memory from prior work: root-cause analyses, recurring pitfalls, successful techniques, and useful discoveries.

An entry should contain:

- The symptom or discovery and the conditions under which it occurred.
- Relevant task, tool, model, and configuration versions where available.
- Evidence and reproduction or validation steps.
- A confirmed cause or explicitly labeled hypothesis.
- A correction or reusable technique, with known limitations and counterexamples.
- Provenance, review status, and superseding or contradictory entries.

Agent-proposed lessons begin as unverified. Promotion to a trusted lesson requires appropriate evidence and review. Retrieve a small relevant subset rather than inserting the entire history into every prompt. Scope retrieval to authorized data; a shared library must not leak private task material. Remembered advice cannot override current requirements, permissions, budgets, or independent verification.

The library is initially a source of hypotheses and tested practices, not automatic model training and not proof that future agents will avoid the same mistakes.

## Implementation and experiment sequence

The direction was agreed November 4. Progress annotations below were added November 16;
the discussion above remains the original design record. See the [implemented V6 scope](investigation-outcomes.md).

- [x] Split completion-denial categories and capture bounded structured references/counts (November 16).
- [x] Define a versioned investigation-outcome contract, including partial, negative, inconclusive, and blocked outcomes (V6 artifacts-only, November 16; broader tool handoffs remain pending).
- [x] Specify which outcomes satisfy investigation accounting and preserve original final objective requirements (V6, November 16).
- [x] Add the smallest host-owned work ledger and readable progress card, building on existing records and checks (V7 artifacts-only, November 16; see [scope and limits](work-ledger.md)).
- [ ] Add bounded recovery decisions and handling for stopped dependencies and repeated ineffective attempts.
- [x] Add initial V8 lead recovery decisions for accounted or stopped workers: evidence reuse, bounded lead-owned follow-up, or host-continuation pause (November 16; [scope](lead-recovery.md)). Worker restart/reassignment and broader tool workflows remain outside this completed slice.
- [x] Add the initial opt-in candidate correction policy: referenced plans, cumulative solver allowances, unchanged/stale rejection and free scheduling controls (November 16; [scope](bounded-corrections.md)). This does not complete stopped-worker recovery or adaptive reassignment above.
- [x] Test that unsuccessful investigations can contribute evidence while invalid final results still fail acceptance (local scripted controls, November 16; live effectiveness remains unvalidated).
- [ ] Test duplicate delivery, stale revisions, cancellation, continuation, and accounting with free local controls.
- [ ] Run a separately budgeted small correction experiment before another full swarm.
- [ ] Evaluate bounded planning, reasoning effort, and model diversity through focused comparisons.
- [ ] Demonstrate synthesis that uses checked pieces from multiple attempts, including an unsuccessful attempt, with independent final verification.
- [ ] Design a scoped incident/discovery library and evidence-based promotion policy.

The originally proposed diagnostics, investigation contract and minimal ledger are now implemented in the scoped versions above. Bounded candidate corrections have local controls; the next experiment is a separately budgeted live correction probe, followed by broader recovery decisions. Keep model reasoning evidence distinct from scripted enforcement tests.

## What remains unchanged

Keep existing single-agent and team workflows, programming and research capabilities, direct peer communication options, GUI, exports, audit history, budgets, permissions, and independent verification. Preserve old checkpoints and experimental semantics through explicit versioning rather than retroactively reclassifying past runs.

Final acceptance remains strict. A swarm with several unsuccessful branches can succeed if its final deliverable passes the required checks. A swarm with many completed reports still fails to deliver if no valid final result is produced. The reports remain useful work, and the run should make that distinction clear.
