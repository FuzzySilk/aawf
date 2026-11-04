# AAWF roadmap and progress

Updated November 4, 2026. This consolidates the open work in the detailed TODO,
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

## What comes next

1. **Minimal reliable baseline achieved:** the saved repair completed independent
   review and host acceptance. A subsequent fresh two-worker trial passed strict
   contribution retention, independent behavior/README checks and both original
   worker suites separately executed by the lead and verifier. Cost $0.52724325
   under the approved $1 cap. Earlier failures remain recorded. Broader reliability,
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
   measured without changing canonical records or budget accounting. Next: bounded
   live validation of useful peer contributions and synthesis with these changes.
   Restricted programming/research workspace visibility and successful live swarm
   validation remain open.
   Legacy fixed-mode behavior remains unchanged (section 1A).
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
No feature is removed or declared obsolete by this document. New configuration,
integration and swarm milestones below are planned, not already implemented.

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
owner-approved $1 cumulative cap. Final usage was $0.732078 across 71 live calls;
the last continuation added three calls and $0.03570975. Independent final review,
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
  Cost $0.52724325 / 46 calls, no uncertain charges or overrun, no host source edits.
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
- [ ] Repeat varied realistic tasks that need useful worker contributions, integration,
  synthesis and independent verification. Measure actual completion and saved output,
  not just agent counts. Include direct-work, parallel-work and failed-review repair cases.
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
  acceptance pass. Cost $0.55286025 / 48 calls, no uncertain usage or overrun.
  [Outcome and evidence](log-report-team.md#fresh-trial-outcome--november-3-2026).
- [ ] Improve targeted repair after failed reviews: fix every substantive requirement,
  preserve working parts, and avoid needless rewrites, rejected actions and completion loops.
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
- [ ] Improve worker budget estimates and explain undersized child allocations.
  Reserve enough practical headroom for integration, tests, review and revisions.
- [ ] Improve planning for lifetime agent slots across workers and repeated reviews;
  monetary review headroom is currently advisory.
- [ ] Strengthen worker completion evidence: actual deliverables and meaningful tests,
  rather than plausible handoff claims or file existence alone.
  **Completed targeted step, November 3:** preserve and rerun eligible original
  worker suites against integrated source, with explicit independent decisions for
  invalid test expectations. Local failure/repair controls and one clean live team
  trial pass. Semantic test quality and broader coverage remain open; the earlier
  coverage-loss mutation remains recorded.
- [ ] Measure context reduction and reasoning settings across varied tasks, including
  the cost of additional reads. Demonstrate useful progress per dollar.
- [ ] Retest the corrected single-agent programming path with a real model; the
  instruction fix has automated coverage but the broader live comparison remains pending.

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
- [ ] **C4 — Communication policies across channels:** implement isolated,
  coordinator-mediated and direct-peer conditions with consistent message,
  broadcast, artifact and inherited-context visibility. Preserve shared public
  inputs while preventing solver-result leakage in isolated conditions.
  Bound communication volume and work lifetime; message arrival alone must not
  keep a swarm alive indefinitely. Preserve stopping, cancellation and resume.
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

- [ ] Expand independent acceptance cases for code, documentation, research and
  writing. Keep model approval distinct from host/human acceptance.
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
  Two live segments cost $0.2274465 total under a $0.50 cap. The success item above
  stays open. [Evidence and reproduction](host-acceptance.md#controlled-live-repair--october-30-2026).
- [x] **October 30, 2026 — Lead read memory implemented:** retain bounded exact
  already-read current source across the short history window and throughout edits,
  with per-agent provenance, stale-byte invalidation and verifier isolation.
  The final lifecycle-wide change is locally tested; its live effectiveness remains open.
- [x] **November 2, 2026 — Saved repair progressed with retained reads:** the lead
  added regression tests; a fresh verifier caught the stale README; the lead fixed
  it and published a changed manifest. Docker behavior and mutation checks pass.
  The next request exceeded remaining token/cost headroom, so the run paused at
  $0.4307175 cumulatively. Fresh final review/completion remain open; a $0.75 total
  cap was proposed for owner approval. [Evidence](host-acceptance.md#saved-repair-continuation--november-2-2026).
- [x] **November 3, 2026 — Approved continuation assessed:** repair notes accepted;
  a fresh verifier ran tests and published favorable evidence, but reservation
  headroom ran out before its formal verdict and final completion. Cumulative
  $0.69636825 under the approved $0.75 cap; no uncertain usage or overrun.
  All five saved tests, external behavior checks and regression mutation checks
  pass. End-to-end completion remains unchecked above.
  [Evidence](host-acceptance.md#approved-continuation--november-3-2026).
- [ ] Add host-owned acceptance profiles for other concrete programming contracts.
  Arbitrary uploaded checks, generic automatic check generation and a check editor
  are not implemented by the first Log report CLI profile.
- [ ] Catch stale README text, missing/weak regression tests, vacuous behavioral
  checks and invented secondary defects more reliably.
- [ ] Add adversarial persistence/error-path checks, including writes after a failed
  storage load, which an earlier generated to-do program's tests missed.
- [ ] **In progress:** Improve research citation precision and complete-question coverage on varied
  real tasks. Extend partial-support controls and measure both false approvals
  and false rejections; do not claim that read coverage proves truth.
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
- [ ] Validate explicit question details with a live model and independent acceptance;
  measure missed qualifications separately from citation support and report validity.
- [x] **October 28, 2026 — Required-details trial assessed:** both reviewers assessed
  all six parts and rejected WAL omissions, but incorrectly passed the frequent-write
  limitation. The run paused incomplete; successful end-to-end acceptance above
  remains open. [Observed limits](research-evidence.md#validation-status).
- [x] **October 28, 2026 — Avoidable invocation errors addressed offline:** source
  reads/finds advertise saved-ID syntax and explain fetch-before-read; nonreviewers
  are no longer offered generic verification submission. Host authority remains
  unchanged. Full offline suite: 344 tests, 14 opt-in skips.
  [Behavior and limits](research-evidence.md#avoiding-invalid-tool-calls).
- [ ] Measure whether the saved-ID and role-advertisement changes reduce live
  invocation errors; offline checks do not establish a live reliability improvement.
- [ ] Calibrate confidence against observed correctness and human assessment.

## 2A. Useful small swarms and controlled experiments — early parallel track

**Elevated November 3, 2026.** Start after a finite accepted execution baseline,
not after every item in section 2. Confirm or reuse suitable existing evidence
before paying for another baseline. Required evidence for meaningful performance
comparisons: completed repair/final acceptance, useful integrated contributions
from at least two workers on the current execution path, and an actual peer
exchange incorporated into a result. Implementing/validating peer exchange itself
belongs in this track and is not blocked by the comparison prerequisite.

- [ ] **S1 — Useful peer collaboration:** record a finding sent directly from one
  solver to another and trace its incorporation into saved work, a changed approach
  or a diagnostic test. Do not count greetings, message volume or self-reported
  usefulness alone as success. Preserve disagreement and evidence references.
- [ ] **S1 follow-up — Candidate checks and review readiness:** allow tasks to
  declare deliverable shape and bounded deterministic candidate checks, usable
  before spending reviewer capacity. Return violations of the submitted candidate,
  not reference answers. Preserve independent review, final acceptance and old
  configurations. Cover inapplicable action choices, premature review requests,
  reviewer overreach and self-attribution errors with free controls first.
  Candidate-check implementation is complete (dated milestone below). This broader
  item stays open for reviewer-overreach/attribution controls and live validation.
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
- [ ] **S2 — Reproducible experiment manifests:** record goal/inputs, work strategy,
  requested and realized population, topology, model/reasoning settings, tools,
  budgets, verification/synthesis policy and acceptance criteria. Preserve these
  settings on continuation and separate incomplete runs from completed experiments.
- [ ] **S3 — Actual population and concurrency accounting:** separately report
  reasoning workers, coordinators, synthesizers and verifiers; distinguish created,
  runnable/waiting, in-flight model/tool activity and lifetime counts. Measure
  overlap over time, not merely the total number of agent records.
- [ ] **S4 — Small controlled comparison:** begin with one-agent and two-agent
  same-problem cases, then introduce isolated, coordinator-mediated and peer
  communication conditions. Hold model, tools, inputs and external acceptance
  comparable; account for synthesis and review costs across all conditions.
  Declare equal-total-resource and equal-per-agent-resource experiments separately.
- [ ] **S5 — Representative task families:** curate reasoning problems, debugging
  with hidden causes, evidence-based research synthesis and component programming.
  Keep decomposition results distinct from same-problem exploration. Begin with
  tasks whose scoring is trustworthy; research-quality limitations stay visible.
- [ ] **S6 — Outcome and communication measurements:** measure accepted quality,
  completion/failure, wall time, tokens, dollars, coordination/review overhead,
  message volume, duplication and contribution provenance. Log message receipt
  and subsequent use; distinguish observed influence from causal claims supported
  by controlled comparisons. Track premature convergence and useful dissent.
- [ ] **S7 — Progressive small-population validation:** expand from 1 and 2 toward
  3, 5 and 8 reasoning agents with repeats and uncertainty reporting as resources
  permit. The full population/topology matrix is a target, not an automatic paid
  batch. Record marginal benefit and failures; do not presume more agents help.
- [ ] **S8 — Adaptive recruitment comparison:** after fixed populations are
  understood, compare adaptive spawning/retirement against controlled fixed sizes.
  Retain deterministic host authority; report realized membership and cost instead
  of attributing benefits to requested agent counts that were never reached.

Peer collaboration is a core practical harness capability as well as a research
variable. Swarm experiments share execution, tools, persistence and reporting with
ordinary tasks. A separate generalized cognitive laboratory is not required.

## 3. Broader useful tools and task types

- [ ] Validate optional Brave Search with a real configured key. URL reading already
  works without it; this is waiting on the owner's key, not an implementation blocker.
- [ ] Add curated Python package profiles when concrete tasks need them, retaining
  pinned environments, offline execution and review/export provenance.
- [ ] Support additional programming languages and suitable isolated build/test tools.
- [ ] Extend repository investigation and refactoring beyond selected local imports:
  controlled remote Git inputs and reviewable application of changes. Remote fetch
  and automatic patch application are not implemented.
- [ ] Validate richer research, coherent writing and knowledge-work workflows with
  appropriate deliverables and acceptance checks.
- [ ] Improve input management and support additional attachment types. Current
  selected source imports do not imply generic/binary attachment support.
- [ ] Add host-owned approval requests for restricted tools, bound to the exact
  action/data being approved, with a usable approval interface.

## 4. Model and provider flexibility

- [ ] Allow explicit per-role model/provider choices, including a different reviewer
  model when useful. Preserve provider-independent controller behavior and accounting.
- [ ] Broader built-in live provider coverage is a possible extension of that work;
  custom provider factories already exist. Specific additional adapters are not yet selected.

## 5. Recovery, GUI and day-to-day use

- [ ] Stabilize Windows local HTTP rejection tests/response handling: intermittent
  connection abort 10053 occurs on unauthorized POST requests, including on the
  unchanged published baseline. Preserve session/origin checks and bounded input
  handling; do not hide failures with automatic retries of side-effecting requests.

- [ ] Harden cleanup when Docker container creation finishes after a timeout.
- [ ] Recover from crashes with unknown action outcomes through reconciliation;
  never blindly replay side effects. Clean settled pause/continue already works.
- [ ] Improve replanning, agent relationships and explanations of failed/incomplete runs.
- [ ] Paginate/cache large histories and traces and improve their responsiveness.
- [ ] Improve installation, launcher convenience and testing on more operating systems.
- [ ] Remote multi-user hosting is a separate possible project requiring authentication
  and isolation. It is not part of the current local, one-active-run server commitment.

## 6. Architecture cleanup — owner-requested future work

- [ ] Separate execution/lifecycle, scheduling/admission, coordination and policies
  from the large runtime controller into cohesive modules.
- [ ] Define clearer scheduler and agent interfaces. Decide whether separate role
  classes add value; the original example folder tree is a reference, not a mandate.
- [ ] Preserve autonomy, provider independence, permissions, verifier isolation,
  budgets, audit records and continuation compatibility. Validate saved-run resumes.

## 6A. Stable integration interface — future callers can use AAWF

**Added November 3, 2026.** Define the boundary early alongside configuration;
implement it once core task/result semantics settle. The harness remains useful
on its own through the CLI and GUI. An integration interface does not imply
remote multi-user hosting or merge a caller's internal responsibilities into AAWF.

- [ ] **I1 — Versioned task/result contract:** specify goal, selected inputs,
  capabilities/permissions, resource limits, organization and acceptance policy;
  return explicit completion/paused/failed status, outputs, artifacts, review and
  acceptance evidence, usage and unresolved issues. Define compatibility rules.
- [ ] **I2 — External lifecycle controls:** support submission, status/events,
  pause/resume with cumulative limits, cancellation and artifact retrieval.
  Define request identity and retry semantics to avoid duplicate runs/side effects.
- [ ] **I3 — Authority and isolation:** callers cannot grant permissions or budgets
  beyond their host authorization. Keep credentials private, separate run workspaces
  and preserve verification boundaries, accounting and audit records across callers.
- [ ] **I4 — Integration validation:** exercise a small local caller through success,
  pause/continue, cancellation and failure, and demonstrate programmatic retrieval
  of reports/artifacts. Future MOSAIC/other callers use this contract only after
  their own design approval; no such integration is implemented or approved here.

## 7. Evaluation and advanced swarm research — supported by early experiments

The original evaluation commitments below remain open. Their small-swarm,
communication and baseline work begins in section 2A. Larger studies and learned
scheduling follow reliable measurements; they are not prerequisites for a useful
programming/research harness or direct peer collaboration.

- [ ] Build a substantial realistic coding/investigation/research task set with
  independent expected results and reproducible settings.
- [ ] Repeat single, fixed-team and adaptive runs under matched budgets, reporting
  failures, uncertainty, cost, time and useful worker output. Avoid large paid batches by default.
- [ ] Measure communication, context forking, duplicated work, review effectiveness
  and scaling rather than inferring benefits from successful demonstrations.
- [ ] Collect trustworthy examples of when delegation helps.
- [ ] Train/evaluate an optional learned scheduler against the current heuristic on
  held-out tasks. It remains advisory to deterministic host permissions and limits.
- [ ] Investigate semantic duplicate-work detection and distributed execution.

- [ ] **Advanced scale:** investigate 16 and 32 concurrent reasoning agents only
  after smaller configurations justify the expense. Measure routing/context
  bottlenecks, duplication, saturation and marginal benefit; extract scheduler or
  coordination modules as needed. Higher limits alone do not establish scaling.
- [ ] **Selective communication policies:** evaluate relevant-peer discovery,
  groups, targeted sharing and bounded cross-group synthesis after the basic peer
  mode. Compare against simpler policies before increasing orchestration complexity.

## 8. Flexible general-purpose profile — staged, additive expansion

The reusable harness is the project's current identity. This section retains the
owner's additional request for a more flexible execution profile, not a deferral
of all useful harness behavior. Stage it alongside ordinary use and swarm findings;
preserve the strict profile, and explicitly select review/delegation policies.

- [ ] Design an optional profile with configurable review/delegation requirements
  and host-granted tools for open-ended objectives. Allow a more flexible swarm
  without silently changing the original bounded profile's behavior.
- [ ] Specify its tool authority, stopping conditions, budgets and evidence/reporting
  behavior before implementation. This is a design commitment, not a request to
  remove every boundary or give agents unrestricted host access.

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
