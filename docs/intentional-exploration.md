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


## December 2, 2026 controlled packing decisions

Each solver receives the same seven items and capacity. It proposes a maximum
value. A lead synthesizes the available submissions and a separate host grader
enumerates every feasible subset. The grader does not expose the optimum to
the model. A missing final answer is a failed delivery. A missing worker answer
remains visible even when the final result passes.

Run `python -m examples.swarm_decisions routes` for the free protocol control.
The `equal-total` condition gives each team four model calls, assigning unused
turns to private rechecks. The `routes` condition gives each solver one initial
call, allows one reconsideration after communication and counts lead synthesis.
In the mediated condition the lead forwards the proposal verbatim. Direct and
mediated recipients receive the same values. These trials measure given routes;
they do not measure a model's spontaneous choice to collaborate.

In the live GPT-5.4/medium comparison, all sixteen final answers passed across
two repeats of each configuration. One isolated worker proposed 32 while its
peer proposed the correct 34. There was no observed acceptance advantage from
direct communication on this fixture. A setup attempt that accepted JSON
integers but discarded numeric text was stopped, accounted separately and
excluded from scoring. Exact integer text and JSON integers are now both tested.


### Reading the decision measurements

Run `python -m examples.swarm_decisions routes --report-only --output SAVED_DIRECTORY`
to rebuild the Markdown summary from the local assessment and charged-call log.
Each row reports successful final deliveries, realized membership, elapsed
seconds, routed messages, reported tokens and lead/total cost. Each trial
shows the initial votes, the recipient's post-message vote and the lead's result.
The separate host grader uses zero API calls. A changed vote records sequence;
access to a message does not establish that it caused a revision.

Wrong unanimity, retention of a correct minority, and loss of a correct
candidate when the group converges on a wrong answer are separate measures.
The negative and positive examples for these measures are synthetic controls.
Two successful repeats give a 95% Wilson interval of roughly 34% to 100% under
an independent-repeat assumption. Performance on other tasks is unmeasured.


### Population size on the packing fixture

Two repeats at each size (1, 2, 3, 5 and 8 initial solvers) produced ten
correct final answers. Each team also had one synthesis call. Solver decisions
in this comparison were issued sequentially. Across the two repeats the
eight-solver condition took about five times the model spend of the one-solver
condition, with the same final accuracy. This easy fixture provides no reason
to expand to 16 or 32.

Two additional runs used the ordinary AAWF controller with eight independently
scheduled live workers, a live lead synthesis and a two-active-solver limit.
All sixteen worker lifecycles completed. One worker proposed 32 in the first run;
both leads delivered 34. Each run passed the exhaustive host grader and its trace
integrity check. Routing and progress between decisions were scripted in this
control. Run the free equivalent with
`python -m examples.live_packing_team --output NEW_DIRECTORY`.


### Bounded adaptive recruitment

The comparison gives each solver the same independent task. The experimental
host policy always recruits two. It recruits another on a tie or missing majority
and stops at a strict majority of all attempts or five total solvers. Workers
retire when their investigation finishes. This policy uses votes available at
decision time; it has no access to the grader. It applies to this experiment only.

Both live adaptive repeats stopped at two and the two workers in each agreed on
the correct value. One lead delivered that result; the other exhausted its output
allowance during synthesis. Both fixed-two and both fixed-five runs delivered
correct final answers. Two fixed-five runs each contained a missing worker answer.
These observations do not establish that recruitment improves or harms quality.

Replay the saved isolated decisions through the controller with
`python -m examples.recruitment_replay SAVED_DIRECTORY --output NEW_DIRECTORY`.
All six replays matched actual membership and the final delivery outcomes, with
an intact trace. Scripted disagreement forced growth to five; a false consensus
stopped at two and the independent host grader rejected the result.


### December 2, 2026 lead-only recovery

The adaptive packing trial saved two correct worker answers and an incomplete
lead synthesis. The paid decision ledger contains the original role charges.
Its controller replay contains the completed worker identities, vote artifacts
and blocked lead checkpoint. The recovery runner verifies those sources agree,
copies the checkpoint and continues the same task ID with a single paid lead
decision. The original exhaustive packing grader checks the delivery.

The live continuation delivered 34. The audit showed zero additional worker
events, model tokens or charges. A wrong synthesis in the regression control
was rejected. Reusing the continuation destination prevents another paid call.

Use `python -m examples.recover_packing TRIAL REPLAY.sqlite --max-cost CAP` for
this fixture. To inspect an existing continuation, use the same command with
`--report-only` in place of the cap. It verifies the original event prefix and
worker accounts, then writes a Markdown summary and a readable trace. The
published candidate and acceptance status remain separate in the report.
