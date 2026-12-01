# Role capacity and solver concurrency

Implemented November 3, 2026: the capacity and scheduling portion of roadmap C2.
`OrganizationV2` adds enforced lifetime role pools and solver-turn concurrency.
Version 1 and tasks without organization settings retain their previous behavior.
This is local implementation evidence, not a live swarm validation.

## Capacity is separate from population and concurrency

| Setting | Meaning |
| --- | --- |
| `workers` with `population="fixed"` | Exact requested worker population, with one fixed assignment per worker. |
| `coordinator_slots` | Lifetime lead/coordinator capacity. Currently exactly one is supported. |
| `worker_slots` | Lifetime worker/synthesizer capacity. Equals `workers` in fixed mode; bounds adaptive spawning in adaptive mode; zero in single mode. |
| `verifier_slots` | Lifetime independent reviewer capacity, including new reviewers after repair. Zero when verification is disabled; at least one when enabled. |
| `max_active_solvers` | Simultaneous solver turns: lead, workers and synthesizers. A turn includes model execution and the selected tool/action. Verifiers are outside this limit. `null` means legacy scheduling. |
| `Budget.max_agents` | Global lifetime ceiling including **all** roles. Must accommodate the sum of the role pools. |

Role slots are not recycled when an agent completes, fails or is cancelled.
Workers cannot borrow unused verifier capacity. Verifiers still share global
tokens, money, tools, deadline and agent limits; exclusion from solver concurrency
does not make them unbounded. Review planning now shows remaining role capacity
instead of treating every unused global slot as a possible reviewer or worker.

Fixed populations are created from host assignments without the adaptive spawn
benefit heuristic. Final completion requires every requested worker to have
executed at least one model turn and completed. Missing, cancelled or unexecuted
workers cannot be presented as a completed fixed-population experiment. This is
participation evidence, not proof that a worker's contribution was useful.

## Scheduling, cancellation and recovery

Solver slots are acquired **before** model usage is reserved or a model turn is
charged. Queued agents therefore consume no model turns or API charges merely
by waiting. Slots are held across the model call, action dispatch and tool work.
The lead also occupies a solver slot while doing its own work.

Explicit teammate `wait` actions and waits for in-flight budget reservations
release the slot, then reacquire it before proceeding. This lets a one-slot team
make progress while retaining current context and ordinary accounting. Errors,
recovery retries, cancellation and orderly shutdown release held slots. Task
deadlines and cancellation also apply to queued agents.

Clean continuation reconstructs empty scheduler queues from the saved roster;
permits are not persisted as active work. Role usage derives from all saved agents,
including completed agents, and an over-capacity roster is rejected. Original
organization settings remain immutable. Increasing ordinary budgets does not
increase the role pools; choose a new run to change the experiment's organization.
Existing crash/unknown-action recovery limitations still apply.

Readable reports show requested/created/completed worker counts and the recorded
peak concurrent solver turns. Audit events record slot wait/acquire/release.
Agent context includes current role counts and scheduling limits without exposing
other agents' content to independent verifiers.

## Configure without spending

```text
python -m aawf organization-check examples/organization-team-v2.json
```

The example requests two fixed workers, a lead, two lifetime reviewer slots and
two concurrent solver turns, fitting the default five-agent global ceiling.
It uses `communication="legacy"`; fixed workers still communicate through the lead.

```python
from aawf import Features, OrganizationV2, Task

task = Task(
    "Build and independently review a two-part program",
    features=Features(mode="fixed"),
    fixed_subtasks=("Parsing and focused tests", "Summaries and focused tests"),
    organization=OrganizationV2(
        population="fixed", workers=2, worker_slots=2,
        verifier_slots=2, max_active_solvers=1,
    ),
)
```

The dashboard's JSON request API accepts the complete version 2 object. New visual
presets and controls remain C5 work. `Organization.from_dict` dispatches by exact
version and rejects missing/unknown fields. V1 objects are not silently upgraded;
their previously unsupported concurrency choices still fail admission.

## Validation and remaining work

