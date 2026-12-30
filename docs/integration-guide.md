# Integrating AAWF into another application

Use AAWF when your app needs to delegate a bounded job, keep doing other work
and collect a reviewed result. For example, a release assistant could ask a
swarm to reconcile conflicting test reports. The assistant owns the release
decision. AAWF owns the investigation, spending limits and review record.

| If you are building... | Start with | What runs in your app |
| --- | --- | --- |
| A Python assistant or batch job | [Python SDK](#python-sdk) | A synchronous client and a saved run handle |
| A service in another language | [HTTP v1](#http-v1) | A loopback HTTP client with a private caller token |
| An AI assistant that supports tools | [MCP](#mcp) | A client that launches the stdio adapter |
| An app that should wake up when work stops | [Callbacks](#callbacks-and-reconciliation) | A signed local inbox alongside one of the clients above |

All three clients can use the same standalone service. One service directory
represents one trusted caller and permits one active job at a time. Agents
inside that job can work concurrently. Give unrelated applications separate
directories, ports and credentials. Keep the listener on the same machine.

## First run without API credit

Run from the repository root with Python 3.10 or newer. Use the same Python
environment in both terminals. The examples ship in the repository. The
optional MCP dependency is needed only for the MCP steps.

**Terminal A** initializes a fresh scripted service once, then starts it.
If you already initialized this directory, skip the initialization command.

```powershell
python -m pip install -e .
python -m aawf serve --init --service-dir data/integration-demo --port 8778
python -m aawf serve --service-dir data/integration-demo
```

**Terminal B** submits a job over HTTP and simulates losing the acknowledgment.
The SDK repeats the request, attaches to the saved run and checks the result.

```powershell
python -m aawf serve --check --service-dir data/integration-demo
python -m examples.integration_demo
```

Expect matching IDs beside `HTTP accepted` and `SDK recovered`, followed by
`completed verified True cost 0` (the cost may display as 0.0). Repeating the
command uses the same saved job. To check the same result through a third
interface, run these commands in terminal B.

```powershell
python -m pip install -e ".[mcp]"
python -m examples.integration_demo --mcp
```

The last line should read `MCP confirmed the same run and result`. The
[example](../examples/integration_demo.py) compares both the run ID and the
result event ID. Try stopping the service, starting it again with the same
directory and repeating the example. To deliberately start another demo,
pass a fresh `--request-id`. The demo grant allows ten lifetime runs.

```powershell
python -m aawf serve --stop --service-dir data/integration-demo
```

Stop only when ready. The remaining demo snippets assume the service is up.

## Save the right identifiers

| Identifier | Owner | Use |
| --- | --- | --- |
| `request_id` | Calling app | One submission **or** one control operation. Persist it before sending. Use 8-64 letters, digits, underscores or hyphens. |
| `run_id` | Service | Attach, check status, control and fetch results across restarts and resumes. |
| `task_id` | Runtime | Correlate the task with its trace once assigned. Use the run ID in API paths. |
| `result_event_id` | Runtime | Identify a particular settled result. A later resume can produce a new one on the same run. |
| Callback `event_id` | Delivery service | Ignore duplicate deliveries, including retries after a lost acknowledgment. |

Save the service identity, exact operation, target and payload in a private
job record. Store secrets separately. After a timeout with no run ID, retry
the **identical** operation on the same service with its original request ID.
Once you know the run ID, attach to it. A new request ID for a submission can
start another billable job.

Keep the same client for retries of live work. Adapters can populate different
defaults, and changing a template or model mapping can change the effective
request. A reused key with a different operation or payload can return 409.
The demo deliberately uses the identical two-field task on all three paths.

## Python SDK

```python
from pathlib import Path
from aawf import AAWF, UnsettledRun

directory = Path("data/integration-demo")
client = AAWF((directory / "caller.key").read_text().strip(), port=8778)
run = client.demo(request_id="integration-demo-01")
print(run.run_id)  # Persist in the calling app.
try:
    result = client.attach(run.run_id).wait(timeout=30, poll=0.5)
except (TimeoutError, UnsettledRun):
    print("Check later", run.run_id)
else:
    print(result.status, result.cost, result.result_event_id)
    if result.status == "completed" and result.verified:
        print(result.summary)
    else:
        print(result.open_questions)
```

Pass the service port explicitly. The SDK default of 8765 targets the
dashboard. `wait()` blocks the calling thread. Use a background job or
`asyncio.to_thread` in an async app. Its timeout stops waiting. It leaves
the server job running. A transport timeout can also occur during submission.

Use `result.export_artifacts(new_folder)` for that exact result's records.
Use `run.export_report(new_path)` for Markdown or
`run.export_project(new_zip_path)` for an eligible verified project. Exports
refuse to overwrite existing destinations. Create parent directories first.
A result may include drafts. Check verification, open questions, reviews and
any required host acceptance before using work. Treat generated source as
untrusted input and review it before running it.

## HTTP v1

Use the service port, for example `http://127.0.0.1:8778/api/v1`.
Send `X-AAWF-Token` with the trimmed contents of `caller.key` on every request.
Send JSON with `Content-Type: application/json`. Keep credentials out of URLs,
browser code, logs and prompts. The listener enforces loopback and same-origin
checks. A browser application should call it through a trusted local backend.

The [raw HTTP client](../examples/integration_demo.py) uses the standard
library. Here is the same exchange in PowerShell with the demo service running.

```powershell
$base = 'http://127.0.0.1:8778/api/v1'
$headers = @{ 'X-AAWF-Token' = (Get-Content data/integration-demo/caller.key -Raw).Trim() }
$body = '{"version":1,"task":{"kind":"demo","request_id":"integration-demo-01"}}'
$job = Invoke-RestMethod "$base/runs" -Headers $headers -Method Post -ContentType 'application/json' -Body $body
$url = "$base/runs/$($job.run_id)"
$state = Invoke-RestMethod "$url/status" -Headers $headers
$state.status
if ($state.status -eq 'completed') {
    $result = Invoke-RestMethod "$url/result" -Headers $headers
    $result.verified
    $result.output.summary
}
```

A 202 response acknowledges the request. Fetch status again later if active.
All paths below follow `/api/v1`. Replace braces with returned identifiers.

| Method and path | Input or output |
| --- | --- |
| GET `/health`, `/teams` | Readiness, mode and busy flag, or the host's published teams |
| POST `/runs` | `{"version":1,"task":{...}}` returns `version` and `run_id` |
| GET `/runs/{id}/status` | Status, usage, pending requests, error and `can_resume` |
| POST `/runs/{id}/pause` or `/cancel` | Body contains only a new `request_id` |
| POST `/runs/{id}/resume` | Body contains a new `request_id` and optional `note` and `budget`. No version wrapper. |
| GET `/runs/{id}/result` | Audited settlement including `output.summary`, `output.artifacts`, usage and review evidence |
| GET `/runs/{id}/artifacts/{artifact_id}` | JSON with an `artifact` record |
| GET `/runs/{id}/report.md` or `/project.zip` | Markdown or verified project bytes when available |

## MCP

A tool client launches a second process that speaks MCP over stdin and stdout.
Keep the HTTP service running. Configure your client with the absolute path to
your Python executable and the service directory. Example for Windows, with
paths to replace before use (client configuration formats vary).

```json
{
  "mcpServers": {
    "aawf": {
      "command": "D:/work/aawf/.venv/Scripts/python.exe",
      "args": ["-m", "aawf", "mcp", "--service-dir", "D:/work/aawf/data/integration-demo"]
    }
  }
}
```

The adapter reads the token locally. Keep stdout reserved for the protocol.
Use tool discovery and `aawf_health` first. With the demo service, invoke
`aawf_demo` with `{"request_id":"integration-demo-01"}`. Pass the returned
`{"run_id":"..."}` to `aawf_status`, then `aawf_result` and `aawf_report`.
These are tool arguments. The [runnable MCP client](../examples/mcp_demo.py)
handles the transport and checks tool errors.

Read `summary.text` on the MCP result and follow `summary.next_offset` with
another `aawf_result` call using `offset` until null. For reports and artifacts
follow the top-level `next_offset`. Use `aawf_artifact` with a returned
`artifact_id`. Combine all pages before parsing artifact JSON. When granted,
`aawf_source` lists files or reads one exact filename from the verified ZIP.

Live MCP starts read-only. Add `--allow-live` to the adapter arguments only
after authorizing paid actions. Use `--read-only` to restrict demo access too.
Available tools depend on the grant and mode. See [MCP setup](user-guide.md#connecting-an-mcp-client).

## Authorizing live work

Keep the demo service separate. Follow the [live host setup](user-guide.md#headless-local-service)
to initialize `data/live` on port 8767 and configure the provider in the host's
environment. With the service stopped, review `service.json`. The initial live
grant permits one lifetime run, six agent slots and a cumulative USD 1 cap.
It defaults to artifact-only work. Python needs file and Python grants and
a working sandbox. The caller cannot grant itself a higher budget or new tools.

The following examples are **alternative paid submissions**. Pick one after
approval. The illustrative USD 0.50 limit may pause a job before it finishes.

**Python** can submit a simple goal, a template from `client.teams()`, or a
swarm with separate worker approaches. Here is a swarm using the same service.

```python
from pathlib import Path
from aawf import AAWF

client = AAWF(Path("data/live/caller.key").read_text().strip(), port=8767)
job = client.swarm(
    "Recommend ship or hold. Import checks passed. A rollback drill failed "
    "and no successful rerun is documented.",
    ["Assess readiness using the supplied facts.", "Challenge the rollback assumptions."],
    acceptance=["State the decision and name the evidence needed to change it."],
    exchange="autonomous", completion="accounted",
    budget={"max_external_cost": 0.50}, request_id="release-review-01",
)
print(job.run_id)
```

For adaptive delegation use `client.submit(goal, request_id=key, budget=limits)`.
For a [saved team](user-guide.md#reusable-roles-and-team-templates), also pass
`template=name` and leave the roster and model aliases to the template.
Accounted completion permits workers to report unsuccessful investigations.
The final deliverable still needs review. Scheduled exchange requires strict
completion.

**HTTP** accepts a versioned task. This example leaves delegation to the lead.

```json
{
  "version": 1,
  "task": {
    "objective": "Assess release risk. Import checks passed but the rollback drill failed.",
    "request_id": "http-release-01",
    "budget": {"max_external_cost": 0.50}
  }
}
```

**MCP** takes these tool arguments for `aawf_submit`. The cost field is
`task.max_cost` in USD. Supplying approaches requests a swarm.

```json
{
  "task": {
    "request_id": "mcp-release-01",
    "objective": "Assess release risk. Import checks passed but the rollback drill failed.",
    "max_cost": 0.50,
    "approaches": ["Assess readiness.", "Check rollback assumptions."],
    "exchange": "autonomous",
    "completion": "accounted"
  }
}
```

## Budgets and safe recovery

Run the [recovery lab](../examples/integration_recovery.py) without a running
service or provider keys. It starts its own temporary host with a scripted
provider. The [lifecycle example](../examples/local_lifecycle.py) separately
exercises cancellation, provider failure and uncertain usage.

```powershell
python -m examples.integration_recovery
python -m examples.local_lifecycle
```

The lab requests 50 tokens. The host needs to reserve 100 before calling the
provider, so it pauses with no spend. A 501-token request exceeds the host
grant of 500 and fails. The app then submits the same approved 300-token
continuation twice. Expect one provider call, 30 simulated tokens and a
blocked result asking for a release date. Retrying a transport request cannot
supply a missing fact.

| Observed state | What the caller should do |
| --- | --- |
| `starting`, `running`, `stopping` | Wait for a callback or poll with a deadline. A pause or cancel request is asynchronous. |
| `completed` | Inspect verification and acceptance before consuming the result. |
| `paused` | Inspect spent and reserved usage and `can_resume`. Decide whether to approve more resources. |
| `blocked`, `partial` | Preserve drafts. Read the questions and supply missing facts only if continuation is available. |
| `cancelled`, `failed`, `interrupted` | Check pending requests and uncertain charges. Ask the operator to reconcile unresolved effects before further work. A settled result may be unavailable. |

Each pause, cancel or resume needs its own request ID. For a live handle
`job`, request a pause with `job.pause(request_id="pause-job-01")` or a
cancellation with `job.cancel(request_id="cancel-job-01")`. Check status again
before proceeding. Demo jobs cannot resume.

**Resume only after approval.** All ceilings include prior usage. If USD 0.40
was spent, raising a USD 0.50 cap to USD 0.75 allows up to USD 0.35 more.
Leave unchanged fields out. Limits cannot decrease or exceed the host grant.
The next reservation must fit, including any unresolved charges. This example
assumes the blocker was the cost cap and the new limit has been authorized.

```python
if job.status()["can_resume"]:
    job.resume(request_id="resume-job-01", budget={"max_external_cost": 0.75})
```

For HTTP, POST the following body to `/api/v1/runs/{id}/resume`. For
`aawf_resume` in MCP, add `run_id` alongside `request_id`. Both use
`budget.max_external_cost` on resume. Optional `note` supplies new guidance.

```json
{"request_id":"resume-job-01","budget":{"max_external_cost":0.75}}
```

## Callbacks and reconciliation

Follow the [receiver walkthrough](user-guide.md#application-callbacks) for
the optional local callback. Verify the signature on the raw bytes, store
each callback event ID once and acknowledge after committing the inbox entry.
Fetch current status via `client.attach(event["run_id"]).status()` before
acting. A delayed pause can arrive after a newer completion. Match the
`result_event_id` before attributing a result to a notice. Deduplicate any
downstream action separately, for example by run ID, result event ID and
action name. A callback never authorizes a budget increase.

Delivery attempts are bounded. Periodically reconcile open jobs against
the service, especially after downtime. Check `python -m aawf callbacks` with
the correct `--service-dir` for exhausted deliveries. See the
[signing contract](architecture.md#application-callback-contract).

## Troubleshooting

| Symptom | First action |
| --- | --- |
| Connection refused or wrong mode | Check the port and directory using `serve --check`. The MCP adapter requires a separate running service. |
| HTTP 400 | Inspect the task shape, permissions, slot count and cumulative budget. Correct invalid inputs before resubmitting. |
| HTTP 403 | Verify caller key, Host and Origin. Keep private token values out of diagnostics. |
| HTTP 404 | Check the service directory, run ID and route. |
| HTTP 409 | Inspect the message. Wait for active work, check result availability or compare the original request payload for a key conflict. |
| HTTP 500 or lost reply | Check service health and known run status. If acceptance is uncertain, retry the original request with bounded backoff and the same ID. |
| Missing MCP tool | Check discovered tools, adapter flags, service mode and grants. |
| SDK `UnsettledRun` | Read status and pending requests. Avoid treating an unavailable audited result as success. |

Run `python -m unittest tests.test_integration_guide` to check the walkthrough
in isolated directories. The MCP case skips if the optional dependency is
absent. For the complete service contract see the
[architecture notes](architecture.md#local-task-and-result-contract-v1).

## Independent dispatch trial

On December 30, 2026 the [dispatch desk](../examples/dispatch_desk.py) ran as a
separate Python process with isolated mode and site packages disabled. It used
standard-library HTTP and a signed callback inbox. It received paths to two
local keys and used no AAWF imports, provider credentials or direct trace reads.

**Business question.** How much of three orders can a warehouse safely fill
at noon? The synthetic ledger contains a duplicated shipment scan, quarantined
units, a safety reserve and an unconfirmed future receipt. One worker reconciled
stock and another checked allocation and promise risks. Both saw the same data.
The lead synthesized one memo and a separate verifier passed all three checks.

**Observed result.** The app started a live-mode swarm with a zero cost limit
and received a signed budget pause before any model usage. Both processes
stopped. The restarted app replayed its submission, recovered the original run
and continued it under an explicitly authorized cumulative limit. Both original
workers and the lead resumed. The pause and completion notifications each
arrived on the first attempt. The app polled status and required a matching
signed notification before acting. It downloaded the reviewed result and
Markdown report and independently checked the numeric allocation.

| Physical stock | Allocatable | Fill A | Fill B | Fill C | Backorder |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 160 | 125 | 80 | 45 | 0 | 35 |

Subtracting the 20 quarantined and 15 reserved units leaves 125 to dispatch.
The unconfirmed receipt cannot support promises. Order B still needs 15 and
order C needs 20. No shipment was issued.

**Limits of this result.** This one GPT-5.4 trial exercised autonomous exchange
and Accounted completion. The trace showed lead coordination and separate
worker findings without direct worker-to-worker messages. The run demonstrates
application integration and restart before funding. It does not establish
that a swarm outperforms one agent, or test interruption during a paid call.
The client checks the numeric line. Human review still matters for prose.
After the live run the example gained stricter checks for a separate reviewer,
exact artifact identity and line format, plus a plain memo export. These were
checked against the saved result without a second paid run.

### Reproducing the dispatch trial

For a free check run `python -m unittest tests.test_dispatch_desk`. This uses
an isolated temporary host and a simulated reservation. It covers restart,
duplicate delivery, tampering and rejection of incorrect results.

For a real trial use a **fresh private directory** with the host's provider
settings ready. The service requires the live swarm grant. Initialize once.

```powershell
python -m aawf serve --init --live --service-dir data/dispatch --port 8788
python -m aawf callbacks --init --service-dir data/dispatch --port 8789
```

Before starting the service, edit the existing `grant.budget` fields in
`data/dispatch/service.json`. The trial used `max_tokens=550000`,
`max_output_tokens=4096`, `max_wall_time=600`, `max_steps_per_agent=22`
and `max_external_cost=2`. Keep the one-run limit, six agent slots and
artifact-only settings. Use accurate host pricing. Start the service.

```powershell
python -m aawf serve --service-dir data/dispatch --env-file .env
```

In another terminal, start the client. Its default authorization is zero.

```powershell
python -I -S examples/dispatch_desk.py --caller-key data/dispatch/caller.key --callback-key data/dispatch/callback.key --output data/dispatch-inbox
```

Expect a signed pause and a HOLD with exit code 2. Stop the service using
`python -m aawf serve --stop --service-dir data/dispatch`. Start it again
with the same configuration. Keep the same client output directory and keys.
**Only if authorized to spend up to USD 2**, repeat the client command with
`--authorize-usd 2` appended. It funds only a resumable budget pause with
zero recorded usage. A further pause requires operator review. Keep one client
and one output directory per trial. Replaying an existing completed job
retrieves the same outcome.

Inspect `completed.json`, `report.md` and, after the numeric and review checks
pass, `dispatch-memo.md`. Treat the inbox and exports as private. The client
fails closed on missing notifications or an unexpected result. Check delivery
counts and service status before retrying. Stop the service when finished.
