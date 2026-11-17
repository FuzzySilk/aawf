# v0.1 implementation decisions

The original spec is preserved unchanged. These clarifications govern this build.

1. **Use a lifetime agent cap.** The default five includes the lead and verifier.
   Releasing slots on completion would otherwise permit unbounded sequential
   spawning. Token/cost charges include descendants, with atomic in-flight
   reservations, so nesting cannot multiply the task budget.
2. **Keep controller decisions deterministic.** A model supplies estimates and
   action requests. The controller applies the heuristic, checks permissions, and
   owns accepted completion. No model-generated policy changes are interpreted.
3. **Treat verification as a record, not a Boolean assertion.** Verifier identity,
   immutable target ID, verdict, findings, confidence, and independent evidence
   are persisted. Producers cannot approve themselves. Failed/unresolved reports
   block the target; new versions receive new IDs.
4. **Use fresh verifier contexts.** Verifiers receive the candidate and task
   criteria without producer conversation history. They have only low-risk AUTO
   tools and do not receive peer messages. They may retrieve relevant evidence
   and shared claims to resolve contradictions.
5. **Make conflict handling conservative.** A disputed claim or two non-rejected
   contradictory claims blocks completion. Verifier resolution must cite independent
   evidence. Rejecting an unsupported position is explicit and auditable.
6. **Separate reported acceptance from executable acceptance.** A host callback can
   mechanically reject a final artifact. Otherwise the model and verifier assess
   natural-language criteria. This limitation is explicit in the README.
7. **Do not claim a filesystem wrapper is a sandbox.** There is no arbitrary shell
   tool. Text tools reject path escapes/links. Opt-in Python execution uses local
   Docker with no host mounts/network/credentials and bounded resources. Build
   completion binds actual test results and independent review to source hashes.
   Human approval callbacks belong to host code.
8. **Scope high-impact review to exact action arguments.** A reviewed proposal for
   one destination/action does not authorize another. The runtime also requires
   a host approval callback on each invocation; an agent cannot supply approval.
9. **Qualify log immutability.** SQLite appends and triggers protect the application
   API, hash chaining supports audit checks, and state/event writes are atomic.
   This is not tamper-proof storage against an administrator.
10. **Define the efficiency formula as ratios.** `(quality / baseline_quality) *
    (baseline_time / time) / (cost / baseline_cost)`. Undefined denominators stay
    null. Record raw measurements so this exploratory metric is replaceable.
11. **Keep fixture tests distinct from experiments.** The deterministic provider
    verifies runtime behavior without API access. Seven fixture families are small
    smoke workloads, not full implementations of the ambitious research/refactor
    benchmarks. A manifest/real-provider path supports actual paired experiments.
12. **Consolidate modules.** This v0.1 uses a small number of substantive modules
    instead of many single-class agent-role modules. Roles are objective/context
    and permission differences in the same runtime, matching the spec's avoidance
    of simulated organizational hierarchy.
13. **Keep the GUI outside the authority boundary.** A loopback-only HTTP service
    starts tasks on a dedicated controller event-loop thread. Read-only SQLite
    snapshots supply the live display. Browser inputs cannot install tools, supply
    credentials, grant permissions, bypass verification, or select filesystem
    paths. Host Stop cancels active agents and saves conservatively settled usage.
    Session tokens and Host/Origin checks guard browser requests; this is not
    authentication against another program running as the local user.

## Deliberately deferred

- Learned schedulers, semantic duplicate detection, distributed workers, and crash resume.
- General shell/multi-language execution, unrestricted package installation and
  general external side-effect integrations. Read-only web research is implemented;
  see the current scope below.
- Remote/multi-user hosting, GUI approval workflows and general file attachments.
  Selected Python source imports and clean task pause/continuation are implemented.
- Automatic natural-language acceptance proofs, calibrated confidence, source truth
  adjudication, human-rated quality, and evidence that any baseline wins.
- Full production-repository refactor/bug-fix benchmarks and genuinely independent
  model/method combinations; the provider interface allows these later.

The seven original success criteria remain hypotheses to evaluate, not outcomes
asserted by this implementation.

## Current scope clarification — November 17, 2026

The initial decisions above remain design rationale, not a complete feature list.
The local dashboard now supports start, observe, pause, clean continuation, selected
Python project imports, source/diff downloads and readable reports. Approved-host
web fetching, optional Brave Search and source-line research review are implemented.
Python sandbox dependencies use explicit host-prepared profiles; arbitrary package
installation remains unavailable.

Organization V1–V9 adds team presets, concurrency, direct-peer routing, declared
exploration, varied worker outcomes, progress cards and bounded lead recovery.
The newest exploration/recovery features remain artifact-only. Same-reviewer
continuation and small live synthesis trials have passed; general live recovery,
distributed operation and learned scheduling remain open.

The implementation has also split responsibilities into communication, scheduling,
context, investigation, ledger and recovery modules. Agents still use shared
execution machinery rather than separate role classes; further controller
decomposition remains on the roadmap. See [architecture](architecture.md),
[validation](validation.md) and the [current roadmap](ROADMAP.md).