Fourteen focused tests cover schema/capacity rejection, version compatibility,
fixed-population completion, one-slot progress through independent review,
overlapping model/tool execution under limits of one and two, reserved reviewer
capacity, incomplete populations, queued cancellation, budget waits, provider
failure/recovery, clean continuation without replay, report labeling and roster
validation. Existing runtime and continuation regressions also pass.

Full regression suite: **407 tests, 391 passed and 16 opt-in skips**. The existing
Docker/live trials were not repeated; the new scheduling controls are exercised
with deterministic asynchronous providers/tools and audit/accounting assertions.

These checks use scripted providers and explicit tool doubles, with **zero API
calls**. They do not measure real-model scheduling efficiency or distributed
execution. Direct-peer communication and consistent artifact/context visibility
still require C4; same-problem exploration remains C3. C2's full communicating
population milestone was open at this stage. The subsequent
[V3 communication implementation](communication-policies.md) completes the direct-peer
integration with scripted validation. Live collaboration quality and restricted
shared-tool workspace visibility remain unproven or pending.

## Proposed execution contract for flexible tasks

This is the execution design for the [optional flexible harness profile](team-presets.md#proposed-flexible-harness-profile).
The following rules apply when implementing its first version.

**Authority.** At admission the host resolves the operator's requested tools against
its own registered capabilities, workspace scope, permission decisions and run budget.
Reject unsupported requests with the affected capability named. Save the resolved
grant. A child can receive a subset of its parent's grant. The verifier receives
independent inspection tools and its own evidence channel. A peer message, file,
web page or model response cannot confer a grant. Only host-approved inputs enter
the run workspace. API credentials stay with the provider. Keep the current
offline container boundary for executing generated programs.

**Budgets and stopping.** Require finite token, cost, wall-time, turn, tool and
lifetime-agent limits. Charge descendants cumulatively and reserve each external
call before dispatch. Apply any configured completion reserve to worker branches.
Check concurrency independently of lifetime capacity. Peer messages deliver
information to existing work; they cannot automatically create a new agent or
revive a completed worker. End a successful run when the lead submits an eligible
deliverable and required host checks and review have settled. A negative worker
result releases execution capacity and remains available to the lead. The lead
may change approach, recruit within remaining slots, or finish with a blocker.

| Boundary | Saved state and disposition |
| --- | --- |
| Budget admission fails | Save a resumable pause at a settled boundary, the limiting resource, remaining allowance and next reservation. Preserve previous charges and worker evidence. |
| User stops or cancels | Stop dispatching, settle or conservatively account for in-flight work, retain the last settled outputs and record the stop reason. |
| Tool permission or source evidence is missing | Record the unmet requirement. Permit another authorized approach within budget. If none succeeds, return the blocker and partial work. |
| Review rejects the deliverable | Retain the rejection against its artifact and source digest. Require repair and independent review before accepting that work, including a renamed copy. |
| Action outcome is unknown after interruption | Retain the original request identity, record uncertainty and reconcile before permitting a side-effecting retry. An unresolved outcome blocks replay. |

**Continuation.** The host may increase cumulative limits on explicit operator
authorization. Continue from the saved artifact versions, action receipts and
ledger. Prior review attaches to the exact reviewed version. Holding a fresh
budget or receiving another message does not reopen a concluded investigation
or approve a changed deliverable.

**Evidence and reporting.** Export the final deliverable and separately list useful
partial artifacts. For each contribution, retain author, version, evidence links
and the lead's stated use or rejection. Label that explanation as the lead's
account. Record observed exchanges independently. Show run status, selected
review policy, review requested/performed/outcome, host checks executed with
their target versions, unresolved issues, usage and uncertain charges in both
machine-readable and human-readable results. An unreviewed completion has
`verified=false`. A passed host check records the behavior it tested. Self-reported
confidence cannot turn it into an independent verdict.

Implementation gates include an optional-review draft with no verdict, a strict
run paused before review, a rejected draft resubmitted unchanged, an attempted
permission escalation through a message, and a negative worker result retained
through successful synthesis. Compare legacy preset outputs and continuation
against their saved policy versions before enabling the profile.
