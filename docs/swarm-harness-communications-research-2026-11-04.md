# Swarm harnesses, communication, and reliable progress

Research date: **November 4, 2026**

Status: research and recommendations, not an implemented design or an approved roadmap change. No paid AAWF model calls were made for this research. Sources describe public interfaces and published engineering experience, not undisclosed vendor internals. Documentation and repository `main` branches can change after this date.

## Main finding

The user's check-in idea has strong precedents. Agent frameworks provide lifecycle hooks and task records; distributed systems provide acknowledgements, leases, retry limits, and durable state. These mechanisms can make coordination less dependent on an LLM remembering the workflow. They do not guarantee that the LLM understands the problem or produces a correct answer.

For AAWF, the best next direction is a **host-owned work ledger with explicit progress and completion rules**, while preserving direct peer communication. This should extend the checks already built, not replace the harness or add a compulsory supervisory LLM.

Keep three questions separate:

1. **Liveness:** Is the request or worker still running?
2. **Progress:** Has useful work changed since the last check?
3. **Validity:** Does the submitted result satisfy its requirements?

A heartbeat answers the first question. New evidence or a changed candidate can help answer the second. Tests, deterministic checks, and independent review answer the third. None substitutes for the others.

## What other harnesses actually do

### OpenAI: explicit ownership and runtime operations

OpenAI's Agents SDK distinguishes handoffs, which transfer conversational ownership, from agents used as tools, where a manager retains responsibility for the final response. Its guidance favors narrow specialist contracts and adding specialists when the responsibility genuinely changes. [Orchestration and handoffs](https://developers.openai.com/api/docs/guides/agents/orchestration).

