# Intentional same-problem exploration

Implemented November 3, 2026. `OrganizationV4` adds two explicit fixed-population
strategies. Every worker receives **the full task objective**, plus a host-declared
approach. This differs from decomposing the goal into separate subtasks.

| Strategy | Communication | Current execution scope |
| --- | --- | --- |
| `independent_attempts` | `isolated` only | Artifact-only embedding; no shared tools or custom context hooks |
| `collaborative_exploration` | `direct_peer` | Shared solver tools, including existing programming/research workflows |
| `collaborative_exploration` | `coordinator_mediated` | Artifact-only embedding; explicit lead artifact handoffs |

For example, two workers can investigate the same proposed design: one constructs
a solution while another seeks counterexamples and alternatives. They are solving
agents, not final verifiers. Under direct-peer communication they may exchange
findings without a lead relay. The independent final reviewer stays separate.

## Contract and execution

- Select at least two workers, with one distinct, nonempty approach per worker.
  Approaches are bounded text instructions, not measured diversity. Different
  wording cannot guarantee different reasoning or statistically independent answers.
- Fixed worker creation bypasses adaptive benefit scoring. Each worker has the
  same objective and an immutable approach index/text in its saved snapshot.
  Assignments and completed attempt submissions are audited.
- Workers publish their own result artifacts and submit those IDs through
  `complete_agent`. A bounded negative finding is valid; an unresolved blocker
  must not be represented as completed work. Missing, cancelled, blocked or
  unexecuted workers cannot count as a completed population.
- The lead waits for all attempts, inspects the alternatives and selects or
  combines them. The final artifact evidence graph must include **every submitted
  attempt artifact**, including rejected alternatives. A comparison artifact may
  provide the intermediate references.
- Typed program and research publications automatically attach the submitted
  attempt IDs, also labeled `exploration_inputs`. These are provenance references,
  not evidence that the lead read or properly compared the attempts. Explain the
  selection in the program summary, README or research deliverable as appropriate.
- The normal independent review and host acceptance gates still apply. Attaching
  references neither approves a candidate nor proves its correctness.
- All role pools, concurrency, dollar/token/tool/turn/deadline limits, message caps,
  permissions and file ownership remain enforced. No new worker spawn action or
  duplicate-work exemption is exposed to models. Ordinary adaptive delegation
  retains its existing duplicate checks.

Same-problem programming does **not** grant two workers permission to overwrite
the same file. Use distinct experimental files or investigation-only assignments,
then let the lead integrate. The current shared workspace is unsuitable for an
isolated programming comparison; that profile is rejected until workspace
isolation is implemented under C4.

## Configuration

Inspect the examples without starting agents or spending API credit:

```text
python -m aawf organization-check examples/organization-exploration-v4.json
python -m aawf organization-check examples/organization-independent-v4.json
```

Embedding task configuration:

```python
from aawf import Features, OrganizationV4, Task

task = Task(
    "Design a small log-reporting CLI and explain the chosen design",
    features=Features(mode="fixed"),
    organization=OrganizationV4(
        approaches=("Construct a minimal design", "Seek failure cases and alternatives"),
        max_active_solvers=2,
    ),
)
```

Pass this task to the existing `Controller` with the host-selected provider, store
and permitted tools. Do not provide `fixed_subtasks`: V4 uses the full objective
and its approaches. Optional `fixed_file_assignments` has one list per worker;
program mode still validates disjoint paths and ownership.

The November 4 [CLI/GUI presets](team-presets.md) expose collaborative V4 settings
and restricted experiments with explicit artifacts-only execution. The embedding
API remains available for host-selected configuration.

## Continuation, reports and compatibility

Clean continuation retains worker IDs, approaches, submitted artifacts, usage and
prior reviews. Completed workers are not restarted. Changing the strategy,
approaches or communication policy requires a new run. JSON serialization of
approach lists is normalized without changing the immutable contract. Restoration
rejects missing, duplicate or inconsistent saved worker assignments.

Readable reports list each declared approach and its submitted artifact IDs, or
state that no completed attempt was recorded. Existing per-agent details and the
final deliverable remain available. These labels do not retroactively turn old
decomposition runs into exploration experiments.

V1, V2, V3 and omitted organization settings keep their previous behavior. V4 is
for explicit fixed same-problem strategies; adaptive exploration and automatic
approach selection remain future work.

## Validation and remaining limits

Thirteen new local tests cover schema/admission, all three supported policies,
full-objective assignments, synthesis with a deliberately wrong alternative,
independent verification, missing attempt/coverage rejection, ordinary duplicate
prevention, file ownership, typed publication, report output and continuation.
Both a deliberate stop and a budget pause retain work without rerunning completed
workers. Test providers and execution events are deterministic controls; synthetic
token/cost entries exercise accounting and are not actual API spending.

**API spending for this implementation: [amount omitted].** No live model or Docker trial was
run. These tests establish the execution path and boundaries, not actual model
diversity, swarm effectiveness or reliable synthesis on arbitrary tasks. A capped
live trial remains separate work; usable presets followed on November 4.

Full regression suite: **436 tests: 420 passed, 16 opt-in skips**.
