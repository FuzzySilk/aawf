# Choosing a team preset

Implemented November 4, 2026. The dashboard and `aawf run` now offer the same
host-owned presets. Existing behavior remains the default when no preset is chosen.
Presets resolve to the versioned organization contract before execution; they do
not override budgets, permissions, review results or saved-run policies.

| Preset | Work arrangement | Communication and review |
| --- | --- | --- |
| Solo | One solver, no workers | Independent verification explicitly disabled |
| Flexible harness | Lead alone, adaptive hiring or fixed assignments | Required, optional or disabled independent review. Direct peers by default. |
| Coordinated Team | Fixed workers with separate assignments | Existing lead relays; shared files are not isolated; required independent final review |
| Collaborative Swarm | Fixed workers tackling the full goal with different declared approaches | Direct peer exchange; required independent final review |
| Controlled Experiment | Choose decomposition, independent attempts or collaborative exploration | Choose a compatible communication policy; required independent final review |

Controlled Experiment starts **one run** under selected conditions. It is not an
automatic multi-run comparison or a claim that the conditions improve quality.
Independent attempts require isolated communication. Collaborative exploration
allows direct peers or explicit lead handoffs. Both isolated and lead-only
experimental policies require **artifacts-only execution** at present.

## In the dashboard

Start the dashboard normally:

```text
python -m aawf gui
```

If it was already running during an update, restart the process and refresh the
page. Select **How should the agents work?** below the budget fields.

- Solo clearly states that there is no independent review.
- Coordinated Team uses **Worker assignments**, one per line, in Advanced settings.
- Collaborative Swarm uses **Worker approaches**, one per line; every worker gets
  the full objective. Two approaches are supplied initially and can be edited.
- Controlled Experiment also exposes strategy and communication choices.
- Same-problem presets offer an optional **Reserve one verifier slot for the final
  combined result** checkbox. This selects V5, protects capacity within the
  existing reviewer pool, and requires all worker submissions before that slot
  can be used. It defaults off. [Rules and CLI option](swarm-efficiency.md).
- Artifact-only exploration also offers **Allow partial and unsuccessful
  investigation reports** (V6), **Track work with host progress cards** (V7),
  **Allow bounded lead recovery decisions** (V8) and **Use simplified recovery
  actions** (V9, experimental). Later options include the earlier ones and reserve
  final-review capacity. Workers account for candidate, partial, negative,
  inconclusive or blocked investigations; final acceptance remains strict.
  Progress cards appear in the **Progress** tab. Recovery lets the lead reuse
  evidence, perform bounded follow-up work or pause; it does not replace workers.
- Set **Concurrent solvers** and **Verifier slots** for team presets. The form shows
  the required lifetime slot count. It does not change the dollar budget or agent
  allowance automatically. The backend rejects insufficient capacity before
  loading the provider or starting work.

Team defaults reserve one lead, two workers and two lifetime verifier slots: five
slots total. A run may use only one reviewer; the other slot permits a fresh review
if needed. Concurrency defaults to two solver turns, including the lead but excluding
verifiers. Adding a third approach requires six lifetime slots with that reviewer pool.

For programming, workers retain disjoint file ownership and the existing optional
per-worker file assignment controls. Overlapping work objectives do not permit
overlapping writes. Independent final review remains read-only.

**Artifacts only** grants no file, Python or web tools. Results are published as
artifacts and readable reports. Clear Python build, project import, file assignment
and web settings before selecting it; incompatible settings are rejected, not
silently discarded. The controller enforces this boundary as well as the form.
Restricted programming/research workspace isolation remains C4 work.

## Worker briefs

For a fixed Python team with separate assignments, enable **Build & test a
Python program**, enter the assignments in **Advanced settings**, then open
**Worker briefs (optional)**. Enter up to 8,000 characters for the worker that
needs the information. Select **Give independent verifiers a copy** if reviewers
should check the result against the original requirements.

