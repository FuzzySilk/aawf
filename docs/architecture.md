# AAWF architecture and execution model

Runtime and local integration sections updated December 1, 2026. Dated experiment results
are linked from the [validation index](validation.md).

**AAWF means Adaptive Agentic Work Framework.** It coordinates model-driven agents
inside a deterministic Python host. Each agent has its own role, objective,
context, history and permitted tools. Agents normally use the same configured
model; they are separate agent states, not necessarily different models or servers.

The host owns execution authority. An LLM response proposes one action; it cannot
directly grant permissions, increase budgets, alter the acceptance criteria, or
mark the task complete without passing host checks.

## Runtime module boundaries

The controller in `aawf/runtime.py` owns task state and validates action
dispatch. `agent_execution.py` runs the shared agent loop and task lifecycle.
`scheduling.py` admits solver turns and reserves verifier capacity.
`peer_messages.py` handles mailbox delivery and broadcast through the routes
and quotas in `communication.py`. Common action validation and terminal
states live in `runtime_rules.py`. These modules operate on the same host
event loop and audit store.

An agent is an `Agent` record plus the shared `run_agent(controller, agent)`
loop. Role-specific permissions and verification checks apply at dispatch.
Keeping the role on the saved record lets a resumed worker or verifier use
the same entry point. The loop calls the host's `TurnScheduler.turn(agent)`
for execution and `suspended(agent)` for peer or budget waits. Both are
asynchronous context managers. Lifetime role admission and review capacity
remain separate operations on `ExecutionAdmission`. A provider supplies
`estimate` and `next`; it receives no scheduler handle.

## Local task and result contract v1

A trusted local caller can use the running dashboard on loopback. Send the
dashboard session token in `X-AAWF-Token` and send POST bodies as
`application/json`. The same-origin, size, validation and one-active-run
checks apply. Keep the token private. This interface assumes the caller has
the authority of the local dashboard user.

`POST /api/v1/runs` accepts an envelope with the integer `version` and a
`task` object. This minimal example starts the free scripted demo.

```json
{"version":1,"task":{"request_id":"local-demo-001","kind":"demo"}}
```

For live work use `kind: "live"`. The host interprets these task fields
through the same validator as a GUI submission.

| Field | Meaning |
| --- | --- |
| `request_id`, `objective` | Caller-generated identifier of 8–64 letters, digits, underscores or hyphens, and the goal text. Repeat the same payload and ID to retrieve the original run, including after a server restart. |
| `project_files`, `web_research` | Selected relative filenames mapped to text for a Python build, or controlled research settings including approved sources. Host paths and credentials belong to the host. |
| `reference_documents` | Object mapping up to four filenames to UTF-8 text, up to 16 KiB combined. Shared with every agent as source material. Supported suffixes are .md, .txt, .rst and .tsv. |
| `python_sandbox`, `python_profile`, `artifact_only` | Requested execution capabilities. The host checks supported configurations and tool permissions. |
| `budget` | Cumulative limits such as `max_agents`, `max_tokens`, `max_external_cost`, `max_wall_time` and `max_steps_per_agent`. Omitted values use the dashboard defaults. |
| `mode`, `fixed_subtasks`, `organization` | Select single, fixed or adaptive execution and optional versioned organization settings. Fixed-team settings must fit the agent allowance. |
| `acceptance`, `required_files`, `acceptance_profile` | Written success criteria, required Python project outputs and an optional host-owned acceptance profile. The host binds the selected profile. |

HTTP 202 returns `{"version":1,"run_id":"…"}`. Use that run ID in
`GET /api/v1/runs/{run_id}/result`. Unknown runs return 404. An active run
or one without an intact, settled result returns 409. A settled response
returns HTTP 200 with these fields:

