# Bounded peer communication and visibility

Implemented November 3, 2026: `OrganizationV3` enables direct solver-to-solver
messages in fixed teams, retaining V2 lifetime role pools, solver concurrency,
budgets and independent verification. C2's communicating-population implementation
is complete; live swarm effectiveness is not established by these local tests.

The mediated and isolated policies support artifact-only teams and the private
source profile. The latter gives solvers separate text workspaces and optional
Docker unittest. Shared tools and custom context hooks are excluded from
restricted runs. [Use the CLI profile](#private-source-workspaces).

## Policy matrix

| Channel | `direct_peer` | `coordinator_mediated` | `isolated` |
| --- | --- | --- | --- |
| Solver messages/broadcasts | Any solver pair, including fixed-team siblings | Only lead-to-worker or worker-to-lead | No solver messages, including lead relays |
| Worker artifact reads | Shared published artifacts; private source snapshots require an explicit handoff | Own artifacts plus explicit artifact references handed off by the lead | Own artifacts only |
| Lead artifact reads | Shared published artifacts | Shared published artifacts | Own artifacts plus results of completed workers |
| Worker roster/summary access | Shared solver roster and summaries | Own row and lead metadata, with lead summary hidden | Own row only |
| Claims, review metadata and context recall | Visible records, with verifier restrictions | Filtered to authorized records; hidden IDs cannot be used as evidence/contradictions | Own records; lead aggregates after worker completion |
| Inherited context | Existing authorized solver forks | Fixed host assignments and public task inputs | Fixed host assignments and public task inputs |
| Tools | Shared tools or private source profile | Private source tools or artifact-only | Private source tools or artifact-only |

All agents retain the host's public objective, requirements and static task context.
The isolation policy concerns solver results, not hiding those shared inputs.
The host and human audit viewer can still inspect the entire run.

Independent verifiers cannot send/receive peer messages or browse other reviewers'
conclusions. Their artifact reads are limited to their own evidence, the assigned
candidate and its declared producer evidence. An artifact deliberately assigned
as the candidate remains inspectable even if it is itself a review document.
Unrelated global claims cannot be resolved through a verifier as a visibility
bypass. Existing final review, source inspection and host acceptance gates remain.

For a claim conflict, publish an artifact of type `claim_review` with content
`{"claim_ids": ["claim_...", "claim_..."]}`, declare the producer artifacts needed
as its evidence, and request verification normally. The host assembles snapshots
of the actual visible solver claims; a publisher cannot substitute claim text.
The assigned verifier can read and resolve only those scoped claims, using its
own published evidence. Prior reviewers' resolution fields are hidden. If a new
contradiction changes a scoped claim, publish a fresh scope before reviewing it.
Claim resolution does not replace the final artifact's formal verification.

## Message and work limits

V3 adds two immutable cumulative limits:

- `max_messages`: recipient deliveries over the entire run, including continuation.
- `max_message_bytes`: UTF-8 bytes of canonical stored message records, including
  IDs, route, type, priority and artifact references as well as text.

The default example allows 100 deliveries and 128,000 bytes. Existing 8,000-character
message and 100-entry recipient mailbox limits still apply. A broadcast counts
once for each recipient. Recipient permissions, mailboxes and both aggregate
limits are checked before any broadcast delivery, so a policy/limit rejection
does not partly send the broadcast. This is not a distributed transaction or a
guarantee against a model intentionally choosing to send the same message again.

Reading a message or emptying a mailbox does not refund its delivery. Continuation
reconstructs usage from audited records and preserves the policy and limits.
Agent turns, tokens, dollars, tools and the deadline independently bound work.
Message arrival never creates or restarts an agent, and stopped recipients reject
new deliveries. These limits prevent an endless exchange from acquiring new turns.
An active peer wait can wake on an incoming message or newly visible target
artifact as well as completion. Closed circular waits receive corrective guidance.
See [peer waits and stable labels](peer-waits-and-identity.md).
Artifact publication retains its existing size and turn limits; it is not charged
against the separate message-byte cap.

Program handoffs remain authoritative even if the message budget is exhausted.
The host records file ownership transfer and the handoff, and records a suppressed
notification instead of failing the completed worker merely because it cannot
send another message. The lead can inspect saved handoffs/status.

## Configuration and current entry points

```text
python -m aawf organization-check examples/organization-team-v3.json
```

This inspects settings without starting agents, using Docker or spending API credit.
For embedding, use the existing `Controller` with a host-selected provider/tools:

```python
from aawf import Features, OrganizationV3, Task

task = Task(
    "Build a two-module program with independent final review",
    features=Features(mode="fixed"),
    fixed_subtasks=("Parsing and tests", "Summaries and tests"),
    organization=OrganizationV3(
        population="fixed", workers=2, max_active_solvers=2,
        communication="direct_peer", max_messages=100, max_message_bytes=128000,
    ),
)
```

The dashboard's JSON request API accepts V3 direct-peer settings. Restricted policies
initially required the artifact-only embedding API. The November 4
[CLI/GUI presets](team-presets.md) add explicit artifacts-only execution for restricted
policies in both entry points. Direct peer mode requires `peer_messaging=True`; V3 requires
`shared_workspace=True`, then applies its own artifact visibility rules.

V1/V2 and omitted organization settings are not upgraded. Their fixed-mode peer
restriction and previous visibility rules remain unchanged. Continuing a saved run
cannot replace its organization or reset its communication allowance.

## Validation and limitations

- Full suite: **423 tests, 407 passed and 16 opt-in skips**.
- Sixteen new tests cover direct exchange, coordinator handoffs, isolated result
  aggregation, hidden-ID/evidence/claim bypass attempts, verifier isolation, tools
  admission, context/query/wait recall, broadcast limits, Unicode accounting,
  handoff completion with a full message budget, continuation, bounded reply loops,
  and independently resolving explicitly scoped claims without global claim access.
- One scripted end-to-end control uses a real peer message and artifact read:
  A publishes the value 7, B receives its reference directly and reads it to produce
  14, and an independent verifier checks the final candidate. One solver slot is
  enough to finish without a coordinator message relay.
- Program file ownership/handoff regressions also pass after introducing suppressed
  notifications. No generated program source or historical run was modified.

**API spending: [amount omitted].** The agents in these controls use deterministic scripted
providers. The arithmetic fixture demonstrates routing, incorporation and stopping;
it does not measure model-selected collaboration, quality gains or real swarm
behavior. A paid model trial remains separate and requires a chosen cap.

Restricted topology with programming/research tools still needs per-agent
workspace/source visibility and was rejected in the November implementation. C4 remained open for
that extension. The subsequent [V4 exploration implementation](intentional-exploration.md)
adds fixed same-problem strategies using these policies. C5 presets/UI followed on November 4.


## Private source workspaces

On December 2, 2026, the CLI added private UTF-8 source files and reference
documents. From a project directory, give each worker the same starting files.
Choose an output directory for the run. For example:

```powershell
python -m aawf run "Repair the parser and review its tests" --preset controlled_experiment --strategy decomposition --worker "Repair the parser" --worker "Investigate edge cases" --communication coordinator_mediated --private-source-file parser.py --private-source-file test_parser.py --private-tests --output ../parser-trial
```

Add `--preview` to inspect the configuration before starting. The named files
must already exist. Each agent can list, read, write and edit its own copy,
up to 32 KB per workspace. With Docker enabled, unittest runs on a disposable
copy, including only the files visible to that agent. Verifiers can read the
assigned snapshot version and run tests. Other seeded files retain their initial
versions unless individually included as evidence and inspected as artifacts.

A solver calls `snapshot_file` with a path, then sends the returned artifact ID.
Direct peers can send directly. Mediated workers pass the reference through the
lead. An isolated solver cannot send a message. The lead can collect its snapshot
after it completes. Recipients read the immutable content with `read_artifacts`
and choose whether to copy it into their own file. Sharing or later editing a
snapshot never patches another worker's workspace. The trace records reads,
messages and private edits for the operator. The original input files stay on disk.

The same mechanism supports offline research on supplied documents. Live web
retrieval and the shared program-delivery workflow have separate execution
profiles. The CLI private-file profile delivers selected artifacts in the run
report. The source ZIP belongs to the shared program-delivery workflow.