For example, Worker 1 can implement an exporter while Worker 2 has the customer's
column layout and writes a regression test. The brief reaches Worker 2 directly.
How the implementer learns the layout depends on the team's communication policy
and the agents' decisions. Verifiers with access receive the user's original text.
Agents may quote it in messages, files and artifacts. The local run database and
full trace contain task inputs, including the briefs.

The CLI numbers workers in the order of the repeated `--worker` options. This
example previews the settings without spending API credit:

```text
python -m aawf run "Build a CSV exporter" --preset coordinated_team --python-sandbox --worker "Implement the exporter" --worker "Test the customer layout" --worker-brief 2 "Columns must be Queue, Title, ID in that order." --review-brief 2 --preview
```

Remove `--preview` to start the run with the configured provider and budget.
Briefs and reviewer access survive continuation with the original assignments,
even when two workers have the same objective. Unsubmitted brief text stays in
the current dashboard page and clears on refresh.

## Command line

Preview the resolved configuration without credentials, model calls, Docker checks
or a new run directory:

```text
python -m aawf run "Compare alternative designs for a small task tracker" --preset collaborative_swarm --max-cost 1 --preview
```

Remove `--preview` to start the configured provider. Normal live runs use API credit.
Examples below are previews so they can be inspected safely:

```text
python -m aawf run "Draft a short project plan" --preset solo --max-cost 0.50 --preview

python -m aawf run "Design a small CSV summarizer" --preset coordinated_team --worker "Design parsing and validation" --worker "Design summaries and output" --max-cost 1 --preview

python -m aawf run "Review a proposed queue design" --preset collaborative_swarm --approach "Construct a minimal design" --approach "Look for failure cases and alternatives" --solver-limit 2 --verifier-slots 2 --max-cost 1 --preview

python -m aawf run "Compare ways to organize a small volunteer project" --preset controlled_experiment --artifact-only --strategy independent_attempts --communication isolated --max-cost 1 --preview

python -m aawf run "Explore designs for a small task tracker" --preset collaborative_swarm --artifact-only --simple-recovery --preview
```

For fixed-team Python builds, `--worker-files` accepts one JSON array per worker.
In PowerShell, for example: `--worker-files '["parser.py", "test_parser.py"]'
--worker-files '["summary.py", "test_summary.py"]'`. This also requires
`--python-sandbox`. An empty array makes that worker investigation-only.

Explicit contradictions are errors: for example `--single` with a swarm preset,
worker assignments with an exploration strategy, or team-specific overrides with
Solo. Omitting the preset preserves the existing adaptive behavior; `--single`
continues to work. The scripted demo keeps its own settings.

## Saved runs and reports

The resolved organization is saved, and the report includes the selected preset
and artifacts-only capability scope. Continuation retains the saved organization,
approaches and capabilities. The new-run form cannot change a paused run's preset.
Artifacts-only runs cannot be upgraded to shared tools during continuation; start
a new run for that change. Completed workers and their results are reused.

The dashboard request API accepts `preset`, a `team` settings object and the
boolean `artifact_only`. `team` may contain `max_active_solvers` and `verifier_slots`
for teams, `approaches` for exploration, and `strategy`/`communication` for controlled
experiments. Do not combine `preset` with an explicit `organization`; the latter
remains available for host-selected advanced declarations. Artifacts-only requests
can now use restricted V3/V4 policies through both CLI and dashboard.

The optional `team.investigation_outcomes`, `team.work_ledger`, `team.lead_recovery`
and `team.simple_recovery` booleans select V6–V9. Their CLI equivalents are
`--investigation-outcomes`, `--work-ledger`, `--lead-recovery` and `--simple-recovery`.
They require an exploration strategy and artifact-only scope; explicit contradictory
settings are rejected. Candidate self-checks and bounded corrections additionally
require a host-supplied candidate contract. Checking a box does not generate a
deterministic checker for an arbitrary goal.

See [investigation outcomes](investigation-outcomes.md), [progress cards](work-ledger.md)
and [simplified recovery](simple-recovery.md) for the precise contracts. Small
[live-worker trials](live-worker-recovery.md) and a [complementary-evidence trial](complementary-evidence.md)
have since completed final acceptance. Those narrow results do not establish
general swarm reliability or a causal advantage from peer messages.