| Field | Meaning |
| --- | --- |
| `version`, `run_id`, `task_id`, `status` | Envelope version, dashboard handle, persistent task identity, and one of `completed`, `paused`, `blocked`, `cancelled`, `failed` or `partial`. |
| `output`, `open_questions` | The saved summary and artifact records, plus unresolved work. A paused or failed result may contain useful partial artifacts. |
| `verified`, `reviews`, `evidence` | The saved final verification flag, independent review records and evidence IDs. |
| `host_acceptance`, `result_event_id` | Recorded host checks with event IDs, in trace order, and the audited result event. Match source and contract identifiers when interpreting earlier attempts. An empty list means no such check was recorded. |
| `usage`, `elapsed_seconds`, `agents_used` | Cumulative accounting including uncertain calls, recorded elapsed run time and lifetime agent count. |

Clients should ignore unfamiliar response fields and reject unsupported
envelope versions. Removing a field or changing its meaning requires a new
major contract version. Nested organization settings retain their own version.
The legacy GUI routes, checkpoint format and `result.json` retain their
existing shapes.

### Durable lifecycle controls

The host commits the request fingerprint and run handle before scheduling
work. Object key order is immaterial. A changed payload or operation using
the same key returns 409. Receipts live alongside the run directories in
`dashboard-requests.sqlite`; back up the entire runs directory. Historical
submissions made before receipts were introduced have no recoverable request key.
The GUI retains the key and SHA-256 fingerprint of an unacknowledged start or
resume in browser storage. Retrying the same form after a reload reuses that
key. The receipt contains no goal text, attachment contents or API credential.

An exact retry can launch the originally reserved handle if the process died
before creating its workspace. Once the workspace exists, a retry only returns
the handle. A settled run recovers its recorded status. An unclean trace shows
`interrupted` for inspection. An explicit continuation requires a clean
checkpoint and preserves cumulative usage. A SQLite execution lease prevents
two dashboard processes from executing concurrently in the same runs root.

#### File-write recovery

Private source workspaces store each agent's versions in SQLite. For an interrupted
built-in write or edit, a dashboard restart compares the authenticated call,
the agent's previous file version and the committed private record. If the call
never committed, recovery applies that exact authorized mutation and saves its
receipt in one transaction. A committed change is acknowledged without repeating
the tool charge. A conflicting record or invalid checkpoint keeps the run
interrupted. When another worker has an outstanding model call, its reservation stays in
place until the operator settles that exact request. A lost lead response
with no unfinished peers can also be settled, without any file operation.
Use the provider's reported usage when available, or account the full
reservation as uncertain. Settlement leaves the task paused. Continue starts
the next turn on the same run. When the host cannot verify the outcome of an
external tool, the dashboard keeps the run interrupted for inspection.


For a worker or a lead with unfinished peers, the host can inspect a file
call at the end of the trace and record a `FILE_EFFECT_OBSERVED` event linked
to the original actor and invocation. The observation describes the bytes
at inspection time. The run stays interrupted. Pending model calls remain
reserved under their original agent IDs and request events. The local status
API exposes these as `pending_requests`; startup makes no new model calls.

For new runs with an authenticated concurrent checkpoint and a single pending
model call, the dashboard offers **Settle pending call**. Use provider-reported
total tokens and cost with a usage reference, or explicitly charge the entire
reservation as uncertain. A lost response supplies no executable model action.
The ledger charge and paused checkpoint commit together. Identical retries
return the existing settlement. A conflicting amount is rejected. Continue
rechecks the observed file and preserves task and agent IDs. An identical edit
requested on the editor's first resumed turn is acknowledged from its checked
bytes. Additional unresolved tools, changed bytes, missing historical state,
or a recorded budget overrun prevent continuation.

For a dashboard lead using the built-in `write_file` or `edit_file` with no unfinished peers,
AAWF records the original and intended file fingerprints and binds its
continuation state to the audited call. On restart the host acquires the
execution lease, verifies the audit chain and compares the actual workspace
file with that evidence. Missing and empty files are distinct.

| Observation on restart | What happens |
| --- | --- |
| Intended bytes present | The run pauses with evidence that the desired file exists. The lead can move on. |
| Original bytes or original absence, with no recorded completion | The run pauses. On Continue, the lead can inspect the file and choose a fresh, accounted write. |
| Conflicting bytes, unsafe path, or unverifiable evidence | The run stays interrupted and the file is preserved. |

