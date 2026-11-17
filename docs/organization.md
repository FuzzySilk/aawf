# Versioned team organization

**Current overview, November 17, 2026:** this document preserves the original V1
contract below; its restrictions are not a statement of all current capabilities.
V2 adds role pools/concurrency, V3 communication policies, V4 exploration, V5 a
final-review reserve, V6 investigation outcomes, V7 progress cards, V8 bounded lead
recovery and V9 simplified recovery. Choose supported configurations through
[CLI/GUI presets](team-presets.md). V6–V9 exploration is currently artifact-only;
saved organizations remain immutable across continuation.

Implemented November 3, 2026: roadmap **C1**, the configuration foundation for
teams and swarms. Organization is a host-owned contract, separate from model
selection, tools, permissions and resource budgets. Agents cannot change it.

Version 1 admits explicit settings equivalent to existing single, fixed-team
and adaptive execution. It also defines the vocabulary for future organizations,
but **rejects unsupported execution choices before a run starts**. It does not
enable new swarm communication, change scheduling or weaken verification.

**Version 2 follow-up:** [role capacity and solver concurrency](execution-admission.md)
are now enforced through `OrganizationV2`. It adds `coordinator_slots`,
`worker_slots` and `verifier_slots`, and enables `max_active_solvers`. V1's schema
and execution meaning remain unchanged. V2 retains legacy communication rules.

**Version 3 follow-up:** [bounded communication policies](communication-policies.md)
now enable direct-peer fixed teams and restricted artifact-only conditions, with
cumulative delivery and byte limits. V1/V2 retain their legacy communication rules.

## Version 1 fields

| Field | Values and meaning |
| --- | --- |
| `version` | Integer `1`. Unknown versions are rejected. |
| `strategy` | `direct`, `decomposition`, `independent_attempts`, `collaborative_exploration`. The latter two describe planned same-problem approaches and cannot execute yet. |
| `population` | `single`, `fixed`, `adaptive`. Fixed describes a requested population, not a maximum agent budget. |
| `workers` | `0` for single; a positive fixed worker count; `null` for adaptive selection. Excludes the lead/coordinator and independent verifiers. |
| `max_active_solvers` | Positive concurrent solver limit, including lead/workers/synthesizers and excluding verifiers. V1 requires `null` (legacy scheduling within hard budgets); V2 enforces positive limits. |
| `communication` | `legacy`, `isolated`, `coordinator_mediated`, `direct_peer`. V1 executes only `legacy`; V3+ provides the additional policies with visibility and capability restrictions. |
| `verification` | `required`, `optional`, `disabled`. Required needs independent final verification; optional permits it without requiring it; disabled prevents verifier creation. Must match the existing task's verification settings. Legacy single mode supports only disabled. |

All JSON fields are required; unknown keys, invalid types, booleans used as counts,
unknown enum values and inconsistent populations are rejected. Python's immutable
`Organization` constructor has explicit defaults for the existing adaptive profile.

`Budget.max_agents` remains the lifetime cap for **all** roles, including the lead
and every verifier. An explicit fixed contract needs enough slots for its workers,
lead and required final verifier, plus depth to create children. Extra repair
verifier capacity remains the host's responsibility. Explicit role pools and
scheduling enforcement are provided by V2; the V1 contract does not reserve new
role slots automatically.

## Inspect settings without spending

```text
python -m aawf organization-check examples/organization-team-v1.json
```

This prints the declared configuration and runtime limitations. It makes no model,
Docker or network calls. Exit `0` means its dimensions are supported; admission
still checks the actual task's assignments, legacy flags and budget. Exit `1`
means the schema is valid but some dimensions cannot execute yet. Invalid input
returns `2`. The command never starts a task or creates a run directory.

## Use through the Python API

```python
from aawf import Features, Organization, Task

task = Task(
    "Build and independently review a two-part program",
    features=Features(mode="fixed"),
    fixed_subtasks=("Implement parsing and focused tests", "Implement summaries and focused tests"),
    organization=Organization(population="fixed", workers=2),
)
# Pass task to the existing Controller with host-granted provider and tools.
```

There is one source of execution behavior: the current controller. During this
transition, an explicit contract must match `Features.mode`, fixed assignments,
`Features.verification` and `Task.require_verification`; conflicts are rejected
instead of choosing one silently. `Organization.from_dict(value)` parses JSON.

The dashboard's run-request API accepts an optional `organization` object. When
`mode` is omitted it derives that legacy mode from `population`; when supplied
it must agree. Existing dashboard verification defaults remain strict for teams
and disabled for single mode. The scripted demo rejects custom organizations.
The raw organization object remains an embedding/request API. C5's
[presets](team-presets.md) now expose supported choices in the GUI and `aawf run`.
Requests without an organization or preset retain legacy behavior.

## Compatibility and evidence

Omitted or null `Task.organization` preserves legacy interpretation. In particular:

- Fixed mode still uses explicit decomposed assignments and disallows peer messages.
- Adaptive peer messages still follow `Features.peer_messaging` and existing rules.
- Shared workspace, context forking, visibility and independent verifier isolation
  retain their existing feature and permission checks. `legacy` does not claim a
  fully isolated or direct-peer experimental condition.
- Historical checkpoints are not backfilled with a new organization or relabeled
  as swarm runs. Requirement hashes and prior review evidence remain unchanged.
- Explicit contracts are saved with the task, shown in readable reports and retained
  during continuation. Budgets may increase through the existing workflow, but the
  organization cannot be changed or removed mid-run. Start a new run to change it.

Eleven focused tests cover schema rejection, unsupported policies, capacity and
assignment conflicts, verification modes, JSON/checkpoint round trips, unchanged
requirement identity, dashboard requests, CLI inspection, readable reports and
actual continuation. Paired scripted runs in all three existing modes confirm
matching outcomes and agent counts; fixed peer restrictions remain intact.
No API calls are needed for this implementation or its validation.

Full regression suite: **393 tests, 377 passed and 16 opt-in skips**. The focused
suite also passes after extending its continuation test through an actual resumed
model step with a scripted provider. Docker/live API trials were not repeated for
this configuration-only change.

## Next

C2's [capacity and concurrency portion](execution-admission.md) is implemented.
C3's [fixed same-problem exploration](intentional-exploration.md) is implemented in V4; C4 enforces topology
across all result-bearing channels; C5 adds usable presets and GUI controls.
C2's communicating-population implementation is complete through V3.
C5's [CLI/GUI presets](team-presets.md) were implemented November 4, 2026.
C4's restricted shared-tool workspace visibility remains open. Broader languages, research tools, providers, recovery,
modularization and other earlier roadmap commitments are retained.