## Original preset validation — November 4, 2026

Fourteen new tests cover preset resolution, unchanged legacy behavior, strict review
selection, capacity/conflict rejection, keyless CLI previews, an actual CLI run with
a scripted provider, dashboard execution, capability boundaries and continuation.
The browser control rejected an undersized swarm and completed an isolated experiment
through the real form and readable report using a deterministic local provider.

**Real API spending: [amount omitted].** Synthetic usage/cost entries in test reports exercise
accounting; they are not paid model calls. No new Docker trial was required for this
configuration/UI change. Real-model swarm collaboration and semantic review quality
remain unvalidated by these controls.

Full regression suite: **450 tests: 434 passed, 16 opt-in skips**. JavaScript syntax
validation passed. The browser control used a separate local test server, with no
credentials loaded and no access to the user's live run history.

## Proposed flexible harness profile

**Available in the dashboard and CLI as of December 1, 2026.**
In the dashboard choose **Flexible harness**, **Lead works alone**, and
**Required** to assign one solver and a separate reviewer. One verifier slot
covers one review. Set two if a repair may need a second review. The global
agent allowance must cover the lead plus the configured worker and verifier slots.

Preview the equivalent CLI task without spending API credit:

```text
python -m aawf run "Write a packing decision for 17 rolls in bags of four" --preset flexible --delegation disabled --review-policy required --verifier-slots 1 --max-agents 2 --artifact-only --preview
```

Remove `--preview` and choose `--provider openai` with a configured model and
run budget for live execution. For fixed delegation supply one `--worker`
assignment per worker or use repeated `--approach` options to investigate the
shared objective. For adaptive delegation, `--worker-slots` limits hires.
The first optional review can be skipped. A failed or unresolved verdict makes
a passing final review mandatory. Reports state both the policy and the actual
outcome. A fresh live test completed the packing task with one solver and one
independent verifier. Other policy combinations have local test coverage.

Select this profile explicitly when creating a task. An omitted profile keeps
the existing CLI, dashboard and saved-run behavior. Record the resolved profile
version and settings in the run manifest so a resumed run uses its original policy.

The operator supplies an objective, success criteria, inputs, a host-approved tool
set and a budget. The setup screen previews the following choices before starting.

| Operator choice | Behavior |
| --- | --- |
| Delegation disabled | The lead does the work. Independent review may still use a separately budgeted verifier. Worker capacity is zero. |
| Adaptive delegation | Start with the lead. It may work alone or recruit within the worker, depth and concurrency limits. |
| Fixed team | Start the declared workers with named assignments or exploration approaches. Each accounts for its investigation, including a negative or inconclusive result. |
| Required review | Completion requires an independent passing verdict on the exact final deliverable and all applicable host checks. |
| Optional review | The lead may submit an unreviewed deliverable when applicable host checks pass. An outstanding review must settle first. A failed verdict on the selected deliverable requires repair and fresh review. |
| Disabled review | Allocate zero verifier slots and expose the review state as disabled in the final report. |

Default this explicit profile to adaptive delegation, required review and the
existing finite run limits. Let the operator select direct peer communication or
a supported restricted policy. Retain host enforcement for every channel, including
artifact visibility. Refuse unsupported combinations at setup, for example an
isolated worker team with a shared writable project directory. Reject a missing
verifier slot when review is enabled. Where today's single mode couples a solo
solver with disabled review, a future implementation needs separate worker and
review controls to express a solo solver with required review.

For a writing task, an operator could choose adaptive delegation and optional
review. The lead could return its own draft, or invite an editor and credit that
contribution. For a programming task, the operator could grant isolated Python
tools, choose fixed workers and require verification. For a research swarm, workers
could exchange source evidence directly and report unsuccessful searches. The lead
selects what to include, and each final claim retains its source requirements.

Implementation acceptance should exercise all three delegation choices, all three
review choices, an unsupported request, and replay of a saved strict run. The
profile selector belongs in both the CLI and dashboard backed by the same host
resolver. No existing preset should select this profile implicitly.
