# AAWF roadmap and progress

Updated November 3, 2026. This consolidates the open work in the detailed TODO,
reliability plan and owner-confirmed design commitments. It is an ordered backlog,
not a promise that every research idea must ship before the harness is useful.

The owner's priority is a useful agent harness: agents coordinate, communicate,
build things and finish problems economically. Single-versus-multi comparisons
remain secondary diagnostics. Research tasks should not displace practical worker
coordination indefinitely.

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

- [ ] Repeat varied realistic tasks that need useful worker contributions, integration,
  synthesis and independent verification. Measure actual completion and saved output,
  not just agent counts. Include direct-work, parallel-work and failed-review repair cases.
- [x] **October 28, 2026 — Two-worker coding trial assessed:** both workers supplied
  source/tests, passed focused suites and handed off files retained in the integrated
  CLI. Framework completion/model approval occurred, but independent acceptance
  caught an invalid-UTF-8 error-path defect. Broad success above stays open.
  [Task, evidence and limits](log-report-team.md#validation-outcome--october-28-2026).
- [ ] Improve targeted repair after failed reviews: fix every substantive requirement,
  preserve working parts, and avoid needless rewrites, rejected actions and completion loops.
- [ ] Improve repair-note submission using actual changed-file choices and evidence
  references; make reservation headroom visible before another paid continuation.
  The November 3 control spent four calls on rejected review/repair actions and
  paused before final verdict despite passing executable checks.
- [ ] Improve worker budget estimates and explain undersized child allocations.
  Reserve enough practical headroom for integration, tests, review and revisions.
- [ ] Improve planning for lifetime agent slots across workers and repeated reviews;
  monetary review headroom is currently advisory.
- [ ] Strengthen worker completion evidence: actual deliverables and meaningful tests,
  rather than plausible handoff claims or file existence alone.
- [ ] Measure context reduction and reasoning settings across varied tasks, including
  the cost of additional reads. Demonstrate useful progress per dollar.
- [ ] Retest the corrected single-agent programming path with a real model; the
  instruction fix has automated coverage but the broader live comparison remains pending.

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
- [ ] Validate one live model-driven repair following a host acceptance failure;
  the offline rejection/repair proof does not establish autonomous recovery.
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

## 7. Evaluation and original research goals — secondary to harness usefulness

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

## 8. Later: flexible general-purpose harness — owner-requested direction

- [ ] Design an optional profile with configurable review/delegation requirements
  and host-granted tools for open-ended objectives. Allow a more flexible swarm
  without silently changing the original bounded profile's behavior.
- [ ] Specify its tool authority, stopping conditions, budgets and evidence/reporting
  behavior before implementation. This is a design commitment, not a request to
  remove every boundary or give agents unrestricted host access.

## Suggested sequence

1. The bounded research trial is assessed: evidence selection worked in this trial,
   checklist coverage worked, but semantic completeness and repair still failed.
   Keep those quality items open; do not keep spending on the same SQLite task.
2. The fixed two-worker log-report trial established useful contributions but exposed
   another false approval. Host-owned completion checks are now implemented and
   validated offline. The controlled live repair made a correct source edit but
   stalled before tests/docs/review. The November 2 continuation added tests and
   corrected documentation after a real review rejection, but paused at its
   remaining budget boundary. The approved [amount omitted] continuation accepted repair notes
   and reached favorable review evidence, then paused before the formal verdict.
   Next, reduce repair-note errors and improve budget/context efficiency locally
   before another paid continuation of the saved candidate. Keep autonomous
   delegation and peer-to-peer coordination as separate unfinished validations.
3. Add per-role model selection or the next needed package/tool capability once
   the coordination path is repeatable enough to evaluate the change.
4. Improve recovery/usability and undertake the runtime refactor in bounded stages.
5. Explore the flexible harness profile; keep learned scheduling and large comparison
   studies later unless evidence makes them the most useful next step.

Budget increases and new live batches remain explicit. Tests of a specific repair
do not establish that the entire roadmap is complete.