Inspection writes a checkpoint and leaves the workspace untouched. A second
restart reuses the checkpoint. Continue rechecks the observed file under the
execution lease before authorizing another turn. The lead sees the observation on its next turn.
The tool call, model usage and turns already spent carry forward. A matching
file establishes its observed contents, not which process wrote them. Old traces
without this evidence, concurrent unresolved actions, and other tools still
require separate investigation.

| Method and suffix under `/api/v1/runs/{run_id}/` | Use |
| --- | --- |
| GET `status` | State, task ID, continuation availability and usage. |
| GET `events?limit=50` | Chronological events in a bounded page. Pass `older_before` as `before` for the preceding page. |
| POST `pause` or `cancel` | Send `{"request_id":"unique-command-id"}`. A 202 acknowledges the command; poll status for settlement. |
| POST `resume` | Send a fresh request ID and optionally a `budget` of cumulative limits, plus a continuation `note`. Retrying the accepted command returns the same handle. |
| GET `artifacts/{artifact_id}` | Retrieve an exact published artifact from the settled run's verified trace. |
| GET `report.md` or `report.html` | Download the human-readable report. |
| GET `project.zip` | Download the verified program from a completed run with file access. Requires one final program in the evidence and an exact match between the audited manifest and the source bytes used to build the ZIP. Unavailable or changed projects return 409. |

