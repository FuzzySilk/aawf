# Host work ledger and progress cards (V7)

Implemented November 16, 2026. This adds the first communication/coordination ledger from the [agreed swarm direction](swarm-purpose-and-recovery-direction-2026-11-04.md). It builds on [V6 investigation outcomes](investigation-outcomes.md).

## What it does

The host persists a work card for each solver: the lead and each worker. Cards record assignment, execution state, outstanding obligations, actual wait targets, required worker dependencies, recent artifacts with hashes, deterministic check results, and accounted investigation outcomes. A revision increases only when the recorded card changes. A repeated read does not create another revision.

The lead can see whether required investigations are still active, have stopped without a submission, or have been accounted for. Workers see their own progress card. Cards supply a next-step explanation based on host facts; they do not introduce an agent action, permission, or acceptance override.

The GUI has a **Progress** tab with readable cards, and downloadable run reports include a **Host work ledger** section. The JSON records and audit events remain available. The owner-facing dashboard shows all recorded solver cards, subject to its existing local access controls; model context applies the stricter per-agent filters described below.

## Selecting it

Choose an exploration preset, select **Artifacts only**, and enable **Track work with host progress cards**. This explicitly selects organization V7, which includes investigation outcomes and the final-review reserve. Older presets and saved runs keep their original versions. The option does not increase any budget or create additional agents.

CLI preview, with no model or credential access:

```powershell
python -m aawf run "Investigate competing approaches" --preset collaborative_swarm --artifact-only --work-ledger --preview
```

For a preset request, use `team.work_ledger: true`. Custom hosts can use `OrganizationV7`. V7 inherits V6's artifacts-only restriction. Explicitly disabling investigation outcomes while enabling the ledger is rejected. Reload the GUI after restarting its server to pick up the new form and runtime.

## What the states mean

| State | Meaning |
|---|---|
| Pending | Execution has not started or is prepared for authorized continuation. |
| Working | Solver is active without a recorded unresolved wait. This is not a claim of useful reasoning. |
| Waiting | An event-driven wait is registered. Consult dependencies and the eventual wake reason. |
| Needs attention | A solver or its dependency stopped, or completion accounting is incomplete. No automatic recovery is performed. |
| Paused | The solver paused or exhausted its allowance. Continuation remains a host decision. |
| Accounted | A worker submitted a V6 investigation outcome. Claims and the final solution are not thereby approved. |
| Completed | The lead reached the existing host completion path. Consult exact-artifact reviews and the final result. |

A completed worker report satisfies that worker's accounting obligation. It does not satisfy the lead's final acceptance obligation. Missing workers, stopped workers without reports, and candidates that fail checks cannot be disguised as finished work by writing status text in an artifact.

## Activity, evidence, and correctness stay distinct

Cards show the last recorded activity separately from the last artifact publication, candidate-check result, or investigation submission. Messages and model requests change activity, but do not count as new evidence. Reusing a cached check does not add another check result.

Even a new artifact or a passing deterministic check does not prove semantic progress. A worker can publish the same mistaken idea in a new artifact. This version deliberately makes no quality score or automatic no-progress judgment. Historical denial categories are labeled as historical and are not assumed to remain active blockers.

No heartbeat model calls or periodic status prompts are added. Long requests display their last recorded activity; this is not a failure detector or a guarantee that a remote process is alive. True remote leases, timeouts, and uncertain-side-effect reconciliation remain separate work.

## Persistence and continuation

`aawf/work_ledger.py` rebuilds cards deterministically from canonical events and agent state. Cards are saved as versioned `work_item` records with `WORK_ITEM_UPDATED` audit events. Each card revision and its own audit event commit atomically using the existing SQLite store.

Canonical action events and the derived card are separate commits. This is a rebuildable projection, not a transactional outbox or an exactly-once external execution system. Existing clean-checkpoint requirements still govern continuation after interruption.

Cards refresh at action boundaries, lifecycle events, and context preparation. Unchanged cards are not rewritten. On clean continuation, the persisted projection is checked against the saved canonical records before work resumes. This preflight is read-only. Inconsistent cards fail closed; the implementation does not silently rewrite a damaged trace. Resuming keeps worker submissions, artifact identities, history, and cumulative usage; accounted workers are not rerun.

The organization version is immutable across continuation. V1–V6 runs do not receive new work records or new model-context cards. The generic context-recall API recognizes `work_progress`, returning an empty object where unavailable.

## Visibility and limits

- Workers receive only their own card. Existing peer messaging and authorized artifact reads remain available.
- A lead receives permitted solver cards. Under isolated communication, unfinished workers expose only the roster status already allowed by policy; drafts, checks, and outcome metadata stay hidden until completion.
- Verifiers receive no work-progress context and cannot retrieve it through context recall. Review evidence boundaries remain unchanged.
- Disabling agent visibility also disables model-facing progress cards.
- Model context contains at most eight cards, with an explicit omitted count. Each full card includes at most five recent artifact references and three recent checks, plus totals. The owner-facing GUI and reports retain all recorded cards.
- Cards add context bytes and can therefore add model input cost. Their host computation uses no API calls; existing estimates and reservations account for the context. No token savings or better live reasoning is claimed.
- The first implementation scans existing run history to rebuild a small team's projection. It is intended for current small swarms, not a claim of readiness for thousands of agents.

## Validation and next work

Free deterministic tests cover explicit opt-in, version compatibility, stable revisions, artifact hashes, activity/evidence separation, cached checks, waits and stopped dependencies, accounting versus final acceptance, isolated-team visibility, verifier isolation, readable reports, read-only continuation, preserved worker work, and rejection of inconsistent saved projections. CLI/form checks cover the selection path without provider calls.

Validation on November 16: the full Python suite ran 544 tests, with 528 passed and 16 optional skips. JavaScript syntax, form-selection controls, Progress rendering controls, and the V7 CLI preview passed. The rendering checks use a local DOM stub, not a visual browser inspection. No live API calls or API credit were used.

Progress cards have since been exercised within the [V9 recovery](simple-recovery.md)
and [live-worker trials](live-worker-recovery.md). Their isolated effect on quality
or cost has not been measured. [Bounded candidate corrections](bounded-corrections.md)
add an opt-in host contract; their consumed allowance appears on these cards.
Adaptive reassignment, automatic worker restarts, stronger liveness detection,
broad programming/research work-item contracts and the incident/discovery library
remain pending.
