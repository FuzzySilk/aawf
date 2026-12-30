# AAWF roadmap and progress

Updated December 30, 2026. This consolidates the open work in the detailed TODO,
reliability plan and owner-confirmed design commitments. It is an ordered backlog,
not a promise that every research idea must ship before the harness is useful.

AAWF is a reusable framework for running individual agents, coordinated teams,
and communicating swarms on useful programming, research, writing and other tasks.
It also provides controlled experiments to determine when different collaboration
strategies improve quality, speed or cost. These are complementary core objectives.
Reliability remains the immediate priority; small-swarm work begins after a finite
successful coordination baseline, without waiting for every later feature.

The owner approved this priority revision on November 3, 2026. The revision retained
all 65 pre-existing checklist items (then 22 completed, 43 open); subsequent dated
milestones update progress below. Original section numbers remain for traceability; new sections 1A, 2A and
6A add the agreed work. Section numbers identify work areas, not a strict waterfall.
See the [revision and old-to-new mapping](roadmap-revision-2026-11-03.md) and the
[unaltered previous roadmap](ROADMAP-before-swarm-priorities-2026-11-03.md).

The November 4 discussion adds an agreed [swarm purpose and recovery direction](swarm-purpose-and-recovery-direction-2026-11-04.md),
informed by the [communication research](swarm-harness-communications-research-2026-11-04.md).
Its central distinction is that every worker must account for its investigation,
but every worker need not solve the problem. Varied outcomes, checked contribution
reuse, host-managed coordination, bounded lead-directed recovery, and a proposed
lessons library are documented there. Implementation and experiments remain open;
this design record does not mark existing milestones complete or relax final verification.

## What comes next