The [simplified Python SDK](user-guide.md#simplified-python-sdk) wraps these
operations using the existing loopback client. The dashboard's unversioned
workspace download remains separate and can include unfinished work.

### Named team requests

On a scoped service, authenticated `GET /api/v1/teams` returns version 1 and
a list of team previews. POST a normal v1 run with `task.template` set to a
listed name. The host expands its local [teams.json](user-guide.md#reusable-roles-and-team-templates)
before request fingerprinting. The expanded roster, briefs and resolved
routes pass through normal request validation and checkpointing. A resume
uses that saved task and rechecks current grants. The API exposes no library
write operation.

### Standalone service

[Headless configuration and operation](user-guide.md#headless-local-service)
reuse the scoped listener and SDK. Authenticated `GET /api/v1/health` returns
`version`, `ready`, `busy`, `mode` and `instance`. Local shutdown uses a
per-instance marker in the private service directory. The HTTP caller has
no shutdown endpoint. A separate directory lease excludes a second process
even if the configured port changes.

### Application callback contract

The [service](user-guide.md#application-callbacks) can send an HTTP POST to
`127.0.0.1:<port>/aawf/events`. Only the host configures the port. The sender
uses a direct connection without proxies or redirects. It sends no caller
credential, goal, artifact content, agent conversation or error text.

The version 1 JSON body carries `version`, `event_id`, `run_id`, `event_type`
(`run.` plus `status`), `status`, `verified`, `budget_pause`, `result_event_id`
and cumulative `usage` (total_tokens, external_cost, uncertain_calls). Missing
settlement evidence can produce an interrupted or failed notice with null
usage and result ID. A budget flag marks a pause with a lead or wall-time
budget event since the launch. Always check current state before acting.
Retries can arrive after a later outcome for the same run.

Verify `X-AAWF-Signature` as lowercase hexadecimal HMAC-SHA256 using the
trimmed ASCII callback key. Sign the ASCII Unix seconds in `X-AAWF-Timestamp`,
a literal period and the exact request body bytes. The reference receiver
checks a five-minute window and compares signatures in constant time.
Use `aawf.callbacks.verify_callback(key_bytes, raw_body, headers)` and store
the signed event ID under a unique constraint before returning 2xx.

The launch receipt transaction creates one waiting entry in the caller's
SQLite journal. Resume creates another entry with the prior trace head as a
boundary. The background sender checks the trace chain through the result,
freezes the payload and reserves each attempt before transmission. Restart
preserves the body, ID and attempt count. Changing port or key isolates old
entries. Enabling delivery does not replay earlier runs.

Any 2xx acknowledges delivery. Connection errors, socket timeouts (two seconds)
and all other responses consume an attempt. Attempt starts are spaced by at
least 1, 2, 4, 8 and 16 seconds as applicable. An interrupted last attempt can
appear exhausted even if the receiver saved it. The service never resubmits
a job on delivery failure. Use the run API to reconcile missing events.

### Scoped local callers

A host can open a dedicated loopback listener per caller with
`aawf.caller_host.caller_server`. Choose a stable caller name, a persistent
private runs root, and a private token generated with `secrets.token_urlsafe(32)`.
Give the caller its listener address and token. Only versioned run routes are
available. Each name selects a separate directory for receipts, traces and
workspaces. The caller cannot choose this directory in a request.

```python
from aawf import Budget
from aawf.caller_host import CallerGrant, caller_server

grant = CallerGrant(Budget(max_external_cost=0.50), max_runs=3)
with caller_server("caller-data", "report-writer", private_token, grant, port=8766) as server:
    server.serve_forever()
```

This grant permits three lifetime runs, each capped at the specified budget.
The default capability is artifacts only. The host can grant file tools with
`allow_files=True` and offline Python with both `allow_files=True` and
`allow_python=True`. Scoped requests require independent verification and
cannot select provider prices, inject callbacks, enable web access or raise
the grant on continuation. The host owns API credentials. This isolation
applies to HTTP callers; host filesystem access remains an OS responsibility.

Use `aawf.local_client.LocalClient(port, token)` to submit goals, check status,
pause, resume, cancel and retrieve results, Markdown reports and artifacts.
Generate each request key before sending it and save it with the submission.
`python -m examples.local_lifecycle` exercises the client against a disposable
local host with scripted model responses and no paid API calls.

### Swarm settings for scoped callers

The host opts in with `allow_swarm=True`. Existing grants retain their
previous behavior. For example, a host can offer a local worker and a named
OpenAI lead using settings it already validated. Replace the example Ollama
model with an installed model. The host supplies actual OpenAI pricing per
million tokens and credentials through its normal configuration.

```python
from aawf import Budget
from aawf.caller_host import CallerGrant, caller_server

def serve(private_token, openai_model, input_price, output_price):
    grant = CallerGrant(
        Budget(max_agents=6, max_external_cost=1.00), allow_swarm=True,
        worker_catalog={"local": {"provider": "ollama", "model": "qwen2.5:7b"}},
        role_catalog={"lead": {"primary": {
            "model": openai_model, "input_price": input_price,
            "output_price": output_price, "reasoning_effort": "medium",
        }}},
    )
    with caller_server("caller-data", "planner", private_token, grant, port=8766) as server:
        server.serve_forever()
```

Use a model that supports the configured effort. Share the token privately
with the local client. This example starts a **paid** task when called. Save
the request ID before submission and reuse it only for an identical retry.

```python
from aawf.local_client import LocalClient

def plan_release(private_token, request_id):
    client = LocalClient(8766, private_token)
    return client.submit({
        "request_id": request_id,
        "objective": "Draft a release plan with rollback triggers and a rehearsal.",
        "acceptance": ["Name the rollback owner and give a measurable stop condition."],
        "preset": "collaborative_swarm",
        "team": {"approaches": ["Operator workflow", "Failure cases", "Rollback drill"]},
        "swarm_exchange": "autonomous", "swarm_completion": "accounted",
        "worker_models": {"2": "local"}, "role_models": {"lead": "primary"},
    })
```

Worker numbers are one-based strings. The worker catalog supports OpenAI,
Anthropic, xAI, Groq and Ollama. Remote entries require host-supplied model
IDs and prices. Role choices are OpenAI routes scoped separately to lead,
worker, synthesizer or verifier. Omitted choices inherit the host defaults.
A numbered worker override takes precedence over the worker role. Each
approved remote route can receive task data, so grant only appropriate routes.
On resume, the saved routes must still match the grant or the current default
for that role. A changed price requires attention before continuation.

Scoped callers may use `collaborative_swarm`, `coordinated_team` or
`controlled_experiment` with the dashboard's team validation. Independent
review stays required. Scheduled exchange uses strict completion. Accounted
completion requires an eligible autonomous swarm. Evidence packets, relay,
review access and completion reserves follow the dashboard rules. File
assignments and Python briefs still require their underlying permissions.
Granting swarm configuration alone enables neither file tools nor Python.
A caller with file access can narrow a run with `artifact_only=True`.
Raw provider settings, keys, arbitrary organization declarations, web access
and verification overrides remain outside this interface.

## From goal to deliverable

```mermaid
flowchart TB
    Goal["Goal + success criteria + limits"] --> Mode{"Execution mode"}
    Mode -->|"Adaptive"| Lead["Lead plans and integrates"]
    Mode -->|"Fixed team"| Fixed["Host creates lead and assigned workers"]
    Mode -->|"Swarm / exploration preset"| Explore["Host creates workers with declared approaches"]
    Explore --> Lead
    Explore --> Workers
    Fixed --> Lead
    Mode -->|"Single-agent baseline"| Single["One agent<br/>Independent review disabled"]

    Lead -->|"Optional spawn proposal"| Spawn{"Host checks benefit,<br/>permissions, depth and available slots"}
    Spawn -->|"Admitted"| Workers["Workers investigate and publish contributions"]
    Spawn -->|"Denied: revise plan or work directly"| Lead
    Fixed --> Workers
    Workers -->|"Messages and artifact handoffs through host"| Lead
    Workers <-->|"Peer messages when policy permits"| Peers["Other workers"]
    Lead --> Draft["Candidate deliverable"]
    Single --> Solo["Candidate + applicable host acceptance"]
    Solo --> Done["Accepted result and saved deliverables"]

    Draft --> Prereq{"Host review prerequisites"}
    Prereq -->|"Missing evidence or files"| Lead
    Prereq -->|"Ready"| Reviewer["Fresh independent verifier<br/>Inspect candidate; gather evidence"]
    Reviewer --> Checklist["Assess every requirement<br/>Passed / failed / unverified"]
    Checklist --> Gate{"Host validates review and completion"}
    Gate -->|"Failed, unverified or inconsistent"| Repair["Lead addresses findings<br/>New revision and fresh review"]
    Repair --> Draft
    Gate -->|"All required checks satisfied"| Done
```

The spawn branch applies to adaptive mode. Fixed decomposition starts with supplied
worker assignments; fixed exploration uses different approaches to the same goal.
Neither automatically adds or replaces workers. Lifetime
agent slots include the lead, every worker and every fresh verifier, including
agents that have already finished. A repair may need another verifier slot.

In adaptive mode the lead decides whether delegation would help and proposes
subtasks. The host applies the configured heuristic admission gate and limits.
The optional spawn adviser estimates incremental utility. The host still checks the spawn score and all admission limits.

The diagram shows the intended repair path, not a guarantee of eventual success.
An agent can report a blocker, stall, or exhaust its allowance before completion.

Python program repairs now have a persistent checklist: the lead records changes
and evidence for every failed/unverified requirement before another review is
admitted. The host protects the final free agent slot from worker spawning when
verification is required. Notes remain producer claims; fresh verifiers do not
receive the repair checklist or earlier review conclusions through these fields.
See [repair coordination](repair-coordination.md) for the exact scope and limits.

## One agent turn

```mermaid
flowchart TB
    Context["Build role-specific context<br/>Goal, history, messages, artifacts, host feedback"]
    Context --> Reserve{"Reserve estimated token and cost allowance"}
    Reserve -->|"Temporarily held by other calls"| Wait["Wait for reservations to settle"]
    Wait --> Context
    Reserve -->|"Allowance exhausted"| Limit["Budget boundary<br/>Stop affected work; pause run when applicable"]
    Reserve -->|"Admitted"| API["Ask provider for one action"]
    API --> Account["Account for reported usage<br/>Conservatively charge uncertain calls"]
    Account --> Parse{"Valid action envelope?"}
    Parse -->|"No"| Retry{"Recoverable and retry allowance remains?"}
    Retry -->|"Yes: next attempt also costs budget"| Context
    Retry -->|"No"| Failure["Record failure or stop condition"]
    Parse -->|"Yes"| Policy{"Host validates action and permissions"}
    Policy -->|"Rejected: return actionable feedback"| Context
    Policy -->|"Allowed"| Execute["Dispatch action<br/>Tool, message, artifact, delegation or review"]
    Execute --> Save["Record outcome in audit / state<br/>Supply actual result to the agent"]
    Save --> Next{"Agent or task finished?"}
    Next -->|"No"| Context
    Next -->|"Yes"| Result["Save result and settled checkpoint"]
```

Agents run as asynchronous tasks in one Python controller. They can have model
requests in flight at the same time, subject to shared reservations and limits.
Docker executions are serialized within a task. Messages are queued for a later
agent turn; sending a message does not create an unlimited autonomous chat loop.
Every new action still goes through the controller and consumes applicable limits.

## Roles and communication

| Component | Responsibility | Boundary |
|---|---|---|
| Lead | Plan, delegate when useful, integrate work, repair findings, request final completion | Cannot bypass the host's acceptance or permission checks |
| Worker | Investigate an assigned subtask or approach and publish a factual account | Cannot acquire tools its parent does not have; opt-in investigation outcomes allow partial or unsuccessful findings |
| Verifier | Inspect the candidate, execute available checks, publish independent evidence and a requirement checklist | No persuasive peer messages, previous reviewers' conclusions, or source-editing tools |
| Controller | Schedule turns, route messages, reserve/account usage, dispatch actions and enforce acceptance | Host code, not model-controlled policy |
| Provider | Translate each agent context into a validated action proposal | Cannot execute a tool by itself |

Legacy adaptive mode permits worker-to-worker messaging when enabled; legacy fixed
mode limits messages to parent/child relationships. Explicit V3+ organization
policies also support direct-peer fixed teams and restricted communication.
Collaborative Swarm selects direct peer exchange. Isolated and coordinator-mediated
experimental visibility currently require artifacts-only execution. These are
logical communications mediated by the host, not network connections between LLMs.
See [communication policies](communication-policies.md) and [team presets](team-presets.md).

Versioned organization settings add role capacity/concurrency (V2), communication
policies (V3), declared exploration (V4), a final-review reserve (V5), varied
investigation outcomes (V6), host progress cards (V7), bounded lead recovery (V8)
and simplified recovery actions (V9). Existing runs retain their saved version.
The V6–V9 exploration features currently require artifacts-only execution.

Host progress cards track obligations, wait dependencies, saved evidence and
accounted outcomes. With recovery enabled, the lead can reuse evidence, open a
bounded follow-up or pause. Every worker must account for its investigation;
every worker need not produce a successful solution. Host-supplied candidate
contracts can check structured candidates and bound corrections; they are not
automatically generated from arbitrary goals. Final acceptance stays strict.

Event-driven waits release solver capacity, wake on actual dependency changes and
reject closed wait cycles. Stable labels identify peers. Message and budget caps,
recorded stops and repeated-action safeguards bound work; these are not a learned
scheduler or distributed liveness protocol.

### Live scale experiment with 16 and 32 workers

On December 2, 2026, AAWF ran four teams on two generated inventory datasets.
Each dataset had 32 sites. Each worker examined the latest inventory revision
for its assigned sites and returned the IDs below minimum stock. A 16-worker
team handled two sites per worker. A 32-worker team handled one. Each worker
made one live GPT-5.4 call with medium reasoning. A scripted lead merged the
findings, and the host checked every worker's answer against an exact reference.

| Dataset and run order | 16 workers | 32 workers | Time saved with 32 |
| --- | ---: | ---: | ---: |
| Seed 731, 16 first | 5.188 s | 4.922 s | 0.266 s (5.1%) |
| Seed 732, 32 first | 4.828 s | 4.812 s | 0.016 s (0.3%) |

All 96 worker assignments returned the exact answer. All four audit chains
verified, with zero uncertain calls. The client observed 16 and 32 concurrent
provider requests respectively. Provider-side execution concurrency was unmeasured.

Doubling the team increased average cost per run by 84% and the total bytes of
worker instructions and input records by about 66%. The lead read findings in
one batch at 16 workers and two at 32. For this workload, 16 workers delivered
the same correctness at lower cost with at most 0.266 seconds of extra latency.
Two datasets give limited timing evidence. A separate experiment would be needed
to measure whether peer critique helps a larger swarm discover a better answer.

To reproduce the paired comparison, run the command below with a fresh output
directory for each invocation. The default uses free scripted workers. Add
`--live --max-cost 2` to use the configured API key with a combined [amount omitted] cap.

```sh
python -m examples.partitioned_scale --large-pair --output NEW_DIRECTORY
```

## Programming and independent verification

### CSV release decision experiment (December 2, 2026)

A single author and a lead with three workers evaluated the same fictional
release using GPT-5.4 with medium reasoning. A host replay supplied identical
observations from a clean import, an interrupted import followed by reopening
the store, and a backup restore. Each worker wrote an independent position,
received the other two positions and reconsidered. The lead also recorded a
position before reading the findings. A fresh reviewer scored each final memo
without its team label against seven criteria fixed before either run.

Both authors recommended holding production. All three workers and the lead
already held that position before exchanging evidence. Worker 1 adopted Worker
2's rollback drill and per-row crash testing. The final memo included per-row
testing but omitted the drill. It also dropped Worker 1's explanation of why
the green test missed the failure. Neither final memo required repair of orders
already skipped. The reviewers scored the single memo 5/7 and the team 6/7;
checking their reasons against the written criteria gives both 5/7. The team
reviewer credited a recovery requirement the team memo did not actually state.
This case demonstrates peer refinement and a missed handoff during synthesis.
The workers received the same host observations, so it does not test independent
discovery of a reproduction or spontaneous formation of a team.

Run `python -m examples.csv_release_decision --output NEW_DIRECTORY` for the free
protocol control. Add `--live` for the matched comparison with a combined [amount omitted] cap.
The local report preserves each memo, the blinded reviews and the worker exchanges.

**December 2 follow-up.** With `--dispositions`, only the three-worker arm
runs. The lead appends its decisions on worker suggestions and includes adopted
release gates in the memo. The independent reviewer sees only the memo. In a
fresh run, all three workers recommended holding production. They proposed
per-row restart testing and clearer rollback guidance. The lead retained both.
No worker proposed running a rollback drill, and none appeared in the memo.
The reviewer scored the memo 7/7 but credited it with a tested recovery and
reconciliation procedure absent from the text.

To isolate what happens during synthesis, `--replay-from PREVIOUS_RUN` reads
the original lead position and the six worker findings from the audited trace
in their original read order. It makes one lead call. On the earlier handoff,
where Workers 1 and 2 had explicitly proposed a drill, the new lead marked it
adopted and required a reinstall-versus-restore drill in the release memo.
The original lead had omitted it. This one replay shows retention of a specific
suggestion. It leaves open how often the instruction helps across other tasks.

In Python build mode, agents save source, tests and documentation in a confined
workspace. Execution copies a bounded source snapshot into a disposable Docker
container. It has no network, host mounts or API credentials; runtime changes are
discarded. Only explicit host file tools change the saved deliverable.

A final program manifest names the actual files and source hash. Required files
must exist. Before passing, the verifier must read the current Python and README
files, independently run the complete unittest suite, and execute its own
`run_check` assertions against that snapshot.

Each goal, success criterion and constraint receives a host-owned checklist ID.
A passing review needs evidence for every item. Execution claims must reference
the verifier's actual successful sandbox events on the candidate snapshot.
Inspection is labeled as reviewer judgment. The host rejects contradictory
verdicts and missing, failed or unverified requirements in a passing report.

Publishing the same source under a new manifest cannot erase a failed review.
Revised source needs fresh tests and independent review. Even with these checks,
reviewers and tests can miss defects; a passing checklist is not a correctness proof.

## What is saved and what you can download

Read-only web research is separately opt-in: the host fetches approved public
URLs, saves source snapshots and optionally discovers URLs using Brave Search.
Research contracts bind answers to source lines and require verifier-owned reads
and support judgments. Read coverage is not a guarantee of truth. Python execution
remains offline; see [web research](web-research.md) and [research evidence](research-evidence.md).

The local store contains messages, artifacts, reviews, usage and an append-only
hash-chained audit. A settled checkpoint preserves agent state for continuation
without automatically replaying the last action. Ambiguous crashes have separate
recovery restrictions. Paused time does not consume active-run time; previous
charges and lifetime agent counts remain when a run continues.

- **Report:** readable summary, agent contributions, acceptance checklist and findings;
  HTML and Markdown exports, plus the raw JSON result and offline trace.
- **Project ZIP:** actual saved source, tests and README, separate from the report.
  Partial programs can also be exported after a run stops.
- **Local-only data:** `.env`, run databases, generated artifacts and private reports
  are excluded from the source repository. Data directories are created as needed.

## Source map

| Files | Role |
|---|---|
| [`gui.py`](../aawf/gui.py), `web/`, [`cli.py`](../aawf/cli.py) | Goal entry, controls and presentation |
| [`runtime.py`](../aawf/runtime.py), [`models.py`](../aawf/models.py) | Controller, agents, tasks and actions |
| [`organization.py`](../aawf/organization.py), [`presets.py`](../aawf/presets.py), [`scheduling.py`](../aawf/scheduling.py) | Versioned teams, role admission, concurrency and final-review capacity |
| [`communication.py`](../aawf/communication.py), [`waiting.py`](../aawf/waiting.py), [`identity.py`](../aawf/identity.py) | Routing, visibility, bounded messaging, waits and peer labels |
| [`investigations.py`](../aawf/investigations.py), [`work_ledger.py`](../aawf/work_ledger.py), [`lead_recovery.py`](../aawf/lead_recovery.py), [`recovery_actions.py`](../aawf/recovery_actions.py) | Investigation accounts, progress cards and bounded recovery |
| [`candidate_checks.py`](../aawf/candidate_checks.py), [`corrections.py`](../aawf/corrections.py) | Host candidate contracts and correction limits |
| [`providers.py`](../aawf/providers.py), [`config.py`](../aawf/config.py) | Model protocol and configuration |
| [`budgets.py`](../aawf/budgets.py), [`tools.py`](../aawf/tools.py) | Accounting, permissions and confined file operations |
| [`sandbox.py`](../aawf/sandbox.py), [`validation.py`](../aawf/validation.py) | Isolated execution, program gates and acceptance checklist |
| [`store.py`](../aawf/store.py), [`continuation.py`](../aawf/continuation.py) | Persistence, audit and checkpoint restoration |
| [`report.py`](../aawf/report.py), [`trace.py`](../aawf/trace.py) | Human-readable reports and offline traces |
| [`evaluation.py`](../aawf/evaluation.py), [`benchmarks.py`](../aawf/benchmarks.py) | Single/fixed/adaptive evaluation and scripted fixtures |

Further reading: [Python sandbox](python-sandbox.md),
[acceptance validation](acceptance-validation.md),
[pause and continuation](continuation.md), and [roadmap](ROADMAP.md).


## Optional spawn adviser

The December 2, 2026 study pairs direct delivery with a worker-assisted delivery
on twelve public worksheet tasks. Each decision receives only its assigned
information. Six warehouse and event tasks train a one-split regression tree.
Six printing and journey tasks evaluate it. Training minimizes squared error
on the difference in observed utility between the two routes. Utility awards
one point for a correct delivery and subtracts the accounted API cost in USD.
That weighting is an experiment choice. It assigns no separate penalty to latency.

Run `python -m examples.train_spawn_adviser` for the scripted calibration
control. A live run requires `--live --output NEW_DIRECTORY --max-cost CAP` and
writes paired outcomes, the call ledger and `adviser.json`. Load the model with
`python -m aawf run "OBJECTIVE" --spawn-adviser NEW_DIRECTORY/adviser.json`.
The lead sees the rule before deciding whether to delegate. A spawn proposal's
trace event records its utility estimate alongside the original host score.

The learned and original rules chose the same routes on all six held-out tasks.
This sample provides no evidence for changing default admission. It covers
one extra worker and simple integer answers. Wider populations, different task
families and different utility weights require fresh evaluation.