The published Agents API supplies harness operations to create, message, wait for, and interrupt subagents. Subagents have independent contexts and can run concurrently; the documentation recommends clear questions and expected outputs and warns that shared-file editing requires coordination. [Multi-agent guide](https://developers.openai.com/api/docs/guides/agents-api/multi-agent).

The public Codex documentation likewise describes orchestration that manages spawning, follow-up routing, waiting, and thread closure. These are runtime responsibilities around the model's reasoning. They are not evidence that every internal OpenAI system uses one architecture or has solved all coordination failures. [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents).

**AAWF implication:** distinguish the decision to delegate from the mechanics of ownership, waiting, and completion. Agents can choose strategies; the host should enforce the lifecycle of accepted assignments.

### Claude: direct peer communication plus a shared task list

Claude Code's experimental agent teams combine a lead, separate teammate contexts, a shared task list, and mailboxes. Teammates can communicate directly. Dependencies control task readiness, and file locks protect concurrent task claiming. Mailbox writes have explicit success/failure behavior. The documentation also acknowledges limitations, including task-status lag and incomplete restoration of in-process teammates. This is a useful precedent, not proof of flawless autonomous coordination. [Agent teams](https://code.claude.com/docs/en/agent-teams).

Claude's `TaskCompleted` hook can prevent a completion transition and return feedback. `TeammateIdle` provides another intervention point. This closely matches the proposed check-in mechanism: code can enforce an obligation even when the model says it is finished. Such hooks still need bounded recovery policies; repeatedly refusing completion is not itself a solution. [Hooks reference](https://code.claude.com/docs/en/hooks#taskcompleted).

Anthropic's long-running coding work uses a feature checklist, progress records, incremental work, and testing to support continuity across context windows. Its published approach still includes model-followed instructions, so those records should not be confused with an independently enforced acceptance oracle. [Long-running harnesses](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents).

Anthropic's Research system also emphasizes clear delegation, tool descriptions, outcome evaluation, and observing interactions across agents. Its engineering experience supports examining the whole workflow instead of attributing every failure to the model or to messaging. [Multi-agent research system](https://www.anthropic.com/research/multi-agent-research-system).

**AAWF implication:** peer conversation and a host-maintained task board are compatible. The board records obligations; conversation helps agents decide how to satisfy them.

### Pi: a controllable loop, not a built-in swarm solution

This report assumes “Pi” means the Pi coding agent associated with the former `badlogic/pi-mono` repository, which currently redirects to `earendil-works/pi`. Pi describes itself as a minimal extensible harness and explicitly omits built-in subagents and plan mode; extensions or external integration supply those features. [Pi README](https://github.com/earendil-works/pi/tree/main/packages/coding-agent).

Pi's agent core provides hooks before provider requests and after finalized turns. Its `finishTurn` hook can end a run or ensure another request, with continuation coalesced when tools or queued input already require that request. The documentation explicitly warns that unconditional continuation creates an endless loop. Steering and follow-up inputs have distinct scheduling behavior. [Agent core](https://github.com/earendil-works/pi/blob/main/packages/agent/README.md).

Pi's subprocess RPC uses JSONL records, request IDs, and separate session events. A successful prompt response means accepted or queued, not completed. Clients must correlate asynchronous responses by ID and keep reading output to avoid backpressure stalls. [RPC protocol](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/rpc.md).

**AAWF implication:** use explicit lifecycle events and queue semantics. A peer message should not automatically mean “restart the agent and generate another reply.”

## Lessons from queues and distributed systems

| Mechanism | What the source establishes | Proposed use in AAWF |
|---|---|---|
| Separate delivery and processing acknowledgements | RabbitMQ distinguishes publisher confirms from consumer acknowledgements; immediate requeueing can produce expensive redelivery loops. [RabbitMQ](https://www.rabbitmq.com/docs/confirms) | Track persisted, delivered, and handled separately. None proves understanding or correct incorporation. Bound retries. |
| Leases and visibility windows | SQS temporarily hides received messages, supports extending that window, and makes unfinished messages available again. Its standard queues still require duplicate-aware consumers. [SQS](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html) | For future remote workers, attach ownership to an expiring assignment rather than assuming a silent worker still owns it forever. |
| Heartbeats and progress checkpoints | Temporal distinguishes activity timeouts and permits heartbeat details to inform retries. A heartbeat timeout can trigger a configured retry. [Temporal](https://docs.temporal.io/encyclopedia/detecting-activity-failures) | Have the host track long operations. Save progress independently; do not spend model calls simply asking whether it is alive. |
| Idempotent requests | AWS describes caller-supplied request identifiers, atomic bookkeeping, and rejecting changed parameters under an existing identifier. [AWS Builders' Library](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/) | Retrying the same command should return its recorded outcome instead of performing its side effect twice. A genuinely new attempt gets a new identity. |
| Explicit task lifecycle | A2A separates interactions from tasks and gives terminal tasks immutable outcomes; a refinement becomes a related new task. [A2A lifecycle](https://a2a-protocol.org/latest/topics/life-of-a-task/) | Preserve attempt history instead of silently reopening or overwriting a failed attempt. A paused overall AAWF run can still resume through a new work attempt. |

These are patterns to borrow, not a recommendation to install all these systems. AAWF can initially implement its local ledger using its existing SQLite store. RabbitMQ, Temporal, or another external service becomes an infrastructure decision if workers move into separate processes or machines and need those operational guarantees.

For interoperability, A2A addresses communication between agents, while MCP primarily connects agents to tools and resources. Neither replaces AAWF's budgets, permissions, or result checks. Notably, A2A's current specification makes send-message idempotency optional, so adopting it would not automatically remove duplicate-message risks. [A2A and MCP](https://a2a-protocol.org/latest/topics/a2a-and-mcp/), [A2A operation semantics](https://a2a-protocol.org/latest/specification/#331-idempotency).

The following are our engineering recommendations, rather than claims that any vendor implements this exact combination:

- **Timeouts indicate suspicion.** A slow worker might still finish. If reassignment is allowed, use an attempt number that the host checks before accepting results or writes; a late old attempt cannot overwrite the current one.
- **Persist state and outgoing notifications together.** A transactional outbox can avoid recording a state change while losing its notification. Recipients deduplicate delivery IDs. External side effects still require their own idempotency or reconciliation.
- **Apply backpressure.** Limit outstanding work and messages, coalesce redundant notifications, and reserve model wake-ups for actionable changes. Ordinary acknowledgements should not demand acknowledgements in return.
- **Preserve uncertainty.** If an external operation may have succeeded before a connection failed, reconcile its status rather than blindly repeat it.
- **Treat redundancy selectively.** Durable copies protect records; independent checks improve confidence. Extra agents repeating the same misconception are not independent evidence and consume more budget.

## What AAWF already has

This recommendation builds on inspected local code:

| Existing capability | Relevant source | Remaining opportunity |
|---|---|---|
| Event-driven peer waits, closed-wait detection, separate verifier completion waits | `aawf/waiting.py` | Diagnose useful progress separately from wake-ups. |
| Direct-peer, coordinator-mediated, and isolated communication policies; cumulative message limits | `aawf/communication.py` | Give messages explicit intent and correlate them with work obligations. |
| Role admission, active-solver limits, reserved final-review capacity | `aawf/scheduling.py` | Associate execution with durable work-item ownership. |
| Recorded worker submissions and synthesis-readiness categories | `aawf/exploration.py` | Distinguish worker handoff obligations from final task acceptance more clearly. |
| SQLite records and an audit chain; settled checkpoint continuation | `aawf/store.py`, `aawf/continuation.py` | Extend persistence to work-item transitions; do not claim crash-safe replay of arbitrary interrupted tools. |
| Candidate checks and independent verification boundaries | `aawf/candidate_checks.py`, runtime policies | Preserve these while making failures actionable and recovery bounded. |

There is already substantial host control. The missing abstraction is a consistent record of **what work is owed, by whom, against which revision, and what can happen next**, beyond the overall agent status and scattered policy checks.

## Proposed check-in mechanism

Start with a small work-item record:

| Field | Purpose |
|---|---|
| Work-item ID, owner, assignment attempt | Identify the obligation and current authorized executor. |
| Requirement IDs and dependencies | Explain what must be supplied and what is genuinely awaited. |
| State and state version | Prevent stale transitions and make the GUI understandable. |
| Artifact IDs and content hashes | Bind checks and reviews to the actual submitted version. |
| Completed checks and remaining defects | Retain concrete evidence instead of relying on a prose status claim. |
| Last activity and last substantive progress | Distinguish a live request from repeated ineffective work. |
| Recovery allowance and next permitted actions | Bound correction loops within existing authority and budgets. |

A possible lifecycle is `ready -> working -> submitted -> checking -> accepted`, with explicit branches for `awaiting_dependency`, `repair_required`, and `paused`. A rejected candidate remains a recorded attempt. A worker can finish an authorized submission without certifying that the whole project is complete; invalid deliverables do not become successful merely because the worker stopped.

The host would refresh a compact progress card before each model turn and update it after actions, publications, and checks. For long tools, host activity tracking can run without new model calls. Agents may propose changed assignments or dependencies, but the host validates changes against scope, permissions, and budget. This is especially important where an agent proposes weakening its own requirements.

Example feedback, using illustrative values:

> Worker B, candidate revision 3 failed `dependency_order`: smoke starts at 11, but index finishes at 12. Your submission is not accepted. Repair the candidate and recheck it, or report that this bounded attempt could not satisfy the requirement. Final independent review belongs to the lead and is not a reason for you to wait here.

This is more actionable than a generic completion denial. Computing a violated constraint is appropriate host checking; silently supplying a hidden reference solution would undermine the experiment.

```mermaid
flowchart LR
    U[User goal and limits] --> H[Host work ledger and controller]
    H --> A[Worker A]
    H --> B[Worker B]
    A <-->|Peer findings and questions| B
    A --> R[Versioned artifacts]
    B --> R
    R --> C[Deterministic checks]
    C --> H
    H --> L[Lead synthesis]
    L --> V[Independent verification]
    V --> H
    H --> G[Progress view and final report]
```

Peer communication remains available. The host governs execution and acceptance; it does not need to choose every reasoning step or relay all peer discussion through the lead.

## Recovery should depend on the failure

| Observed condition | Proposed response |
|---|---|
| Temporary transport failure with safe retry semantics | Bounded retry with backoff; retain usage and uncertainty accounting. |
| Candidate fails a known rule | Return precise rule/field feedback and require a changed attempt. |
| Same invalid candidate or defect pattern repeats | Stop blind repetition; allow a bounded change of approach, then pause with evidence. |
| Required worker stopped with no accepted submission | Explain the dependency failure immediately; do not leave the lead polling an impossible wait. |
| Slow but active request | Show activity and apply operation-specific timeouts; do not immediately duplicate the work. |
| Permission denial or exhausted budget | Preserve work and pause; no automatic authority or budget increase. |
| Completion rejected | Return separate categories for missing artifact, wrong owner, unmet checks, and unresolved local obligation. |

Progress detection must remain modest. New artifact hashes do not prove useful progress, and exploratory work need not improve monotonically. Repetition is a signal for a bounded intervention, not evidence that a problem is impossible. A model-based supervisor could later help diagnose difficult cases, but it should run selectively and have no authority to approve its own diagnosis, relax checks, or extend budgets.

## Local evidence: what the latest AAWF failure does and does not show

The saved assessment in `runs/saved_trial` reports that both waits resumed and no closed wait cycle or model action-protocol failure was recorded. All seven schedules failed independent recalculation; agents repeated incorrect interpretations of touching dependency endpoints and invalid repairs. The lead eventually reached its turn limit after both workers stopped.

That evidence does **not** establish a network or timing deadlock. It points to at least two distinct problems:

1. **Reasoning/correction reliability:** candidates did not satisfy explicit constraints even after feedback.
2. **Workflow interpretation:** workers treated completion denials as a host-policy blocker, while the current denial combines multiple causes.

The saved trace does not identify every offending completion argument precisely enough to choose one definitive cause for each denial. We should preserve that uncertainty. The completed-submission gate was not reached, so this trial also does not prove its live effectiveness.

Context compaction, prompt burden, selected model settings, and feedback clarity remain hypotheses to test separately. A new queue or another agent would not by itself repair these reasoning errors.

## Recommended order of work

1. **Make current failures diagnosable offline.** Split completion rejection categories and retain safe structured evidence of the relevant arguments. Reproduce the saved handoff cases and repeated-invalid-candidate behavior. Preserve acceptance rules.
2. **Add the smallest useful progress ledger.** Start with existing assignments, artifact revisions, checks, and submissions. Expose what each worker owes and why it is waiting. Keep old checkpoints compatible through explicit versioning.
3. **Add bounded no-progress handling.** Detect stopped required dependencies and repeated ineffective attempts; checkpoint with an explanation. Do not silently restart agents or spend more.
4. **Test scheduling faults without model calls.** Exercise duplicate notifications, late results, cancellation, simultaneous claims, stale revisions, process interruption, and resume. Assert no duplicate side effects, accounting loss, false acceptance, or permission expansion.
5. **Isolate model correction ability before another full swarm.** With a separately approved small live cap, ask one worker to repair one concrete failed constraint. Compare simplified versus current context where necessary. A small trial is diagnostic, not a statistically reliable benchmark.
6. **Then run one bounded end-to-end swarm.** Require genuine worker submissions, meaningful peer handling, valid final artifacts, independent verification, and correct stop/resume behavior. Report cost per accepted result as well as failures.
7. **Add external protocol adapters when useful.** Pi RPC or A2A could connect independent agent processes later. An adapter must preserve AAWF's authorization, accounting, artifact provenance, and retry semantics. This is not a prerequisite for fixing today's local swarm.

The immediate recommendation is steps 1 and 2, with a narrow scope. This preserves AAWF as a flexible agent harness for programming, research, and swarm experiments while making basic coordination more dependable and less dependent on conversational memory.