**December 30, 2026** — [Section 9](#9-aawf-as-a-reusable-agent-execution-service)
is the current implementation track. See also [future enhancements](#additional-future-enhancements).
The earlier sequence below records how the harness developed.

### Earlier priorities

1. **Minimal reliable baseline achieved:** the saved repair completed independent
   review and host acceptance. A subsequent fresh two-worker trial passed strict
   contribution retention, independent behavior/README checks and both original
   worker suites separately executed by the lead and verifier. Cost [amount omitted]
   under the approved [amount omitted] cap. Earlier failures remain recorded. Broader reliability,
   typed repair submission and failing-preserved-suite recovery still need live
   coverage, but do not block this finite baseline.
2. **Configurable organization — in progress:** C1 now defines and validates
   versioned strategy, population, concurrency, topology and verification settings.
   C2 population/role-capacity admission and solver concurrency are implemented
   and locally tested. V3 now enables bounded direct-peer fixed teams; C4 restricted
   policies work for artifact-only runs and reject shared tools. V4 adds C3 fixed
   same-problem exploration with declared approaches and audited attempt coverage.
   C5 CLI/GUI presets and artifacts-only experiment entry points are now implemented.
   The first bounded live swarm trial was assessed but did not pass: invalid
   worker plans, duplicated context and exhausted final-review capacity prevented
   accepted completion. Focused artifact-only context and an opt-in V5 final-review
   reserve are now implemented and locally tested. Event-driven peer waits,
   closed-cycle prevention and stable agent names are also locally validated.
   Review waits now distinguish preliminary notes from reviewer completion;
   final-selection guidance preserves exact-artifact approval boundaries.
   Typed ordinary-artifact publication and host-derived author labels are now
   implemented, with role guidance and free recovery/privacy controls.
   Optional candidate self-checks and review-readiness contracts are now implemented
   and locally validated. Completed-submission provenance gates, capability-aware
   action choices and host coordination diagnoses are also implemented and locally
   tested. Further exact-text transport deduplication is implemented and locally
   measured without changing canonical records or budget accounting. Opt-in V6
   investigation outcomes and precise completion diagnostics are now implemented
   for artifacts-only exploration; workers can account for partial, negative,
   inconclusive and blocked attempts without accepting their claims as solutions.
   Opt-in V7 now persists host work cards and exposes a Progress tab, readable
   report section and privacy-filtered model context. Opt-in candidate correction
   plans and cumulative per-solver limits now have free scheduling controls and
   continuation tests. A focused live correction now passes. The first live lead
   recovery trial did not complete. Immediate recovery guidance and free transition
   controls are now implemented, but their live trial also did not complete.
   V9 now implements a simplified lead action interface and free plan-to-candidate
   controls, including automatic checks and repeated-action pause. Its first live
   test failed without invoking the new actions. A three-call GPT-5.4/medium probe
   now used native recovery choice correctly, but hit an unsupported multi-ID
   search before any candidate submission. Exact permission-checked artifact lookup
   and a bounded saved-probe continuation runner are now implemented. A separately
   authorized three-call continuation retrieved evidence, submitted a passing
   repair and closed the follow-up with findings. A bounded November 17 continuation
   now completed independent review and host acceptance of the final artifact,
   retaining both worker reports. Broader free mixed-outcome controls and an all-role
   live trial entry point are now implemented. One fresh all-live trial completed
   with both workers returning checked candidates and the lead reusing their
   evidence through independent acceptance. No peer messages or follow-up occurred.
   Complementary-evidence controls now validate a checked audit exchange and
   distinguish confirmation from revision. The live complementary trial produced
   a partial audit, a checked candidate and a checked lead draft, but verifier
   transport failure and conservative budget accounting prevented final acceptance.
   Safe transport diagnostics and matching saved-run continuation are implemented.
   The saved complementary trial subsequently completed independent review and
   acceptance with the same draft, reviewer and workers; no investigation reran.
   Shared-workspace discovery and report confirmation were observed, but the strict
   delivered-message-to-later-candidate metric remains false. Recovery
   used scripted workers; live swarm recovery is still unproven.
   Restricted programming/research workspace visibility and successful live swarm
   validation remain open.
   Legacy fixed-mode behavior remains unchanged (section 1A).
   The first focused live correction probe did not attempt a repair: its solver
   accounted for the seeded failure and stopped. A competing older baseline in
   the runner's input matched its incorrect timing claims; that fixture ambiguity
   is now fixed with five free runner tests. No automatic paid rerun occurred.
   That run did not establish correction effectiveness; see the
   [correction findings](bounded-corrections.md#first-live-probe-november-16).
   Immediate correction guidance distinguishes plan, publish, check and
   exhausted-allowance stages, with exact source/check references and bounded
   source content. A fresh live probe passed its first correction in three API
   requests; separate local recalculation confirmed the changed schedule. This
   is a focused repair, not full swarm acceptance or causal evidence for one
   particular change. V8 now adds explicit lead choices for unsuccessful or
   stopped investigations: record evidence reuse, do a bounded lead-owned follow-up,
   or pause for the host. Local continuation and independent-final-review controls
   pass; live recovery effectiveness remains open. Honest early accounting remains
   permitted, and stopped workers are not silently completed or restarted.
   The live lead confused evidence reuse with a follow-up and bookkeeping with
   deliverables; its last schedule contradicted its own repair prose. The host
   rejected invalid submissions and paused at the turn limit without invoking a
   verifier. This does not establish a timing failure or successful V8 recovery.
   [Trial findings](lead-recovery.md#first-live-recovery-trial--november-16-2026).
3. **Useful small swarms:** demonstrate a peer exchange incorporated into actual
   work, then run small controlled comparisons; expand from 1 and 2 reasoning
   agents toward 3, 5 and 8 only as evidence and budgets justify (section 2A).
4. **Everyday harness improvements:** programming/research tools, model choices,
   GUI, recovery and targeted modularization continue alongside swarm work when
   they unblock useful workloads (sections 3–6 and staged section 8).
5. **Stable integration:** define the task/result boundary early; implement and
   validate external invocation once that boundary settles (section 6A).
6. **Advanced research:** larger populations, adaptive policies and learned
   scheduling follow trustworthy small-scale measurements (section 7).

Useful peer messaging is a prerequisite for interpreting topology comparisons,
not a requirement that must somehow be proven before implementing the controls.
The initial baseline is a finite milestone, not completion of every reliability
item. Brave, more languages/providers, remote hosting and GUI polish do not block
the first swarm experiments. Existing product commitments remain in the backlog.

## Compatibility and scope commitments

Preserve existing single-agent, fixed-team and adaptive workflows, programming
and research tools, GUI, exports, reports, budgets, verification, permissions,
audit history and clean pause/continue. New swarm choices and presets are additive.
Existing defaults and saved-run semantics remain valid; version new configuration
and explicitly migrate only where necessary. Never reinterpret old experiments,
reviews, budgets or communication policies as if they used new settings.

Internal refactors must test existing workflows and saved-run continuation.
Any unavoidable breaking change or removal needs explicit discussion with the owner.
No feature is removed or declared obsolete by this document. The checkboxes
below track which configuration, integration and swarm milestones have shipped.

MOSAIC, MOSAIC DevSecOps and the Glass Bead Cognitive Laboratory remain separate,
deferred projects. Future use of AAWF is possible through its integration contract;
this roadmap does not authorize merging their cognitive-memory or laboratory designs.

## How progress is tracked

`[x]` means the specific deliverable is complete. `[ ]` means work remains;
an **In progress** label identifies active work. Completed milestones stay visible
with their completion/recording date and an evidence link. Implementation, live
validation and broad reliability are separate items: passing local tests does
not check off reliable behavior across real tasks.

After each work session, update the relevant checkbox, date and evidence here.
If a broad item needs several steps, add concrete milestones below it and keep
the broad item open until its stated outcome is demonstrated. Do not count an
unsuccessful quality trial as a successful capability validation.

Dated milestone text records the state at that time. Later dated entries and the
current status note below supersede its present-tense wording without erasing the
historical account. Later on November 3, the saved repair completed under the
owner-approved [amount omitted] cumulative cap. Final usage was [amount omitted] across 71 live calls;
the last continuation added three calls and [amount omitted]. Independent final review,
host acceptance and separate Docker/mutation checks passed. This is one controlled
repair success across explicit continuations, not completed swarm validation.

## Already working

- [x] Lead/worker/verifier roles, bounded delegation, peer messages and shared artifacts.
- [x] File ownership, worker handoffs, Python Docker execution/tests and repair workflows.
- [x] Selected local project imports, reviewable changes and downloadable programs.
- [x] GUI goal entry, agent activity, readable reports and saved source/evidence views.
- [x] Clean pause/continue, cumulative budgets, usage accounting and audit history.
- [x] Standard-library Python plus a pinned PyYAML dependency profile.
- [x] Controlled public URL research, optional Brave integration, citation/read gates,
  independent review, final research delivery and synthetic review controls.

Baseline recorded October 27, 2026; these were implemented in earlier sessions.
Evidence: [architecture](architecture.md), [project inputs](project-inputs.md),
[continuation](continuation.md), [Python dependencies](python-dependencies.md),
and [research evidence](research-evidence.md). Brave's real-account validation
remains unchecked below.

These capabilities have successful examples. Reliable performance across arbitrary
tasks, sound semantic review and automatic useful delegation remain unfinished.

## 1. Reliable coordination and completion — immediate priority

- [x] **November 3, 2026 — Live team and preserved-suite baseline passed:** one
  fresh fixed-team run completed with both workers' source/tests retained exactly.
  Both preserved suites passed independently for lead and verifier on final source;
  11 generated tests, host behavior checks and README commands passed separately.
  Cost [amount omitted] / 46 calls, no uncertain charges or overrun, no host source edits.
  This completes the finite team baseline, not broad reliability or swarm validation.
  [Evidence and untested paths](worker-regressions-live-2026-11-03.md).
- [x] **November 3, 2026 — Worker regression preservation implemented:** eligible
  tested handoffs retain immutable original suites; producer and verifier rerun
  them against integrated source in Docker. Failing suites require repair or an
  explicit independent test-expectation decision, followed by ordinary review.
  Offline suite: 382 tests, 16 opt-in skips; the separate real Docker regression
  catches a defect missed by rewritten tests and accepts the repaired program.
  No API calls. Historical results remain unchanged; live effectiveness and
  broader reliability remain open. [Behavior and limits](worker-regressions.md).
- [x] **December 2, 2026** — Repeat varied realistic tasks that need useful worker contributions, integration,
  synthesis and independent verification. Measure actual completion and saved output,
  not just agent counts. Include direct-work, parallel-work and failed-review repair cases.
  - [x] December 2, 2026: A fresh two-worker customer CSV trial repeated the prior accepted delivery. Both worker files survived integration byte-for-byte, both peer messages arrived, independent review passed, and Docker accepted the final program. The saved counter-debugging team and import-repair team also passed independent verification and final host checks. The saved direct CSV delivery completed with separate benchmark checks. Repeated the scripted failed-review repair cycle in Docker. These cases establish repeatability on these fixtures only.
- [x] **October 28, 2026 — Two-worker coding trial assessed:** both workers supplied
  source/tests, passed focused suites and handed off files retained in the integrated
  CLI. Framework completion/model approval occurred, but independent acceptance
  caught an invalid-UTF-8 error-path defect. Broad success above stays open.
  [Task, evidence and limits](log-report-team.md#validation-outcome--october-28-2026).
- [x] **November 3, 2026 — Reproducible two-worker control prepared:** added a
  one-run CLI with free Docker preflight, immutable environment/check binding,
  independent post-run grading and factual worker contribution reporting. The
  correct fixture passes; three defective fixtures with passing weak suites are
  rejected by host checks. This completes preparation, not a successful live team
  result. [Usage and measurement limits](log-report-team.md#reproducible-command-line-trial--november-3-2026).
- [x] **November 3, 2026 — Fresh two-worker trial assessed:** both workers delivered
  tested modules; the four-agent run completed independent review and host acceptance.
  All 15 generated tests, separate behavior checks and README commands passed.
  Both implementation modules survived unchanged, but the lead rewrote one worker
  test file. The original tests caught a deliberate service-type mutation that the
  final suite missed. Strict all-file retention failed and stays failed; this is
  functional success with a demonstrated test-preservation gap, not a full team
  acceptance pass. Cost [amount omitted] / 48 calls, no uncertain usage or overrun.
  [Outcome and evidence](log-report-team.md#fresh-trial-outcome--november-3-2026).
- [x] **December 2, 2026** — Improve targeted repair after failed reviews: fix every substantive requirement,
  preserve working parts, and avoid needless rewrites, rejected actions and completion loops.
  - [x] December 2, 2026: The typed repair action and template now list only requirements still missing notes for the current manifest. Batch recording commits atomically and identical submissions reuse the original notes. A forced mid-batch failure rolled back, partial and duplicate submissions converged, and the normal Docker reject/repair/review cycle passed. Passing old criteria stays visible in the original report; fresh independent review still decides the revision.
- [x] **November 3, 2026 — Local repair submission and admission diagnostics:**
  Improve repair-note submission using actual changed-file choices and evidence
  references; make reservation headroom visible before another paid continuation.
  The November 3 control spent four calls on rejected review/repair actions and
  paused before final verdict despite passing executable checks.
  Typed repair functions now offer eligible choices, and admission failures expose
  requested/available tokens and cost, shortfalls and limiting accounts. Host checks
  remain authoritative. [Implementation and tests](repair-admission-2026-11-03.md).
  Live reduction in rejected repair actions/cost remains unproven. The later
  successful continuation in section 2 reused accepted notes and did not invoke
  the new typed repair function.
- [x] Improve worker budget estimates and explain undersized child allocations.
  The dashboard previews a selectable completion reserve before launch. The lead
  receives per-worker estimates, and the ledger enforces a shared worker ceiling
  across nested work and concurrent reservations. Child admission errors identify
  the shortfall. Set the reserve in the GUI or with `--completion-reserve-percent`.
  Zero preserves the original shared budget. A reserve protects capacity for
  integration, tests, review and revisions; actual costs depend on the task.
- [x] Improve planning for lifetime agent slots across workers and repeated reviews.
  Before launch the dashboard estimates first-review and recheck capacity. During
  execution the lead sees remaining fresh attempts after role limits, unstarted
  fixed workers and previously used slots. Failed reviews still count. Actual
  review admission also checks evidence, protected final slots and budgets.
- [x] **December 2, 2026** — Strengthen worker completion evidence: actual deliverables and meaningful tests,
  rather than plausible handoff claims or file existence alone.
  **Completed targeted step, November 3:** preserve and rerun eligible original
  worker suites against integrated source, with explicit independent decisions for
  invalid test expectations. Local failure/repair controls and one clean live team
  trial pass. Semantic test quality and broader coverage remain open; the earlier
  coverage-loss mutation remains recorded.
  - [x] December 2, 2026: A sandbox unittest suite must execute at least one successful case. The customer CSV score now credits a worker regression only on an intact trace with one exactly retained handoff, a passing reference, and interpretable differential replay. The fresh worker suite passed the correct layout and failed on each of three planted defects. These probes establish behavior on the exercised inputs, without claiming general test quality.
- [x] Measure context reduction and reasoning settings across varied tasks, including
  the cost of additional reads. Demonstrate useful progress per dollar.
  - 2026-12-01: A matched GPT-5.4 decision study crossed full/focused history with low/medium reasoning on inventory and shift calculations. All eight delivered the correct number. Each focused condition used one additional retrieval; full history required none. The four focused deliveries together cost 1.86 times the four full-history deliveries. One observation per cell; evaluates short retrieval-dependent decisions only. Run examples.research_decisions context-cost.
- [x] Retest the corrected single-agent programming path with a real model.
  On December 1 one GPT-5.4/medium agent completed the CSV totals CLI. Its
  unittest suite and the separate host behavior checks passed in Docker on
  the same source snapshot. Broader matched comparisons remain in Section 7.

## 1A. Configurable teams and swarm foundations — next core milestone

**Added/elevated November 3, 2026.** A collaborative swarm uses direct messages
between solving agents, shared findings and agent-selected collaboration. A
coordinator can help, but is not the mandatory interpreter or relay for every
exchange. The host controller still routes and audits messages, enforces policy
and budgets, and bounds execution. Independent final verifiers remain isolated
from persuasive solver messages; solver-to-solver critique is a different role.

- [x] **C1 — Independent configuration dimensions (November 3, 2026):** define versioned work-strategy,
  population, concurrency, communication-topology and verification settings.
  Represent decomposition, independent same-problem attempts and collaborative
  same-problem exploration explicitly. Keep model/tool/resource settings separate.
  Implemented immutable host configuration, strict JSON parsing, task admission,
  dashboard request support, free CLI inspection, report display and continuation
  binding. Only legacy-equivalent combinations execute today; planned strategy,
  concurrency and topology choices are rejected rather than silently ignored.
  Paired scripted runs preserve existing modes and peer restrictions; full suite
  393 tests (377 passed, 16 opt-in skips), with no API calls.
  [Contract, compatibility and validation](organization.md).
- [x] **C2 — Fixed-size communicating populations (November 3, 2026):** allow host-selected reasoning
  populations with direct peer messaging, separately counted coordinator and
  verifier capacity, a concurrent reasoning-agent limit and a lifetime limit.
  The adaptive benefit heuristic must not silently shrink a fixed experiment.
  Hard budgets, permissions and capacity limits still apply; reject infeasible
  settings or report an incomplete experiment rather than mislabel its population.
  V3 completes direct-peer fixed-team routing over V2 capacity/concurrency controls.
  A scripted end-to-end control incorporates a peer finding into an independently
  verified final artifact with one solver slot. This checks implementation, not
  live-model collaboration quality. [Policies and evidence](communication-policies.md).
- [x] **November 3, 2026 — C2 role admission and solver scheduling:** version 2
  adds separate lifetime lead/worker/verifier pools and a solver-turn semaphore.
  Waits release permits; cancellation, retries and clean continuation preserve
  accounting without replay. Fixed workers bypass adaptive benefit scoring, and
  incomplete fixed populations cannot claim completed acceptance. Reports show
  actual participation and concurrency. Fourteen focused local controls pass;
  full suite 407 tests (391 passed, 16 opt-in skips), no API calls.
  V1 and historical runs retain their meaning. C2 stays open for
  peer-policy integration. [Behavior and limits](execution-admission.md).
- [x] **C3 — Intentional exploration (November 3, 2026):** permit authorized agents to investigate
  the same problem, with declared approaches/diversity settings, without treating
  that overlap as accidental duplicate work. Retain duplicate-work safeguards for
  ordinary delegation; independent validation is not a substitute for this mode.
  V4 implements fixed full-objective populations with distinct declared approaches,
  isolated independent attempts or collaborative peer/coordinator exploration.
  Every worker submits its own result; final provenance includes all attempts,
  including rejected alternatives. Typed delivery, reporting and clean continuation
  preserve these records. Thirteen local controls pass; full suite 436 tests
  (420 passed, 16 opt-in skips), no API spending. Declared
  diversity is not measured reasoning diversity, and live effectiveness remains
  unproven. Adaptive exploration/automatic approach selection remain future work.
  [Implementation, controls and limits](intentional-exploration.md).
- [x] **December 2, 2026** — **C4 — Communication policies across channels:** implement isolated,
  coordinator-mediated and direct-peer conditions with consistent message,
  broadcast, artifact and inherited-context visibility. Preserve shared public
  inputs while preventing solver-result leakage in isolated conditions.
  Bound communication volume and work lifetime; message arrival alone must not
  keep a swarm alive indefinitely. Preserve stopping, cancellation and resume.
  - [x] **December 2, 2026** — Verified private per-agent source and document workspaces across all three message policies, including exact snapshot handoffs, independent verifier reads, private Docker unittest and checkpoint restore. An edit made one worker’s test pass while the other worker’s test on the original code still failed. Restricted research uses supplied documents. Live web tools continue to use their existing profile. [CLI and limits](communication-policies.md#private-source-workspaces).
- [x] **November 3, 2026 — C4 bounded channels and artifact-only isolation:** V3
  enforces message/broadcast routes, artifact/claim/evidence visibility, summaries,
  waits and context recall. Cumulative delivery/byte limits survive continuation;
  notification exhaustion does not discard a program handoff. Direct peers may use
  shared tools; restricted policies reject tools/custom context until per-agent
  workspace visibility exists. Explicit claim-review scopes allow independent
  conflict resolution. Full suite 423 tests (407 passed, 16 opt-in skips),
  no API calls. C4 remains open for restricted programming/research profiles.
  [Scope, controls and remaining work](communication-policies.md).
- [x] **C5 — Usable presets and compatibility (November 4, 2026):** add clear CLI/GUI presets for Solo,
  Coordinated Team, Collaborative Swarm and Controlled Experiment over the same
  underlying configuration. Preserve legacy single/fixed/adaptive behavior and
  defaults, including historical fixed-mode peer restrictions on saved runs.
  Keep strict verification as an identifiable existing profile; any more flexible
  review policy is explicit, host-authorized and versioned under section 8.
  Shared preset resolution, free CLI previews, GUI approaches/assignments and
  capacity summaries are implemented. Controlled experiments support an explicit
  artifacts-only capability boundary; incompatible tool settings fail before work.
  Clean continuation retains saved policies and completed worker results. Fourteen
  new local tests and a browser form/report control pass without API spending.
  Full suite: 450 tests (434 passed, 16 opt-in skips).
  Coordinated Team retains legacy lead-relay semantics with shared files; strict
  experimental lead-only/isolation conditions require artifacts-only execution.
  [Usage, controls and limits](team-presets.md).

Current implementation allows explicit V3 fixed-team peer messaging and V4 fixed
same-problem exploration; legacy fixed mode still disallows peer messaging.
V2/V3/V4 role pools sit within the global lifetime cap.
These milestones change
available choices without pretending older runs exercised the new configuration.
Only the interfaces needed for these capabilities should be extracted initially;
the broader modularization commitment remains in section 6.

## 2. Better verification and acceptance

### Future enhancements

- [ ] **Optional mutation testing** (added 2026-12-29, deferred). In disposable sandbox copies,
  introduce small changes to reviewed code and check whether the submitted tests catch them.
  Report surviving changes for investigation and distinguish equivalent behavior from missing
  coverage. Keep this opt-in, with bounded execution costs and no edits to the submitted project.

- [x] Expand independent acceptance cases for code, documentation, research and
  writing. Keep model approval distinct from host/human acceptance. The eight controls in `python -m examples.acceptance_matrix` accepted the four references and rejected their planted defects. The research control distinguishes valid source IDs from a citation that supports the specific claim; the writing control covers the factual decision, not general prose quality.
- [x] **October 28, 2026 — CLI error-path acceptance exercised:** independent Docker
  checks caught a missed decoding error despite 13 passing generated tests. A separate
  host-assisted repair passes 17 tests and the held-out checks; original results remain
  unchanged. [Validation](log-report-team.md#validation-outcome--october-28-2026).
- [x] **October 28, 2026 — Host executable completion gate implemented:** optional
  GUI/CLI profile, source/check/environment-bound results, budgeted offline Docker
  execution, resume-safe caching and separate audit/report evidence. Both completion
  routes enforce it even after model approval. First profile: Log report CLI.
  Offline suite: 353 tests (15 opt-in skips); the new real Docker regression passed
  separately. [Usage and limits](host-acceptance.md).
- [x] **November 3, 2026 — One controlled live repair completed:** validate one
  live model-driven repair following a host acceptance failure. The model repaired
  source, tests and README across explicit continuations; final independent review
  and host acceptance passed, as did separate Docker tests and a mutation check.
  No host edits to the submitted program. This establishes one bounded recovery
  example, not unattended recovery or broad reliability.
  [Final outcome and limits](host-acceptance.md#completed-repair--november-3-2026).
- [x] **October 30, 2026 — Controlled live repair assessed:** scripted false approval
  was blocked; the live lead repaired the CLI after one explicit continuation, but
  repeated reads stopped it before new tests, README changes and fresh verification.
  Independent Docker checks pass on the saved repair; the run remains paused.
  Two live segments cost [amount omitted] total under a [amount omitted] cap. The success item above
  stays open. [Evidence and reproduction](host-acceptance.md#controlled-live-repair--october-30-2026).
- [x] **October 30, 2026 — Lead read memory implemented:** retain bounded exact
  already-read current source across the short history window and throughout edits,
  with per-agent provenance, stale-byte invalidation and verifier isolation.
  The final lifecycle-wide change is locally tested; its live effectiveness remains open.
- [x] **November 2, 2026 — Saved repair progressed with retained reads:** the lead
  added regression tests; a fresh verifier caught the stale README; the lead fixed
  it and published a changed manifest. Docker behavior and mutation checks pass.
  The next request exceeded remaining token/cost headroom, so the run paused at
  [amount omitted] cumulatively. Fresh final review/completion remain open; a [amount omitted] total
  cap was proposed for owner approval. [Evidence](host-acceptance.md#saved-repair-continuation--november-2-2026).
- [x] **November 3, 2026 — Approved continuation assessed:** repair notes accepted;
  a fresh verifier ran tests and published favorable evidence, but reservation
  headroom ran out before its formal verdict and final completion. Cumulative
  [amount omitted] under the approved [amount omitted] cap; no uncertain usage or overrun.
  All five saved tests, external behavior checks and regression mutation checks
  pass. End-to-end completion remains unchecked above.
  [Evidence](host-acceptance.md#approved-continuation--november-3-2026).
- [x] Add host-owned acceptance profiles for other concrete programming contracts.
  The dashboard and CLI offer the registered checks, including CSV totals and
  the text-analysis toolkit. Both use the evaluator's Docker-tested contracts.
  The dashboard sends only the selected profile ID, and the host binds its hash.
- [x] **December 2, 2026** — Catch stale README text, missing/weak regression tests, vacuous behavioral
  checks and invented secondary defects more reliably.
  - [x] Add independent Docker controls for a vacuous zero-input regression,
    a stale README worked example and a valid renamed test. See
    [review evaluation](review-evaluation.md#magnitude-edge-cases).
  - [x] Obtain independent live verdicts on all three edge cases. The reviewer
    approved the renamed test and rejected each defective delivery on the
    planted criterion alone, across the initial trial and a targeted retry.
  - [x] Add a release-ordering programming acceptance case. Independent Docker checks exercise release semantics, stable ties, input preservation and a worked README example. A reference passed; lexical sorting, in-place mutation and a stale example were rejected.
  - [x] December 2, 2026: A combined fixture contains working code, missing regression coverage and contradictory README outputs for one example. The separate Docker oracle identified both defects. GPT-5.4/medium rejected both and correctly passed the objective. Exact scoring also flags invented, contradictory and unknown criterion findings. This completes the named fixture controls; general reviewer reliability remains an empirical question.
- [x] Add adversarial persistence/error-path checks. The storage repair benchmark
  v3 checks the original bytes after an invalid UTF-8 load and two refused
  saves, including an empty-list save. Docker rejected a defective implementation
  that raised the expected exception after erasing the file. The reference passed.
  Separate to-do controls also caught a damaged-session save that overwrote
  another session's repair.
- [x] Improve research citation precision and complete-question coverage on varied
  real tasks. Extend partial-support controls and measure both false approvals
  and false rejections; do not claim that read coverage proves truth.
  - 2026-12-01: The reviewer now sees literal quotation mismatches against its own fully inspected cited passages. Separate sources cannot be spliced to manufacture a quotation. Producers see the exact unmet requirement text on rejected reviews. Two frozen-source controls grade wrong citations and omitted qualifications separately. Semantic coverage on varied unrestricted prose remains open.
  - 2026-12-01: Six local Qwen2.5 7B blind judgments covered actual retry-budget and source-read implementation questions. Both accurate answers passed; both wrong qualifications were rejected; both answers omitting a requested qualification were falsely approved. That is 2/4 false approvals on defective answers and 0/2 false rejections on accurate answers. The located failure is completeness, distinct from citation truth. These decision-level probes use real numbered source, not a full AAWF reviewer run. Run examples.research_decisions repository-review locally.
  - [x] Bind each required research detail to a specific candidate claim. On the same six repository-review controls, local Qwen2.5 7B identified both missing qualifications, credited each supplied default, approved both complete answers with the correct mappings and rejected both wrong alternatives. The host records the selected claim text and checks candidate identity, same-question membership and review coverage. Saved v2 reviews retain their existing contract.
  - [x] December 2, 2026: The live outage-summary control completed under independent review. The reviewer linked service resumption and the remaining entrance restriction to two different exact candidate claims. Host grading found both required details covered.
- [x] **October 27, 2026 — Claim inspection:** show each claim with only its own
  citations and the assigned reviewer's actual reads; bound previews and retain
  snapshot/read provenance. [Implementation and limits](research-evidence.md#claim-local-reviewer-inspection).
- [x] **October 27, 2026 — Reusable citation controls:** four fixed cases implemented;
  two live controls reached correct approval/rejection, including host correction
  of an inconsistent pass. [Runner and scoring](research-review-evaluation.md).
- [x] **October 27, 2026 — Real-source trial assessed:** a fresh two-source SQLite
  task completed its workflow, but independent acceptance failed for missing
  question details. This checks off running/assessing the trial, not research
  reliability. [Validation status](research-evidence.md#validation-status).
  The outstanding fixes are tracked below.
- [x] **October 27, 2026 — Review-evidence selection implemented:** advertise only
  owned structured reviews matching the assigned candidate/hash; scope typed
  report references and provide exact corrective IDs. Local regression coverage
  checks identity, independence, early rejection and unchanged read gates.
  [Behavior and validation](research-evidence.md#review-submission-evidence).
- [x] **October 28, 2026 — Review-evidence selection exercised live:** two accepted
  failed-review reports used valid evidence IDs with zero evidence-selection
  rejections in one trial. Other action errors and incomplete research remain;
  this does not demonstrate general reliability or cost improvement.
  [Trial outcome](research-evidence.md#validation-status).
- [x] **October 27, 2026 — Required question details implemented:** optional numbered
  checklists in GUI/CLI, immutable saved contracts, and a mandatory independent
  assessment for each part. Offline regressions reject missing/failed/unverified
  parts despite overall question approval, and preserve legacy runs and continuation.
  [Usage and limits](research-evidence.md#required-question-details).
- [x] Validate explicit question details with a live model and independent acceptance;
  measure missed qualifications separately from citation support and report validity.
  - 2026-12-01: Two focused GPT-5.4/medium publications passed independent host checks for report shape, the observed outcome, the exception and exact source lines. A corrected shipment run with task-specific instructions also completed live independent review and passed independent acceptance. The initial two full trials paused: a fixture newline error made their line keys invalid. The runner now checks extracted line numbering before calls. These are frozen passage tasks; the SQLite result is unchanged.
- [x] **October 28, 2026 — Required-details trial assessed:** both reviewers assessed
  all six parts and rejected WAL omissions, but incorrectly passed the frequent-write
  limitation. The run paused incomplete; successful end-to-end acceptance above
  remains open. [Observed limits](research-evidence.md#validation-status).
- [x] **October 28, 2026 — Avoidable invocation errors addressed offline:** source
  reads/finds advertise saved-ID syntax and explain fetch-before-read; nonreviewers
  are no longer offered generic verification submission. Host authority remains
  unchanged. Full offline suite: 344 tests, 14 opt-in skips.
  [Behavior and limits](research-evidence.md#avoiding-invalid-tool-calls).
- [x] Measure whether the saved-ID and role-advertisement changes reduce live
  invocation errors; offline checks do not establish a live reliability improvement.
  - 2026-12-01: One live matched probe per condition tested reading an existing source and routing a lead draft for review. Both the current advertisement and an isolated ablation chose both correct next actions. This sample detected no reduction in errors. An initial ablation shared a schema object with the parser and failed; its result is excluded and its reservation retained. Run examples.research_decisions tool-selection.
**Optional research (deferred December 2, 2026).** Compare verifier confidence with independent human judgments on fresh blinded examples. Automated comparisons against known outcomes are recorded below.
  - [x] December 2, 2026 - Provide an offline browser ballot. `python -m examples.blind_review REVIEW_DIRECTORY --prepare-html ballot.html` creates a self-contained form showing the candidate and its sources. The assessor chooses Pass, Fail or Uncertain and saves the JSON used by `--score`. The form contains no reviewer confidence, model verdict or answer key. A local two-candidate ballot is ready; actual human judgments are pending.
  - [x] December 2, 2026 - Research reviewer controls now compare confidence against known citation defects using the same Brier score and reliability bins as programming reviews. Two audited saved verdicts correctly approved a supported answer (0.98) and rejected an unsupported clause (0.99), yielding Brier 0.00025. High-confidence false approvals are penalized and abstentions excluded. Human calibration remains open.
  - [x] December 2, 2026 - Prepare blinded ballots from frozen programming review controls with `python -m examples.blind_review REVIEW_DIRECTORY --prepare BALLOT.json`. The assessor sees the exact source, goal and handoff. Enter passed, failed or uncertain in human_verdict and use `--score BALLOT.json` to compare human decisions with the oracle and reviewer confidence. Two saved CSV candidates were exported locally. Empirical human agreement is pending.
  - [x] December 2, 2026 - Review-control reports now score stated confidence against independently known fixture outcomes, with Brier score, reliability bins and exclusions. Across three saved programming cohorts, four scored verdicts averaged 95% confidence and all four were correct (Brier 0.00265). One inconclusive review was excluded. This small selected sample cannot establish general calibration.

## 2A. Useful small swarms and controlled experiments — early parallel track

- [x] **December 30, 2026 — [Warehouse reconciliation milestone](delegation-evidence.md#warehouse-reconciliation-milestone-december-30-2026).**
  Worker 1 combined two peer artifacts, corrected a 175-unit estimate to
  65 units and retained the valid IT diagnosis. The same run continued
  without new guidance or repeating completed workers. Independent review
  passed all nine checks. The contribution was observed through artifacts.
- [x] **November 16, 2026 — Investigation-outcome contract and completion diagnostics:**
  opt-in V6 distinguishes accounted investigations from accepted solutions.
  Versioned reports preserve partial, negative, inconclusive and blocked work;
  candidate checks, final verification, topology, budgets and saved-run rules
  remain enforced. CLI/GUI selection and readable outcome reports are included.
  Existing preset defaults and V1–V5 submission decisions are preserved.
  Local scripted coverage includes an unsuccessful contribution in an accepted,
  independently reviewed final answer. No live API calls; model reasoning and
  live S1 effectiveness remain open. Full suite: 535 tests, 519 passed and 16
  optional skips. [Behavior and limits](investigation-outcomes.md).
- [x] **November 16, 2026 — Minimal host work ledger and progress cards:**
  opt-in V7 artifacts-only exploration tracks obligations, artifact hashes,
  dependencies, checks and next-step guidance while retaining peer messaging.
  Versioned records, isolated-team/verifier privacy, read-only restore checks,
  GUI Progress tab and report export are implemented and tested locally.
  Activity is not a quality verdict; no automatic restart or extra model polling.
  Full suite: 544 tests, 528 passed and 16 optional skips; CLI preview and local
  JavaScript controls passed. No API credit used; live effectiveness remains open.
  [Behavior and limitations](work-ledger.md).
- [x] **December 2, 2026** — **Follow-up — Broader coordination and recovery:** extend work-item
  contracts to tool-based programming/research, evaluate correction strategies,
  implement bounded recovery/reassignment policy and the incident/discovery library.
  - [x] **December 2, 2026** — Initial tool-based recovery is demonstrated for adaptive programming and research. The live trial exposed an avoidable denied spawn with an empty file list. A regression now accepts that read-only form and rejects writes or nonempty file assignments. With scripted investigators and integration, a live GPT-5.4/medium lead inspected the first finding and replaced the blocked second investigator. A separate live verifier independently read the frozen reference and approved both questions. A second trial gave both reassignment and synthesis to the live lead. It spawned a replacement on the first call, inspected the findings and source, then chose exact assembly. Both answers passed separate live review with all final citation hashes preserved. Reproduce with `--live --live-synthesis --max-cost 1`. The host also reserves the final lifetime slot for required review. The earlier correction trials and incident library remain recorded below. Open-web effectiveness and all-live investigator behavior were outside this control.
  - [x] December 2, 2026 - Downloadable reports name the reassigned research question and both workers. A finding is reported as retained only if the final artifact explicitly cites the worker artifact and its entire normalized answer, including source ranges and hashes, matches. A changed-citation control suppresses the retention claim.
  - [x] December 2, 2026 - The lead can assemble one selected finding per question into a fresh review target using `assemble_research_answer`. The host preserves the exact source hashes, ranges and claim text. Tests cover missing or duplicate findings, changed snapshots, authorization and independent review of the new draft.
  - [x] December 2, 2026 - Restart before or after research reassignment. The lead can recover the unanswered question from a settled checkpoint; the completed and blocked workers keep their original accounts, and the cited finding remains available on the same run. A second restart schedules only the lead and replacement.
  - [x] December 2, 2026 - Adaptive research workers can own one configured question. If the worker blocks before producing an answer, the lead may transfer only that question with the remaining tool and budget grant. The frozen API reference trial retained both worker findings and their citations and required independent checks of both answers. Reproduce with `python -m examples.research_reassignment --output NEW_DIRECTORY`.
  - [x] December 2, 2026 - Include host-recorded reassignments in downloadable Markdown and HTML reports, naming both workers and the exact transferred files.
  - [x] December 2, 2026 - On restart the original blocked worker stays retired. Checkpoint restoration schedules the replacement with its saved file ownership and preserves the original worker's account.
  - [x] December 2, 2026 - Recover a blocked adaptive programming assignment. A scripted lead retained the first worker's exact tested edit and transferred only display.py. A separate live GPT-5.4 reviewer approved the integrated program after Docker checks. Reproduce with `python -m examples.program_reassignment --output NEW_DIRECTORY`. A second trial with `--live --live-recovery --max-cost 1.25` gave the recovery choice to GPT-5.4/medium. Its first action spawned a replacement for the blocked worker. The original tested bytes survived and a separate live verifier approved the final program. The workers and routine orchestration were scripted in both trials.
  - [x] Add a local incident/discovery library. Operators can search a private scope, inspect evidence, record a review and export one selected note as a reference document. Agents never receive the library automatically.
- [x] **November 16, 2026 — Bounded lead recovery decisions (V8):**
  explicit opt-in records use of accounted evidence, a bounded lead-owned
  follow-up, or a host-continuation pause. State tokens, duplicate-safe control
  records, cumulative decision/action limits and separate follow-up accounting
  preserve worker identities, strict final checks and communication permissions.
  CLI/GUI selection and readable reports are included. Local scripted follow-up,
  pause/resume and independent final-review controls pass; no live API calls.
  Full suite: 574 tests, 558 passed and 16 optional skips; an additional exhausted
  open-follow-up continuation control and CLI/JavaScript form checks passed.
  Worker restarts, adaptive reassignment and tool-based recovery remain open.
  [Scope and limitations](lead-recovery.md).
- [x] **November 16, 2026 — First bounded live recovery trial assessed:**
  four free runner controls passed, followed by one authorized live lead trial
  with scripted negative/partial worker fixtures. It paused at the turn limit:
  two evidence-reuse decisions, no bounded follow-up actions and no independent
  review. Wrong-type submissions and a failed schedule were rejected. Work and
  accounting were preserved. This checks off assessment, not recovery success.
  [Observed failure sequence](lead-recovery.md#first-live-recovery-trial--november-16-2026).
- [x] **November 16, 2026 — Recovery transition guidance:** lead-only, read-only
  context distinguishes evidence reuse, open work, closure and final submission;
  names remaining actions and exact-candidate check status. Free controls cover
  the observed bad transitions, including correct repair prose with invalid data
  and a cached recheck of the unchanged draft. Continuation, agent choice and
  existing acceptance gates remain intact. No API credit used.
  Validation: 20 focused tests passed; full suite 584 tests, 568 passed and 16
  optional skips. Live effectiveness remains unproven.
  [Behavior and limits](lead-recovery.md#immediate-recovery-guidance).
- [x] **Live recovery completion with scripted workers:** the November 17 saved
  recovery finalization below subsequently demonstrated retained worker evidence,
  useful bounded follow-up and strict independent final acceptance. This resolves
  the earlier live-lead milestone; actual live-worker recovery remains open below.
  Earlier failed trials and their limits remain part of the record.
- [x] **November 16, 2026 — Recovery guidance live trial assessed:** one follow-up
  opened and closed inconclusively after two context reads, but no useful new
  evidence or revised candidate resulted. The lead checked repair plans as though
  they were candidate schedules and confused workflow states despite available
  guidance. It paused at the turn limit without a verifier. Accounting and audit
  passed. This is a second unsuccessful quality trial, not live recovery success.
  [Findings](lead-recovery.md#guidance-live-trial--november-16-2026).
- [x] **November 16, 2026 — Simplify recovery action selection (V9):** opt-in
  recovery choice, candidate submission with automatic checks, and follow-up
  closure replace manual lead bookkeeping. State-aware availability and host
  validation prevent bypass. A persisted guard pauses repeated unchanged actions;
  new peer evidence is distinguished. CLI/GUI opt-in and reports preserve team
  data. Free controls include repairs, replay, privacy, continuation and independently
  accepted schedule synthesis. Older versions and acceptance gates remain intact.
  Validation: 595 tests, 579 passed and 16 optional skips; six final runner controls,
  CLI preview and JavaScript/form checks passed. No paid run or visual browser QA.
  [Implementation and limitations](simple-recovery.md).
- [x] **November 16, 2026 — First V9 live trial assessed:** both worker fixtures
  completed, but the lead never used the dedicated recovery actions. Invalid
  publications/review were rejected; malformed nested artifact JSON ended the
  sixteenth live request. Known usage and audit reconciled. Offline reconstruction
  confirms action advertisement; varied bad calls did not trip the exact-repeat
  guard. No recovery or verifier ran and no rerun occurred. This records a failed
  experiment, not live capability success.
  [Assessment](simple-recovery.md#first-live-v9-trial--november-16-2026).
- [x] **November 16, 2026 — Bounded action-selection probe:** eight free runner
  controls passed, then one three-call GPT-5.4/medium test read both reports and
  used native recovery choice correctly. A combined ID query returned no matches;
  the host paused at the intentional limit. No policy/protocol failure, candidate
  submission or independent review. This records partial action-selection evidence,
  not recovery completion. Both model and effort changed; causality remains open.
  [Findings](simple-recovery.md#three-call-gpt-54-probe--november-16-2026).
- [x] **November 16, 2026 — Exact artifact retrieval and continuation preparation:**
  `read_artifacts` retrieves explicit IDs under existing visibility permissions.
  The focused continuation runner preserves agents, evidence, audit history,
  cumulative spending and remaining follow-up actions, and archives earlier reports.
  Free controls exercise retrieval, checked submission and follow-up closure;
  they also reject unclean traces, competing continuations and unaffordable calls.
  The real saved probe passed read-only preflight without additional API calls;
  subsequent approved live validation is recorded below.
  [Usage and limits](simple-recovery.md#exact-artifact-lookup-and-continuation--november-16-2026).
- [x] **November 16, 2026 — Live checked recovery across explicit continuations:**
  three authorized additional GPT-5.4/medium calls used exact lookup, submitted a
  passing repaired schedule and closed the existing follow-up with findings.
  Separate local arithmetic confirms the correction, and both worker reports
  remain in the closure evidence graph. Workers did not rerun; audit/accounting
  passed. This is a successful focused repair, not final acceptance or a full swarm.
  [Assessment](simple-recovery.md#live-continuation--november-16-2026).
- [x] **November 17, 2026 — Bounded finalization runner:** explicit finalization
  enables independent review while sharing one additional-call limit across lead
  and reviewers. Read-only preflight requires a closed follow-up and checked
  candidate; archives, cumulative usage and saved worker identities survive.
  Twelve focused controls pass, including rejected review, missing final evidence,
  concurrent call cutoff, known-cost failure and continuation of the same reviewer.
  Full suite: 613 tests, 597 passed and 16 optional skips. Subsequent live
  finalization is recorded below.
  [Usage](simple-recovery.md#bounded-finalization--november-17-2026).
- [x] **November 17, 2026 — Independent final acceptance of saved recovery:**
  the approved continuation used seven calls across live lead and verifier,
  submitted a final artifact retaining both worker reports and the closed
  follow-up, and completed independent review plus unchanged host acceptance.
  Separate local arithmetic and evidence traversal agree; no worker restart,
  policy/protocol errors, uncertain costs or overrun. Reviewer calculations cover
  the schedule; it disclosed not traversing nested closure evidence, whose
  retention the host checks. This completes the controlled scripted-worker
  recovery across explicit sessions, not broad live swarm validation.
  [Assessment](simple-recovery.md#live-finalization--november-17-2026).
- [x] **November 17, 2026 — Mixed outcomes and live-worker trial preparation:**
  free controls now accept negative/partial, inconclusive/blocked and partial/partial
  investigations through bounded checked synthesis, plus candidate/negative reuse
  without a forced follow-up. Missing reports and invalid finals still fail.
  A fresh-trial entry point routes all roles to the model with one shared call cap,
  dollar reservations, independent review and separate outcome/message/recovery
  metrics. Six focused tests pass. Live effectiveness remains untested.
  [Scope, commands and continuation limitation](live-worker-recovery.md).
- [x] **November 17, 2026 — First all-live worker trial assessed:** two workers
  returned checked candidates; the lead reused their evidence, retained both
  reports/plans and completed independent final acceptance. Separate arithmetic
  agrees; accounting/audit passed. No peer messages or recovery follow-up occurred,
  so these capabilities remain unproven live. A stopped-recipient message was
  denied correctly; minor supporting-prose inaccuracies remain documented.
  [Findings](live-worker-recovery.md#first-live-trial--november-17-2026).
- [x] **November 17, 2026 — Complementary audit exchange and conservative metrics:**
  a maintenance-window profile pairs a proposer with a constraint auditor; partial
  audit work is sufficient. Eleven targeted controls pass, including independent
  acceptance with checked, sent, delivered, read and retained peer evidence.
  Metrics distinguish a revision addressing the finding from confirmation and
  reject missing stages or unsupported evidence; neither establishes causality.
  Public inputs and default behavior remain explicit. No live profile trial yet.
  [Task, controls and limits](complementary-evidence.md).
- [x] **November 17, 2026 — Live complementary trial assessed, incomplete:**
  workers accounted candidate/partial outcomes and the lead retained their evidence
  in a checked draft. The proposer read the audit via shared workspace before
  message delivery, then confirmed its already-correct plan in its report. The
  strict message-to-later-candidate metric remains false. Verifier transport
  failure incurred conservative uncertain accounting; the next reservation could
  not fit and the task paused. Audit and checkpoint are intact; final review is open.
  [Assessment](complementary-evidence.md#first-live-trial--november-17-2026).
- [x] **November 17, 2026 — Transport visibility and saved continuation tooling:**
  safe fixed transport categories, request phase, elapsed time and explicit socket
  timeout are implemented. A read-only preflight and bounded continuation retain
  the same reviewer, draft, contract, workers and all uncertain charges. Free
  tests cover acceptance, renewed transport failure, shared call limits, unchanged
  history, contract mismatch and lock ownership. Full suite: 632 run, 616 passed,
  16 optional skips. No new paid calls.
  [Operation and limitations](transport-and-worker-continuation.md).
- [x] **November 17, 2026 — Saved complementary review completed:** under the
  separately approved cumulative allowance, four additional calls resumed the
  same verifier and lead. Independent review and final acceptance passed, retaining
  both candidate/partial worker reports and all contributions. Workers and draft
  were unchanged; no new uncertain calls, replacement agents or automatic retry.
  Audit and accounting reconcile, including the original uncertain charge.
  The first resumed review request took about 36 seconds with a 90-second socket
  timeout. This supports longer-timeout usefulness, not a proven retrospective
  diagnosis or general reliability claim. The historical incomplete result is
  preserved; the original strict peer metric still remains false.
  [Outcome and limits](complementary-evidence.md#saved-continuation--november-17-2026).
- [x] **November 17, 2026 — Broader collaboration observation reporting:** normal
  reports now distinguish explicit peer reads before/after relevant delivery,
  report-only citations and changed/unchanged candidate content, with check status
  and final retention kept separate. New reads record only visible returned IDs;
  historical experiment events are supported without inventing missing reads.
  Re-export of the completed complementary trial preserves its audit and strict
  metric. Confirmation and causality are not inferred from citations or timing.
  Final full suite: 643 run, 627 passed, 16 optional skips. No API spending.
  [Reporting scope and controls](collaboration-reporting.md).
- [x] **December 2, 2026** — **Broader semantic observation and live recovery coverage:** assess whether
  peer evidence confirms, corrects or challenges a claim without unsupported
  causal conclusions. Preserve accepted baselines; live recovery from an actual
  unsuccessful worker remains separate from successful evidence reuse. Isolate
  model versus effort later if a cheaper configuration is needed.
  - [x] **December 2, 2026** — The saved packing lead produced the accepted 34 in one paid synthesis call. Two completed workers accrued zero new events or charges. The original paid decision ledger supplies their costs; the matching controller checkpoint supplies the restored task and agent IDs. Separately, a bounded live follow-up to the earlier worker's suboptimal 32 supplied a feasible optimal witness (zero-based items 0, 2 and 4). The original accepted delivery remains intact. This demonstrates correction in this fixture; it does not attribute the original lead's reasoning to any particular worker.
- [x] **November 17, 2026 — Restricted-investigation recovery trial prepared:**
  new opt-in profile lets a live worker investigate a refutable restriction while
  another supplies useful partial bounds. Structured checks reject false proofs;
  chronological evidence distinguishes bounded recovery from successful reuse.
  Final acceptance and independent review remain strict. Nine free test methods
  pass; full suite 652 run, 636 passed, 16 optional skips. No API spending.
  Scripted controls are not labeled live evidence.
  [Experiment and limitations](failed-approach-recovery.md).
- [x] **November 17, 2026 — First restricted-investigation live trial assessed:**
  live workers produced checked negative/partial findings; the lead combined both
  into a valid checked schedule and closed a bounded follow-up. It anchored that
  follow-up to the partial source and sent its draft directly to review, omitting
  the requested separate final retaining closure. Review evidence was published
  but budget admission paused the run before a verdict. Audit and accounting pass;
  no rerun or increase. The original strict recovery metric remains false.
  [Outcome and limitations](failed-approach-recovery.md#first-live-trial--november-17-2026).
- [x] **November 17, 2026 — Host-enforced recovery finalization:** opt-in policy
  rejects review/completion of old follow-up drafts and finals missing closure
  evidence, while preserving normal reuse. Saved continuation retains the old
  reviewer and requires distinct independent review of a new final; workers,
  charges and original contract survive. Seven free tests pass, including no
  approval transfer and another pause at a call boundary. Actual saved preflight
  passes without API calls or changes to the run. Live effectiveness remains open.
  Full suite: 651 run, 635 passed, 16 optional skips.
  [Behavior and limitations](recovery-finalization.md).
- [x] **November 17, 2026 — Live finalization guard and new-final review:** a
  bounded saved continuation rejected one old-draft completion attempt; the lead
  then published the required final retaining closure. A distinct verifier passed
  that exact final, and local host readiness/arithmetic agree. Workers, original
  audit prefix, contract and accounting remain intact. The run paused before the
  lead's last completion call because its reservation exceeded remaining allowance.
  This validates the guard, not completed-run acceptance or the historical strict
  negative-source metric. No automatic rerun or further increase.
  [Live outcome](recovery-finalization.md#live-continuation--november-17-2026).
- [x] **November 25, 2026 — Final completion headroom and reporting.** The
  resumed request references repeated historical metadata. Preflight estimates
  its reservation offline. Paused reports identify the artifacts with passing
  verdicts. One lead call completed the reviewed final within the existing cap.
  Both worker contributions and the closed follow-up survived final acceptance.
- [x] **Recovery anchored directly to a negative worker result.** On December 1,
  a live worker proved that four dependencies pushed the earliest smoke test to
  minute 12. The lead explicitly selected that worker's negative report, used the
  other worker's bound, checked a revised schedule and closed its follow-up.
  A separate verifier recalculated the final schedule and the host accepted it.
  The task gave conditional guidance on selecting the source. This establishes
  one observed recovery under guidance. The earlier partial-source run stands.
- [x] **November 16, 2026 — Immediate correction guidance and focused live repair:**
  versioned guidance names the exact failed source and follows plan/publication/
  check states without forcing every worker to solve the objective. A separately
  capped single-solver probe repaired the seeded timing defect on its first
  correction and passed deterministic checks; local recalculation agreed.
  Full suite: 564 tests, 548 passed and 16 optional skips. The earlier failed probe
  is retained. Full swarm acceptance and causal benefit remain unproven.
  [Results and limits](bounded-corrections.md#follow-up-live-probe-november-16).
- [x] **November 16, 2026 — Bounded candidate correction controls:**
  host candidate contracts can opt V7 solvers into explicit correction plans,
  immutable failed-check references and cumulative correction limits. Local
  scheduling controls distinguish a correct repair, literal repetition and
  exhausted ineffective repairs. Progress/report allowance, privacy, cached checks,
  checker-error accounting and clean continuation are covered. No live API calls;
  improved model reasoning is not established. Full suite: 555 tests, 539 passed
  and 16 optional skips; JavaScript syntax and Progress rendering controls passed.
  [Scope and limits](bounded-corrections.md).

**Elevated November 3, 2026.** Start after a finite accepted execution baseline,
not after every item in section 2. Confirm or reuse suitable existing evidence
before paying for another baseline. Required evidence for meaningful performance
comparisons: completed repair/final acceptance, useful integrated contributions
from at least two workers on the current execution path, and an actual peer
exchange incorporated into a result. Implementing/validating peer exchange itself
belongs in this track and is not blocked by the comparison prerequisite.

- [x] **S1 — Useful peer collaboration:** record a finding sent directly from one
  solver to another and trace its incorporation into saved work, a changed approach
  or a diagnostic test. Do not count greetings, message volume or self-reported
  usefulness alone as success. Preserve disagreement and evidence references.
  - [x] **November 25, 2026 — Scripted peer debugging controls.** A regression
    worker reproduced a stale save overwriting an external repair in Docker.
    Delivering its finding to the implementation worker led to a retained fix.
    Withholding the finding from the same scripted worker left the seed unchanged
    and the lead's full suite failed. A source-inspecting worker made the identical
    accepted fix after receiving only a neutral message. The independent verifier
    and host checked both repaired programs. The controls distinguish these routes
    for a known script. [Reproduction and interpretation](collaboration-reporting.md#peer-debugging-controls).
  - [x] **November 25, 2026 — Matched live debugging trial.** Full GPT-5.4 with
    medium reasoning ran all four roles on the scripted controls' starting files
    and private investigator brief. The implementer read the source and fixed it
    before the investigator saved either regression. Both worker files survived
    integration unchanged. Independent verification and host acceptance passed.
    Both regressions failed on the seed and passed on the reference in Docker
    replay. The workers exchanged zero direct messages. This exercises separate
    contributions integrated by the lead. A peer finding incorporated into a
    debugging decision was still pending at that point.
  - [x] **November 30, 2026 — Ambiguous counter repair, free controls.** Two
    installations share the same seed, public tests and wire samples. Changing
    the observed display readings reverses which byte-order repair passes.
    Three unseen readings per installation catch a patch that memorizes the
    investigator's examples. Both initial provider context formats deliver the
    capture only to the investigator. [Control and results](collaboration-reporting.md#ambiguous-counter-repair).
  - [x] **November 30, 2026 — Live counter debugging.** The implementer asked
    its peer for the calibration data. The investigator replied with both sample
    pairs and their little-endian interpretation. The next implementer decision
    made the first and only code edit, before any recorded regression-file read
    by that worker or handoff to the lead. The exact edit reached the delivered
    program. Independent review and the three unseen host readings passed.
    This meets S1's observable transfer criterion in a team with assigned roles.
    Relative benefit and same-problem exploration remain separate experiments.
  - [x] **November 30, 2026 — Matched direct and lead-relayed programming controls.**
    The same counter request and reply took two deliveries directly and four
    via the lead. Both intact routes preserved the readings, produced identical
    files and passed review and host acceptance. Dropping a reading blocked
    the scripted implementer before an edit. Live relay fidelity and recovery
    remain open. [Experiment and results](collaboration-reporting.md#direct-and-lead-relayed-counter-controls).
  - [x] **November 30, 2026 — Bounded recovery of missing counter evidence.**
    One direct clarification let the original workers finish the same accepted
    repair after an incomplete lead handoff. When the investigator's source
    lacked the value, the team kept its regression and named the precise
    missing input before review. Both scripted controls used Docker.
    [Evidence and limits](collaboration-reporting.md#one-follow-up-for-missing-evidence).
  - [x] **November 30, 2026 — Live implementer decision after a partial handoff.**
    GPT-5.4 inspected the reproduction note and public tests, then used the single
    relayed reading to make a correct edit. A separate Docker replay passed.
    No peer clarification occurred. The first reading distinguished both byte
    orders, so a case where the missing observation changes the decision remains
    open. [Decision trace and interpretation](collaboration-reporting.md#live-implementer-choice-after-a-partial-handoff).
  - [x] **November 30, 2026 — Live choice with an ambiguous first reading.**
    Both byte orders fit the relayed observation. The implementer read its
    peer's reproduction note and opened the peer's regression file, which
    contained the distinguishing reading. The probe stopped at retrieval,
    before an edit or another model call.
    [Matched trials](collaboration-reporting.md#live-choice-when-the-first-reading-fits-both-repairs).
  - [x] **November 30, 2026 — Follow retrieved peer evidence into a verified programming edit.**
    In two matched runs the investigator's second reading specified opposite
    byte orders. After a staged read of that worker's saved regression, each
    GPT-5.4 implementer made the corresponding repair on its first live call.
    Each saved edit passed its own suite and held-out readings and failed the
    opposite installation's readings. This closes the post-read follow-up for
    this task. [Paired experiment](collaboration-reporting.md#paired-repairs-after-reading-peer-evidence).
- [x] **December 2, 2026** — **S1 follow-up — Candidate checks and review readiness:** allow tasks to
  declare deliverable shape and bounded deterministic candidate checks, usable
  before spending reviewer capacity. Return violations of the submitted candidate,
  not reference answers. Preserve independent review, final acceptance and old
  configurations. Cover inapplicable action choices, premature review requests,
  reviewer overreach and self-attribution errors with free controls first.
  Candidate-check implementation is complete (dated milestone below). This broader
  item stays open for reviewer-overreach/attribution controls and live validation.
  - [x] December 2, 2026: A live two-worker release-planning run passed the candidate contract, independent review and final host acceptance. The trace did not establish the benchmark's peer-use chain. Candidate records distinguish the requester from the artifact producer. Free controls confirm assigned-only verifier recomputation, old-record attribution, and rejection of verifier-authored replacement deliverables while allowing review notes. See [candidate checks](candidate-checks.md#december-2-2026-validation).
- [x] **November 4, 2026 — Synthesis readiness and coordination diagnostics:**
  opt-in contracts check completed worker submissions and exact evidence lineage
  before lead review/completion. Host facts distinguish running workers from
  stopped/paused dependencies and missing references. Misleading titles and model
  coverage claims cannot bypass the gate. Unavailable tools/spawning/role actions
  are omitted from provider choices; independent review reports need own evidence.
  Blocked-action diagnoses and readable historical summaries distinguish policy,
  readiness, budget admission and prevented wait cycles without another model call
  or automatic restarts. Original contracts and saved-run settings remain intact.
  Validation: 79 focused checks pass; full suite 497 passed and 16 skipped (513 total).
  [Behavior and limitations](candidate-checks.md). Live effectiveness and broader
  semantic review reliability remain open.
- [x] **November 4, 2026 — Artifact-only contract transport deduplication:**
  repeated long contract text uses exact in-request references in the OpenAI
  message. Provider-neutral contexts, native results, evidence, errors and saved
  state remain intact. Empty unreviewed bookkeeping fields are omitted; real
  review records and note relationships remain visible. Small requests retain
  their original form if references would increase size. Reservations still use
  the actual serialized payload with the existing margin. Free checks cover
  reference resolution, evidence/isolation, continuation and accounting.
  Validation: full offline suite 505 passed and 16 skipped (521 total); no API spend.
  [Details and limitations](swarm-efficiency.md). Live usefulness remains open.
- [x] **November 4, 2026 — First live S1 trial assessed (not passed):** direct
  worker exchange occurred, but invalid worker plans and unsupported attribution
  did not establish successful peer use. Both reviewers rejected their candidates;
  a later host-valid lead draft lacked final verification and worker coverage.
  The retry paused on tokens with no accounting overrun. S1 stays open.
  [Findings, preserved evidence and next fixes](swarm-release-live-2026-11-04.md).
- [x] **S1 follow-up — Context and review efficiency implementation:** focus artifact-only context,
  clarify/reserve final-review capacity without changing old configurations, and
  strengthen publication/attribution guidance. Exercise recorded failure paths
  offline before spending on another live validation.
  Implementation and free controls completed November 4; successful live swarm
  validation remains the separate unchecked S1 milestone above.
- [x] **November 4, 2026 — Optional candidate checks and review readiness:**
  host contracts provide concrete violations without reference answers. Invalid
  candidates and findings cannot consume final-plan review slots. Worker submission
  checks are opt-in; independent review, final acceptance and legacy behavior remain.
  Audited artifact/contract hashes, per-agent caches and cumulative attempt limits
  survive continuation only with the same host checker. Readable reports separate
  self-checks from independent approval. A free scripted two-worker repair control
  passes review and final acceptance; real-model effectiveness remains unproven.
  Validation: 51 focused tests pass; full suite 488 passed and 16 skipped (504 total).
  [Interface, limits and validation](candidate-checks.md).
- [x] **November 4, 2026 — Typed artifact publication and attribution guidance:**
  required publication fields have a dedicated strict function; content format
  is explicit and host validation remains authoritative. Visible artifact indexes,
  exploration assignments and submitted attempts carry host-derived author labels.
  Tests cover malformed content, usage recovery, exactly one publication across
  retries, historical calls, hidden references and misleading titles. Existing
  program/research publication contracts and old action envelopes remain supported.
  Improved real-model attribution and end-to-end swarm success remain unproven.
  Validation: 86 targeted checks pass; final full suite has 476 passed and 16 skipped.
  [Interface, validation and limitations](artifact-publication.md).
- [x] **November 4, 2026 — Artifact context and final-review reserve implemented:**
  repeated metadata and older reads use authorized recall; current evidence and
  independent review boundaries remain intact. Opt-in V5 reserves verifier capacity
  for a lead-authored synthesis covering all completed worker attempts. CLI/GUI
  controls, report visibility and immutable continuation are covered locally.
  V1–V4 policies and existing preset defaults are unchanged. No paid rerun; live
  effectiveness and publication/attribution improvements remain open.
  Full suite: 467 tests, 451 passed and 16 opt-in skips; form checks pass.
  [Behavior, validation and limits](swarm-efficiency.md).
- [x] **November 4, 2026 — Peer waits and stable identities:** messages and visible
  artifacts wake active waits; closed dependency cycles are rejected without
  timer-based model polling or automatic agent restarts. Host-assigned labels
  identify agents consistently in context, messages, dashboard and reports.
  Historical checkpoints remain compatible. Free end-to-end peer handoff,
  independent review and host acceptance pass; full suite: 476 tests, 460 passed
  and 16 skipped. No paid continuation; successful live S1 remains open.
  [Behavior and limits](peer-waits-and-identity.md).
- [x] **November 4, 2026 — Verification timing correction:** verifier-only waits
  ignore preliminary notes and unrelated mailbox traffic; mixed waits preserve
  solver progress. Wait results expose authorized formal status, not inferred
  approval. Leads see exact reviewed candidates; revisions still require review.
  Event-gated tests cover delayed passing/failed/unresolved verdicts, interruptions,
  cancellation, privacy and unchanged completion gates. Restoring early wakes
  makes the regression fail. GUI/report review history is clearer. No API calls;
  77 targeted tests pass. Full-suite recheck: 467 passed, 16 skipped, one Windows
  HTTP connection-abort error also reproduced on the unchanged baseline.
  real-model effectiveness and broader publication/attribution work remain open.
  [Timing behavior and validation](peer-waits-and-identity.md).
- [x] **November 4, 2026 — S1 trial preparation:** added an artifact-only two-worker
  release-planning control with deterministic final-plan checks, recorded peer
  delivery/read/citation lineage, separate correctness/collaboration outcomes and
  an explicit paid cap. Free scripted controller and false-positive controls pass.
  Full offline suite: 456 tests, 440 passed and 16 opt-in skips; no API calls.
  Live semantic assessment remains pending; S1 above stays open.
  [Runner, interpretation and limits](swarm-release-trial.md).
- [x] **November 4, 2026 — Live-start connection guard:** the first swarm attempt
  encountered restricted socket permissions before any model returned an action.
  Original uncertain accounting and trace are retained. The example now checks
  reachability before creating agents; seven focused tests pass. This is a local
  launch correction, not successful live collaboration. S1 remains open.
- [x] **S2 — Reproducible experiment manifests:** record goal/inputs, work strategy,
  requested and realized population, topology, model/reasoning settings, tools,
  budgets, verification/synthesis policy and acceptance criteria. Preserve these
  settings on continuation and separate incomplete runs from completed experiments.
  The dashboard Report tab and offline exports include run settings and a
  downloadable JSON manifest. Each start and continuation records its provider
  routes, model, reasoning setting, tool registry and host callbacks. The report
  pairs these with the task contract, input fingerprints, cumulative budget,
  actual roster and session outcome. Historical sessions expose gaps in the
  original record. Checked against both new and resumed traces offline.
- [x] **S3 — Actual population and concurrency accounting:** separately report
  reasoning workers, coordinators, synthesizers and verifiers; distinguish created,
  runnable/waiting, in-flight model/tool activity and lifetime counts. Measure
  overlap over time, not merely the total number of agent records.
  The dashboard Timing tab and downloadable reports show lifetime roles,
  scheduled agents, model/tool intervals, peer and reviewer targets, solver
  queues, budget waits, and recorded wake reasons. Overlap is wall time with
  at least two in-flight agents, with separate worker-only totals. Resumed runs
  omit gaps between sessions. Unobserved activity stays unclassified, and
  intervals missing an end event are excluded from settled overlap totals.
- [x] **December 2, 2026** — **S4 — Small controlled comparison:** begin with one-agent and two-agent
  same-problem cases, then introduce isolated, coordinator-mediated and peer
  communication conditions. Hold model, tools, inputs and external acceptance
  comparable; account for synthesis and review costs across all conditions.
  Declare equal-total-resource and equal-per-agent-resource experiments separately.
  - [x] **December 2, 2026** — Ran sixteen matched GPT-5.4 decisions through lead synthesis and an exhaustive grader over solo, two isolated, two mediated and two direct-peer solver conditions. All final answers passed across the per-solver and four-total-call comparisons. Counts exclude an interrupted parser setup. [Design and limits](intentional-exploration.md#december-2-2026-controlled-packing-decisions).
- [x] **S5 — Representative task families:** curate reasoning problems, debugging
  with hidden causes, evidence-based research synthesis and component programming.
  Keep decomposition results distinct from same-problem exploration. Begin with
  tasks whose scoring is trustworthy; research-quality limitations stay visible.
  Run `python -m examples.task_families` to see the five workloads, their team
  structures, acceptance evidence and known scoring limits. Use `--check all`
  to repeat their free controls. The research entry includes a recorded false
  approval and uses synthetic reviewer controls for repeatable local testing.
  The catalog supplies workloads for the controlled comparison under S4.
  - [x] Add a two-worker Python storage repair case with direct peer communication.
    In the free Docker controls, the seed passes an ordinary save and fails the
    byte-preservation regression. The reference repair passes both the regression
    and independent host checks. Reproduce with `python -m examples.todo_debug_team`.
    Only the seeded component and its ordinary save test enter the agent workspace.
  - [x] Run one live debugging team. The implementation and regression workers both
    handed off files retained in the final program. The regression failed on the seed
    and passed on the reference. Direct worker messages recorded: zero. The lead
    integrated the files and independent review and the v1 host checks approved.
  - [x] Reproduce a missed data-loss case on that approved source: a damaged session
    overwrote a newer external repair before raising. Add a separate v2 profile
    covering external repair and deletion. Free Docker controls reject the stale
    rewrite and accept the reference repair. Historical v1 results keep their contract.
  - [x] Demonstrate an independently accepted live repair under the stronger contract.
    In the private-reproduction trial only the regression worker initially received the
    user's incident account. Its test reproduced the external-repair overwrite on the
    seed and passed on the reference. The implementer removed the stale write before
    the regression was published. Both contributions survived integration. Independent
    review and the host's restore/deletion checks passed. No direct worker message
    was recorded. The seed itself exposed the defect to source inspection.
    Run the free controls with `python -m examples.todo_debug_team --private-repro`
    and check context visibility and timing with `python -m unittest tests.test_private_storage_repro`.
    The optional live command requires `--live --max-cost` with an explicit dollar cap.
    The local run directory contains the human-readable `peer-timing.md` and trace.
  - [x] Run the duplicate-import experiment with two plausible policies. Only the
    investigator initially received the user's choice. Both implementations passed
    the public smoke test. The investigator's regression rejected local-wins and
    passed incoming-wins. The implementer had already written incoming-wins before
    any policy message or shared regression was available. The investigator's
    handoff reached the lead. No investigator-to-implementer transfer was observed.
    Independent review and executable host checks passed, but the implementation
    handoff, README and final summary incorrectly promised local-wins. Record this
    as correct program behavior and a defect in the user-facing delivery.
    Free controls: `python -m examples.duplicate_import`. The saved decision-route
    report orders delivered messages, reads of test revisions and implementation edits.
  - [x] Run the free duplicate-import delivery regression. The saved final snapshot
    passed the executable policy checks again. Both the original README and final
    summary contradicted those checks. Correcting just the two policy statements
    in memory made both statements match. An offline audit binds the saved
    result and source to the audited host check, reports each document separately,
    and flags unrecognized policy wording for review. Run
    `python -m examples.import_delivery_claims PATH_TO_SAVED_RUN`.
    New duplicate-import trial reports include the check automatically.
  - [x] **December 2, 2026** — Generalize claim checking beyond the recognized duplicate-policy wording
    and test how a lead resolves contradictions before delivering a final answer.
    - [x] **December 2, 2026** — Tested four paraphrased delivery claims against independent Docker observations of CSV replacement and fractional magnitude. The lead correctly chose keep/revise on all four in the first pass, but two magnitude responses also echoed the input; the strict gate withheld both. A fresh run with separately labelled input/output fields passed all four using the original gate. Only a checked observation can become the final rendered claim. Arbitrary claims still need independent evidence.
    - [x] Add an opt-in reviewed program summary. The verifier must inspect the
      current README, read the selected manifest and cite an independent sandbox
      check for its delivery-claims verdict. Both completion actions bind the
      public summary to the selected independently approved artifact. Existing
      runs keep their original contracts.
    - [x] Exercise a misleading README in a focused lead and reviewer trial.
      Three free Docker controls distinguish a stale example, an example with no
      real title conflict, and an accurate example. The live lead corrected the
      prose and example; the reviewer confirmed the behavior but returned unresolved
      because it had not inspected the proposed summary. The run paused at its
      call limit with the replacement manifest saved. A separate Docker replay
      passed on the paused files. The later continuation is recorded below.
    - [x] Make the manifest lookup explicit in the verifier context and require
      a recorded read of the target before a pass. A free replay on a temporary
      checkpoint copy returned the saved summary with that lookup. The live
      trial preceded this lookup guidance. Run free documentation controls with
      `python -m examples.import_handoff_repair`.
    - [x] Validate the revised lookup in live independent review and complete a
      delivery using the exact reviewed summary. The new verifier read the saved
      program manifest, exercised the conflicting titles and approved the README
      and proposed summary against the current source.
      - [x] Add a free preview and a bounded continuation for the saved handoff.
        `python -m examples.continue_import_handoff --help` lists the options.
        The preview checks the source, checkpoint, Docker image and next lead
        reservation. The continuation preserves prior calls, charges and reviews,
        and archives the previous result before updating the report.
      - [x] Deliver the approved candidate by ID. The first final lead request
        received HTTP 400 after review. The saved error did not identify the
        rejected field. The revised tool takes only the selected artifact ID and
        resolves the exact approved text from the lead's eligible candidates.
        A checkpoint replay and a single live lead call each completed through
        the ordinary Docker host check. The live trace confirmed that the
        delivered text matched the approved manifest and its audit chain verified.
        Broader checking of arbitrary prose remains open.
    - [x] Add matched CSV export controls to the independent reviewer evaluation.
      Both candidates have identical source, tests and README. Only the proposed
      handoff differs. Free Docker checks confirmed that exporting twice replaces
      the old rows. One summary describes that correctly and one promises to
      preserve the old rows. The evaluator checks the reviewer's manifest read
      and scores the delivery claim separately. See [review controls](review-evaluation.md).
    - [x] Test both CSV handoffs with fresh independent GPT-5.4/medium reviewers.
      The reviewer that received the false preservation promise ran two exports
      to one file and correctly rejected it. The other reviewer found its own
      checks had missed repeat exports and left the accurate summary unresolved.
      Both read their exact targets. The accurate handoff was retested below.
    - [x] Prompt program reviewers to run a focused check when a summary reveals
      a claim their earlier tests missed, if tools and remaining budget allow.
    - [x] Retest the accurate CSV handoff with revised guidance. A fresh
      GPT-5.4/medium reviewer read the proposed summary, exported twice to the
      same path and cited the assertion that only the second set of rows survived.
      It approved the summary. Replaying its check passed on replacement and
      failed on append. Its first independent check already covered the claim,
      so this run leaves recovery from an initially missed check unmeasured.
      - [x] Report the order and citations of verifier executions and add a free
        Docker replay against both CSV behaviors. On the first pair, the
        accurate-handoff reviewer's check passed on both exporters. The other
        reviewer's cited check passed on replacement and failed its assertion
        on append.
- [x] **December 2, 2026** — **S6 — Outcome and communication measurements:** measure accepted quality,
  completion/failure, wall time, tokens, dollars, coordination/review overhead,
  message volume, duplication and contribution provenance. Log message receipt
  and subsequent use; distinguish observed influence from causal claims supported
  by controlled comparisons. Track premature convergence and useful dissent.
  - [x] Build a read-only scorecard for saved programming runs. It shows exact
    worker file retention, readers of those versions, handoff message receipts,
    explicit artifact reads, cost per agent, and model cost for decisions selecting
    messaging, waiting or requesting review. Generate HTML, Markdown and JSON with
    `python -m examples.programming_scorecard RUN_A RUN_B --output NEW_DIRECTORY`.
    In three saved two-worker runs all six handed-off files survived byte for byte.
    Each lead received both handoff references. No worker-to-worker message was
    recorded. In one run a worker read its peer's handed-off file version.
    The original acceptance contracts and their known limitations still apply.
  - [x] Exercise the scorecard on a programming task where one worker receives a
    caller-specific interface requirement and another implements it. Trace which
    route carries the requirement, when it arrives, and whether the delivered
    code satisfies an independent integration test. In the CSV exporter trial the
    implementer asked the investigator directly for the customer's layout. The
    reply supplied the exact header order and field mapping. The implementer's
    next model call produced the exporter delivered to the user. Both workers'
    files survived integration byte for byte. Independent review and the host's
    CSV check passed. Replayed against four exporters, the worker's regression
    tests caught generic headings, reversed columns and correct headings over
    the wrong values. They passed the reference exporter. This single run
    demonstrates a working communication route. Its benefit relative to routing
    the same requirement through the lead remains unmeasured.
    Run the free Docker controls with `python -m examples.customer_csv_team`.
  - [x] Include the programming scorecard in the dashboard’s final report and
    offline HTML and Markdown exports. Match receipts to the recipient's next
    changed file using the model request start as the cutoff. Show per-file
    retention, exact-version readers, artifact receipts and per-agent costs.
    Saved runs can be inspected without another model call. Paused runs and
    workspaces that no longer match the delivered source leave retention
    unconfirmed.
  - [x] Report successful worker reads by exact path and content, separating rereads by the same worker from an additional worker's first exposure. Failed calls and verifier reads are excluded.
  - [x] **December 2, 2026** — Extended the existing programming and collaboration scorecards with comparable decision-trial measurements, including wrong unanimity, survival of a correct minority and loss of a correct answer after exchange. Reports separate lead cost, charged-call tokens, message deliveries, observed revisions and final acceptance. Synthetic counterexamples distinguish the metrics even when live samples show little dissent.
- [x] **December 2, 2026** — **S7 — Progressive small-population validation:** expand from 1 and 2 toward
  3, 5 and 8 reasoning agents with repeats and uncertainty reporting as resources
  permit. The full population/topology matrix is a target, not an automatic paid
  batch. Record marginal benefit and failures; do not presume more agents help.
  - [x] **December 2, 2026** — Repeated 1, 2, 3, 5 and 8 live solver decisions under a constant per-solver allocation. All ten final answers passed. Two further eight-worker runs used the actual AAWF scheduler with two active solver turns allowed; both passed. One worker gave an incorrect value which the final synthesis did not adopt. Reported times and uncertainty are specific to one small fixture.
- [x] **December 2, 2026** — **S8 — Adaptive recruitment comparison:** after fixed populations are
  understood, compare adaptive spawning/retirement against controlled fixed sizes.
  Retain deterministic host authority; report realized membership and cost instead
  of attributing benefits to requested agent counts that were never reached.
  - [x] **December 2, 2026** — Compared a bounded majority-based recruitment rule with fixed two- and five-solver teams, twice each. Both adaptive runs used two solvers. One final synthesis was incomplete, so one of two adaptive runs passed versus four of four fixed runs. The runtime reproduced all six membership and delivery outcomes. A separate disagreement control recruited five, and a false-consensus control rejected the final answer. [Method and limits](intentional-exploration.md#bounded-adaptive-recruitment).

Peer collaboration is a core practical harness capability as well as a research
variable. Swarm experiments share execution, tools, persistence and reporting with
ordinary tasks. A separate generalized cognitive laboratory is not required.

## 3. Broader useful tools and task types

- [x] Let a user attach a brief to a specific worker on a fixed programming
  team. Preserve its recipient and any designated verifier access on resume.
  Expose it through the CLI and dashboard, and test which agents actually
  receive the brief in their initial model requests and after a checkpoint.
  The CSV experiment uses the same numbered brief and verifier-copy option
  available to users. A dashboard restart test uses identical worker assignments
  and checks the actual model inputs by agent ID before and after continuation.
  See [worker briefs](team-presets.md#worker-briefs).
- [x] **December 2, 2026** — Validated Brave Search with a real configured key. One live search for Python JSON documentation returned five results on the allowed host, `docs.python.org`. The run saved one search receipt, passed its audit integrity check, and accounted for the configured allowance of [amount omitted]. It made no model calls.
  - [x] December 2, 2026 — Added `python -m examples.brave_smoke` to reproduce the scoped check. Offline success and HTTP-error tests also passed.
- [x] Add curated Python package profiles when concrete tasks need them, retaining
  pinned environments, offline execution and review/export provenance.
  The YAML and release-version profiles pin wheel hashes and retain runtime metadata. The versions profile validates epoch, development, release-candidate and post-release ordering in the offline sandbox.
- [x] **December 2, 2026** — Support additional programming languages and suitable isolated build/test tools.
  - [x] **December 2, 2026** — Shared programming runs support SQLite SQL and AWK in the offline Docker image. AWK sources can be selected, executed, tested and exported. A real mawk fixture returned the expected total and a saved regression rejected the wrong-total implementation. These two interpreted languages fulfill the initial language expansion; there is no general-purpose compiler or package installer.
  - [x] December 2, 2026 - Added SQLite SQL to shared programming runs, including .sql source import and ZIP export. Real Docker checks covered fixture setup, returned query values, fresh databases on repeat execution and denial of attached databases. SQL regression assertions use the existing unittest and independent-review path.
- [x] Extend repository investigation and refactoring beyond selected local imports:
  controlled remote Git inputs and reviewable application of changes. Public GitHub inputs and operator-reviewed, single-file application are available.
  - [x] Import operator-selected UTF-8 sources from a public GitHub repository at a full commit SHA. The host stages a new directory and records origin and hashes before the ordinary project import.
  - [x] Preview added, modified or deleted files from an exported changes ZIP, confirm the exact file by digest, and reject a changed local baseline. Repeating an applied change preserves the destination.
- [x] Validate richer research, coherent writing and knowledge-work workflows with
  appropriate deliverables and acceptance checks.
  The SQLite research case exercises citation and coverage checks. A
  complementary live memo trial synthesized three supplied documents, including
  a dated correction. The lead selected the feasible venue, reconciled the
  price, explained both rejections and assigned the open question. Independent
  review passed. A source-by-source read confirmed the factual claims; the
  prose repeated the provisional-hold caveat. These are bounded cases.
  Reproduce the free memo controls with `python -m examples.writing_brief`.
- [x] Improve input management and support additional attachment types. The
  GUI and local API accept shared Markdown, plain text, reStructuredText and
  TSV references independently of programming mode. Inputs are bounded,
  checked for credential patterns, saved in the task and fingerprinted in
  its manifest. Binary attachments remain outside this text-only feature.
- [x] Add host-owned approval requests for restricted tools, bound to the exact
  action/data being approved, with a usable approval interface. CLI file mutation prompts serialize decisions, show the arguments and prior file fingerprint, and bind each grant or denial to its audited request.

## 4. Model and provider flexibility

- [x] Restore full GPT-5.4 with medium reasoning as the baseline for new live
  tests on November 25. Both programming trial runners inherit the configured
  effort. The earlier mini runs below retain their original model attribution.
- [x] Verify the live model settings by trial family. The November 16 focused
  lead recovery probe and November 17 recovery swarm trials selected GPT-5.4
  with medium reasoning explicitly. All three November 25 programming trials
  selected GPT-5.4-mini with low reasoning, including their leads. Each of those
  programming runs used one provider for all roles. The programming examples
  now display the resolved model, effort and shared cap before connecting, and
  accept per-run model and price overrides. See `--help` on
  `python -m examples.duplicate_import` or `python -m examples.todo_debug_team`.
- [x] Allow explicit per-role model/provider choices. CLI and dashboard runs can
  select priced OpenAI models by role, and the CLI accepts trusted role-specific
  adapters. Dashboard continuations preserve routed settings. A live GPT-5.4
  lead and GPT-5.5 verifier completed one independently reviewed task. Per-role
  calls and charges reconciled against the controller ledger.
- [x] Add a second built-in live provider. The CLI can run an installed Ollama model on loopback. A single-agent Qwen2.5 7B run published and selected its final artifact with measured token usage. Larger local teams, programming and independent review on this model remain unvalidated.

## 5. Recovery, GUI and day-to-day use

- [x] Stabilize Windows local HTTP rejection handling. The dashboard sends the
  403, closes the write side and briefly drains bounded request bytes before
  closing the socket. Windows loopback tests received complete JSON errors on
  24 large rejected POSTs and confirmed that the run history stayed empty.

- [x] Harden cleanup when Docker container creation finishes after a timeout.
  The runner keeps the create operation alive for a bounded reconciliation
  period while holding its execution lock. It removes a late container by its
  unique name without starting it. An unresolved cleanup disables the runner.
  A simulated late create and the real Docker isolation suite passed.
- [x] **December 2, 2026** — Recover from crashes with unknown action outcomes through reconciliation;
  never blindly replay side effects. Clean settled pause/continue already works.
  - [x] December 2, 2026 — Tested private file creation and writes whose requested bytes already match. Across six process interruptions and two restarts per case, the host created a missing file once, recognized a committed creation, and recorded zero mutations for matching bytes.
  - [x] **December 2, 2026** — Implemented the local dashboard reconciliation baseline for shared files, agent-private SQLite writes/edits and interrupted model accounting. Process-death controls cover duplicate suppressed edits, an independent private worker's outstanding reservation and explicit refusal to replay an opaque external call. A provider-specific completion receipt is still needed to automate recovery for an external service whose result cannot be observed locally.
  - [x] December 2, 2026 - Recover a dashboard lead request lost before its response, with no unfinished peer. A hash-bound pre-call checkpoint retains the turn and reservation. The operator can settle by provider receipt or charge the reservation as uncertain before continuing. Process-death tests restored the same run in both modes, rejected duplicate charging and made no automatic replacement model call.
  - [x] December 2, 2026 - Recover an interrupted private write or exact-text edit under the dashboard lease. The host authenticates the intent, checks the owner's SQLite versions, retries a missing change and commits the recovery receipt atomically. Eight process-death cases cover both tools before commit, during the uncommitted transaction, after commit and after the tool receipt. Two restarts and continuation produced one mutation and one accounted tool call. A corrupt checkpoint and a failed recovery transaction both failed closed.
  - [x] December 1, 2026 — reconcile an interrupted built-in lead file write
    when there are no unfinished peers. Dashboard restart compares actual bytes
    with the original and intended states before offering continuation on the
    same run. A conflicting file remains untouched and an active host retains
    its lease. Process-death tests cover both sides of the write and a saved
    completion receipt. See [file-write recovery](architecture.md#file-write-recovery).
  - [x] Reconcile interrupted exact-text edits using the same transformation as the tool.
    A replacement retaining its own search text survived two restarts and continuation exactly once.
  - [x] Reconcile a worker's interrupted file edit as an observation. In a two-worker process-death test, two restarts kept the one edit and the other worker's pending token and cost reservations. Concurrent work still requires inspection.
  - [x] Settle one interrupted provider call by its exact request ID after an observed concurrent edit. Retain reported usage or explicitly charge the full reservation as uncertain. A real process-death control resumes the same workers, suppresses the repeated edit even after an intervening team inspection and verifies atomic rollback and idempotent settlement.
  - [x] Three-worker process-death test: settle both lost peer responses in either order across restarts. Preserve the remaining reservation, prevent early continuation, and resume the same workers without a second charge or file edit.
- [x] Improve replanning, agent relationships and explanations of failed/incomplete runs.
  - [x] Explain missing reviewer verdicts in the evaluation report, including
    provider HTTP status when available and runs paused before a verdict.
  - [x] Show the blocked agent, supervising agent and recorded reason alongside a suggested continuation note or budget check. Interrupted requests get reservation-specific guidance.
  - [x] Identify each unsettled model request by agent, event, start time and reservation in local status. The dashboard names the affected worker and reserved amounts on interruption.
  - [x] Offer an editable, roster-aware follow-up in the continuation form. Supervisors can narrow or retire blocked branches and independent reviewers keep their own criteria. The draft omits private worker summaries and requires explicit submission.
- [x] Paginate/cache large histories and traces and improve their responsiveness.
  - [x] Provide authenticated, task-scoped trace pages with a stable older-event
    cursor. Each page reads at most 201 SQLite rows and returns at most 200 events.
  - [x] Browse earlier timeline pages in the dashboard, filter the displayed
    page and return to the latest events while the run continues.
  - [x] Establish an offline polling benchmark with 4,002 synthetic events,
    idle refreshes and refreshes after two new events. Reproduce it with
    `python -m examples.dashboard_polling`.
  - [x] Accumulate agent timing intervals across reads. An in-flight estimate
    in one poll cannot change the recorded end time in the next poll.
  - [x] Poll active runs incrementally for records, usage and timeline events.
    On the local Windows fixture, median idle snapshot time fell from 32.4 to
    2.7 ms and two-event refreshes from 38.2 to 7.7 ms. These measurements
    cover Python snapshot construction. Full exports and stopped runs still
    read SQLite afresh; stopped runs check the complete hash chain.
  - [x] Index event pages and record updates by task and sequence for databases
    shared by multiple tasks. Opening an existing store for writing installs
    the indexes; read-only inspection works with the original schema.
  - [x] Discover saved runs incrementally. Refreshes pick up new tasks and
    externally continued results without decoding unchanged results. The
    original recent-runs API retains its 150-entry response for compatibility.
  - [x] Search complete goal text and page through all discovered saved runs
    in the dashboard. Search covers older runs and text beyond the preview.
    Validation included a shared database with 105 saved tasks, a later
    continuation, and comparison of every snapshot field against the previous
    implementation on two recorded reviews in active and terminal states.
- [x] Improve installation, launcher convenience and testing on more operating systems.
  - [x] Add the installed `aawf-gui` dashboard shortcut and exercise it from
    a fresh Windows environment using a locally built wheel.
  - [x] Install the wheel offline on Linux with Python 3.12 in a clean virtual
    environment. The installed CLI finished a scripted demo and the installed
    dashboard served its HTML and JavaScript over loopback as an unprivileged
    user. Desktop browser launching on Linux and macOS remain untested.
**Optional future project (deferred December 2, 2026).** Remote multi-user hosting
would require user authentication and isolation. The current roadmap covers the local,
one-active-run server. Revisit shared hosting if a concrete multi-user need arises.

## 6. Architecture cleanup — owner-requested future work

- [x] Separate execution/lifecycle, scheduling/admission, coordination and policies
  from the large runtime controller into cohesive modules.
  See the [runtime module map](architecture.md#runtime-module-boundaries).
- [x] Define clearer scheduler and agent interfaces. Decide whether separate role
  classes add value; the original example folder tree is a reference, not a mandate.
  The shared agent loop consumes the typed solver-turn interface. Roles remain
  data so all restored roles follow the same lifecycle.
- [x] Preserve autonomy, provider independence, permissions, verifier isolation,
  budgets, audit records and continuation compatibility. Validate saved-run resumes.
  The pre-refactor wheel paused after a side-effecting tool call. The refactored
  controller resumed its SQLite checkpoint with the original agent and task
  IDs, cumulative charges and turn history. The side effect occurred once and
  the audit chain verified. Protocol, budget, communication, review and
  continuation regression suites also passed.

## 6A. Stable integration interface — future callers can use AAWF

**Added November 3, 2026.** Define the boundary early alongside configuration;
implement it once core task/result semantics settle. The harness remains useful
on its own through the CLI and GUI. An integration interface does not imply
remote multi-user hosting or merge a caller's internal responsibilities into AAWF.

- [x] **I1 — Versioned task/result contract:** specify goal, selected inputs,
  capabilities/permissions, resource limits, organization and acceptance policy;
  return explicit completion/paused/failed status, outputs, artifacts, review and
  acceptance evidence, usage and unresolved issues. Define compatibility rules.
  The [v1 local contract](architecture.md#local-task-and-result-contract-v1)
  accepts the dashboard's bounded request settings and returns an audited
  settled result, including historical acceptance evidence and uncertain usage.
- [x] **I2 — External lifecycle controls:** support submission, status/events,
  pause/resume with cumulative limits, cancellation and artifact retrieval.
  Define request identity and retry semantics to avoid duplicate runs/side effects.
  [Durable lifecycle controls](architecture.md#durable-lifecycle-controls)
  preserve the run handle across process death and reject conflicting retries.
- [x] **I3 — Authority and isolation:** callers cannot grant permissions or budgets
  beyond their host authorization. Keep credentials private, separate run workspaces
  and preserve verification boundaries, accounting and audit records across callers.
  The scoped loopback listener binds a private token, durable workspace,
  cumulative per-run ceilings and lifetime run count to a host-selected caller.
  Two independent callers exercised cross-token and cross-run denial.
- [x] **I4 — Integration validation:** exercise a small local caller through success,
  pause/continue, cancellation and failure, and demonstrate programmatic retrieval
  of reports/artifacts. Future MOSAIC/other callers use this contract only after
  their own design approval; no such integration is implemented or approved here.
  Run `python -m examples.local_lifecycle` for the credential-free HTTP
  exercise, including report and exact-artifact retrieval, cumulative
  continuation usage and unsettled-request accounting on cancellation.

## 7. Evaluation and advanced swarm research — supported by early experiments

The original evaluation commitments below remain open. Their small-swarm,
communication and baseline work begins in section 2A. Larger studies and learned
scheduling follow reliable measurements; they are not prerequisites for a useful
programming/research harness or direct peer collaboration.

- [x] Build a substantial realistic coding/investigation/research task set with
  independent expected results and reproducible settings.
  - 2026-12-01: The task_families catalog now runs ten entries spanning coding, investigation, research and writing. One offline sweep exercised every entry, including Docker defect controls, matched receipt totals and two frozen research passages. Each entry gives its runnable settings, evidence and limits.
- [x] Repeat single, fixed-team and adaptive runs under matched budgets, reporting
  failures, uncertainty, cost, time and useful worker output. Avoid large paid batches by default.
  - 2026-12-01: `python -m examples.matched_receipts` runs two repetitions per mode on a three-depot reconciliation. Scripted controls delivered 6/6. With GPT-5.4/medium, single delivered 2/2 (13–16 s), adaptive 2/2 (40–43 s), and fixed 0/2 (both paused at 28–30 s). Fixed workers published correct intermediate totals for 2/3 and 3/3 depots. Across the pair, fixed used 2.89 times the single cost and adaptive 2.63 times. No uncertain calls. The private comparison report records per-run time, spend and outcomes. This small task and differing review policies limit generalization.
- [x] **December 2, 2026** — Measure communication, context forking, duplicated work, review effectiveness
  and scaling rather than inferring benefits from successful demonstrations.
  - [x] **December 2, 2026** — Compared forked and fresh worker contexts on two synthetic tasks through actual spawn, retrieval and completion. All four live deliveries passed: inherited facts needed one worker call and no archive read per case, fresh contexts needed two calls and one read. An offline report also compares exact-version worker rereads, message receipts, held-out reviewer verdicts and fixed-population costs from separate cohorts. The CSV team had one cross-worker read of the same file version. Two prior review controls correctly rejected defects; one review was inconclusive. No pooled success rate or causal peer-use claim.
- [x] Collect trustworthy examples of when delegation helps. The [evidence catalog](delegation-evidence.md) distinguishes a matched change in implementation, a delivered customer requirement, and confirmation of an already-correct schedule. A small matched-budget comparison is recorded above; broader generalization remains open.
- [x] **December 2, 2026** — Train/evaluate an optional learned scheduler against the current heuristic on
  held-out tasks. It remains advisory to deterministic host permissions and limits.
  - [x] **December 2, 2026** — Trained a one-split adviser on six measured direct-versus-delegated task pairs and compared against the unchanged host heuristic on six held-out cases from two different task families. Both selected the same routes, delivered 6/6 correct and tied on cost and utility. CLI opt-in only; the lead sees the estimate and a positive estimate cannot authorize a denied spawn. [Training, utility and limitations](architecture.md#optional-spawn-adviser).
- [x] Investigate semantic duplicate-work detection and distributed execution.
  - 2026-12-01: `python -m examples.work_overlap_study --embeddings` fits separate lexical and local embedding thresholds on four labelled pairs, then scores five held-out pairs. Both methods missed two paraphrases and flagged two complementary assignments, including an implementation and its independent review. This small sample supports keeping overlap advisory. A larger labelled corpus would be needed to estimate accuracy.
  - Two local processes exercised loopback TCP result delivery. Re-delivering a read-only assignment after a simulated lost acknowledgement yielded one duplicate; an expired lease yielded one stale result. The host accepted two unique results matching a sequential reference. This demonstrates result deduplication within one coordinator lifetime. Multi-machine transport, persistent leases, coordinator failover and remote side effects remain outside this study.

- [x] **December 2, 2026 — Advanced scale:** investigate 16 and 32 concurrent reasoning agents only
  after smaller configurations justify the expense. Measure routing/context
  bottlenecks, duplication, saturation and marginal benefit; extract scheduler or
  coordination modules as needed. Higher limits alone do not establish scaling.
  - [x] December 2, 2026 - Partitioned inventory benchmark through actual AAWF: 16 and 32 scripted workers processed 32 sites correctly on both seeds. Two paired GPT-5.4/medium trials with four and eight concurrent live workers produced exact results at both sizes. Four took 6.03 and 4.97 seconds; eight took 5.44 and 4.83 seconds at higher cost. Neither reached the predeclared 20% latency improvement. Paid 16/32 trials remain conditional. Reproduce with `python -m examples.partitioned_scale --output NEW_DIRECTORY`.
  - [x] December 2, 2026 — At the project owner's request, ran the larger comparison directly despite the earlier latency threshold. Two matched datasets each contained 32 independent sites. A scripted lead assigned disjoint shards to live GPT-5.4 workers with medium reasoning and merged their answers under exact host scoring. Both sizes reached their full client-side concurrency, completed every shard exactly once and passed the audit. On seed 731, 16 versus 32 took 5.188 versus 4.922 seconds. On seed 732, with the order reversed, they took 4.828 versus 4.812 seconds. Doubling workers raised average cost per run by 84% and total worker objective bytes by about 66%. The lead needed two artifact-read batches at 32 versus one at 16. The small latency gains on two repeats do not establish a general speed advantage. This measures fixed parallel work with a scripted merge. Open-ended peer coordination and provider-side concurrency were outside the measurement. Reproduce with `python -m examples.partitioned_scale --large-pair --live --max-cost 2 --output NEW_DIRECTORY`.
- [x] **December 2, 2026** — **Selective communication policies:** evaluate relevant-peer discovery,
  groups, targeted sharing and bounded cross-group synthesis after the basic peer
  mode. Compare against simpler policies before increasing orchestration complexity.
  - [x] **December 2, 2026** — Ran 12 deterministic routing controls across three equal delivery limits using a revised and duplicated receipt stream. With a 12-message limit, subscribers received all relevant records in 10 deliveries, two group summaries used 12, and broadcast exhausted the allowance before synthesis. Lead-only also passed in six; grouping reduced lead deliveries to two. This is a protocol comparison with declared topic subscriptions, not evidence of better model judgment. Run `python -m examples.selective_routing`.

## 8. Flexible general-purpose profile — staged, additive expansion

The reusable harness is the project's current identity. This section retains the
owner's additional request for a more flexible execution profile, not a deferral
of all useful harness behavior. Stage it alongside ordinary use and swarm findings;
preserve the strict profile, and explicitly select review/delegation policies.

- [x] Design an optional profile with configurable review/delegation requirements
  and host-granted tools for open-ended objectives. Allow a more flexible swarm
  without silently changing the original bounded profile's behavior.
  [Profile design and implementation acceptance cases](team-presets.md#proposed-flexible-harness-profile).
- [x] Specify its tool authority, stopping conditions, budgets and evidence/reporting
  behavior before implementation. This is a design commitment, not a request to
  remove every boundary or give agents unrestricted host access.
  [Execution contract and implementation gates](execution-admission.md#proposed-execution-contract-for-flexible-tasks).
- [x] Implement the opt-in profile through the CLI and dashboard. The nine
  delegation/review combinations resolve consistently in both entry points.
  A live solo solver completed a deliverable with independent review. Local
  controls covered an unreviewed dashboard draft, retained negative findings,
  rejected and corrected artifacts, unsupported tool combinations and legacy presets.
  [Run instructions](team-presets.md#proposed-flexible-harness-profile).

## 9. AAWF as a reusable agent execution service

Added December 30, 2026. Build on the local v1 contract in section 6A.
Keep the CLI, dashboard, controller and verification boundaries intact.
Applications should be able to delegate a bounded task and retrieve a checked
deliverable without managing agent conversations themselves.

- [x] **9.1 — Scoped swarm configuration, December 30, 2026.** Add explicit
  host grants for dashboard swarm presets, team settings, exchange and
  completion modes, evidence routing, worker assignments and model aliases.
  Keep prices, credentials, review and ceilings host-controlled. Check
  retries and revalidate model grants on continuation. See the
  [caller guide](architecture.md#swarm-settings-for-scoped-callers) and
  [offline tests](../tests/test_caller_swarm.py). External providers were
  simulated for the HTTP lifecycle check.
- [x] **9.2 — Simplified Python SDK, December 30, 2026.** Submit individual
  goals and swarms, reconnect by run ID, wait for typed outcomes, pause,
  resume, cancel and export artifacts, reports and verified program ZIPs.
  [SDK guide](user-guide.md#simplified-python-sdk), [free demo](../examples/sdk_demo.py)
  and [HTTP tests](../tests/test_sdk.py). Checked a saved program export
  against the original seven files. No live provider calls were needed.
- [x] **9.3 — Headless local service, December 30, 2026.** Launch a scoped
  loopback service with `python -m aawf serve` or installed `aawf-serve`.
  Added private configuration, authenticated health checks, scripted and
  live modes, a directory lease and graceful shutdown. [Process tests](../tests/test_service.py)
  verified retry and restart, including pausing active work with a simulated
  provider and resuming the original run. [Setup guide](user-guide.md#headless-local-service).
- [x] **9.4 — MCP server, December 30, 2026.** Optional stdio adapter for
  scoped submission, status, pause, resume, cancellation and paged results,
  artifacts, reports and verified source. [Client setup](user-guide.md#connecting-an-mcp-client),
  [free example](../examples/mcp_demo.py) and [integration tests](../tests/test_mcp.py).
  The official Python client exercised a scripted run and simulated live
  controls. Legacy discovery also passed. No external assistant was configured.
  - [x] **December 30, 2026** — MCP resume accepts authorized cumulative
    limits on the existing run. Tested grant increases across service
    restart, rejected reductions and excess limits, and checked that a
    repeated command returns the same handle.
- [x] **9.5 — Reusable roles and team templates, December 30, 2026.**
  The host saves named worker briefs, ordered rosters, model aliases,
  review slots and team or swarm settings. Scoped HTTP, SDK and MCP clients
  can list and select them. [Setup and examples](user-guide.md#reusable-roles-and-team-templates).
  [Offline controls](../tests/test_team_templates.py) covered permissions,
  template changes, duplicate requests and retained assignments on resume.
  MCP exercised discovery and submission with a simulated provider.
- [x] **9.6 — Application notifications, December 30, 2026.**
  [Signed local callbacks](user-guide.md#application-callbacks) for settled
  service runs, with durable bounded retries and a [deduplicating receiver](../examples/callback_receiver.py).
  [Offline tests](../tests/test_callbacks.py) cover lost acknowledgments,
  restart, pause and resume, budget signals, failure and key changes.
- [x] **9.7 — Integration developer guide, December 30, 2026.**
  [Guide](integration-guide.md) and [offline checks](../tests/test_integration_guide.py)
  cover the same verified job across HTTP, Python and MCP, retry after restart,
  a budget pause, an excessive request and a duplicate continuation.
  Includes failure handling, live grant examples and callback reconciliation.
- [x] **9.8 — Independent application trial, December 30, 2026.**
  The [standalone dispatch desk](integration-guide.md#independent-dispatch-trial)
  recovered the original swarm after a budget pause and restart, matched two
  signed callbacks and fetched the reviewed result and report. The allocation
  passed separate arithmetic checks. No other project was connected.

## Additional future enhancements

Recorded December 30, 2026. These extend completed work. Existing optional
items retain their original scope and dates in sections 2 and 5.

- [ ] Validate isolated test adjudication on a real disputed expectation and
  a correct test that must survive a challenge. Scripted controls already pass.
- [ ] Extend bounded automatic verification recovery from adapters into
  routine dashboard and CLI programming workflows.
- [ ] Compare mixed-model role assignments for quality, latency and cost.
  Reusable agent personas are tracked once under 9.5.
- [ ] Test larger autonomous swarms for coordination overhead and useful output.
- [ ] Improve the learned scheduler against the heuristic on more held-out tasks.
- [ ] Retrieve relevant reviewed lessons automatically with provenance and
  caller isolation. Keep private histories separate.
- [ ] Expand sandbox language and dependency support with reproducible checks.
- [ ] Study peer challenge, correction and synthesis with matched evidence trials.
- [ ] Consolidate superseded TODOs and older roadmap summaries while preserving history.

Deferred options remain mutation testing (section 2), blinded human confidence
calibration (section 2) and remote multi-user hosting (section 5). The local
service in 9.3 does not require a remote deployment.

## Suggested sequence

Use **What comes next** at the top as the current priority sequence. First address
avoidable repair/context costs locally and complete the finite baseline. Then
implement independent configuration and useful small swarms, with practical tools,
models, usability and modularization proceeding where needed. Define integration
early and implement against stable semantics; advance scaling and learned policies
only when measurements support them. This replaces the previous ordering, which
is preserved verbatim in the linked historical snapshot.

The SQLite research quality gaps and all other unfinished work remain open.
The saved log-report repair now has formal final approval/completion and executable
acceptance evidence. The original two-worker integration's failed acceptance is
still preserved; this separate repair control does not retroactively approve it.
Select future trials for concrete questions and cost, rather
than repeatedly funding the same incomplete task without addressing its bottleneck.

Budget increases and new live batches remain explicit. Tests of a specific repair
do not establish that the entire roadmap is complete.

## Local evidence

- [x] **November 4, 2026 — Final evening combined trial assessed (not passed):**
  one approved [amount omitted]-capped run spent [amount omitted] over 54 calls, then paused at the
  lead's 30-turn limit. Both workers reported blockers; all seven schedules and
  eight structured baseline findings were invalid. Ten checks failed and no
  verifier was created. Both waits resumed; no model-protocol failures, unavailable
  tool/spawn requests, uncertain charges or overrun were recorded. Audit and
  accounting reconcile. The completed-submission gate was not reached because
  schedule validity failed first. No automatic continuation, rerun or increase.
  Next: free handoff-error and failed-repair controls, small model/prompt diagnostic
  design, and no-progress handling before another full swarm. Work stopped for
  the night; original checkpoint retained. S1 remains open.
  Readable assessment.

- [x] **November 4, 2026 — Candidate-check live trial assessed (incomplete):**
  one approved [amount omitted]-capped trial paused on token admission after 62 calls and
  [amount omitted]. Fifteen candidate checks returned four passes and eleven failures;
  invalid/incomplete targets were kept out of review. Worker 1 completed a valid
  schedule; the lead had a valid reviewed candidate, but Worker 2 remained
  unfinished and no accepted final or useful peer-incorporation chain was recorded.
  Independent inspection found a false worker-coverage approval: the lead's
  citations were Lead and Worker 2 findings, not both completed worker submissions.
  Zero uncertain charges/overrun; audit and accounting reconcile. No continuation
  or increase. S1 remains open. Next: offline completed-submission provenance,
  premature synthesis and unavailable-action controls, plus context efficiency.
  Readable assessment.

- [x] **November 4, 2026 — End-to-end swarm trial assessed (failed):** a fresh
  bounded trial created one lead, two workers and two verifiers. It stopped
  blocked at [amount omitted] of the approved [amount omitted] cap, after 37 model calls. No uncertain
  charges or budget overrun; audit and accounting reconcile. All four published
  plans were invalid, and no valid peer-use chain was established. The two review
  waits resumed after formal verdicts; all 11 typed publications parsed correctly.
  Incorrect shared findings, self-attribution, incomplete review targets and
  reviewer overreach remain substantive failures. The last revision was unreviewed
  and still violated a dependency. No automatic rerun or increase. S1 stays open.
  Readable assessment.
