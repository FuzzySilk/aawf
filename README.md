# AAWF — Adaptive Agentic Work Framework

A Python 3.10+ agent harness for individual agents, coordinated teams and bounded
swarms. Give it a goal, success criteria and limits; agents investigate, exchange
findings, publish artifacts and request independent review. The deterministic
controller owns permissions, budgets, task state and completion. Controlled
single-versus-team experiments are an additional research capability.

Version 0.1.0 remains under active development. This overview was checked against
the implementation on **December 29, 2026**. The original specification describes a broader design; implemented
capabilities and remaining work are distinguished below.

**The core has no third-party runtime dependencies.** The offline demo needs no credentials.
Windows, macOS, and Linux are supported; this build was validated on Windows with
Python 3.10. The implementation includes a library, CLI, local browser dashboard,
and offline HTML debugger. See the [remaining roadmap](docs/ROADMAP.md)
and [detailed TODO history](docs/TODO.md).

**[Get the one-page overview (PDF)](docs/AAWF-Overview.pdf)** for a quick introduction, a swarm example and the free demo.

**[Read the AAWF user guide](docs/user-guide.md)** for setup, team selection, programming and research workflows, recovery, integration and practical projects to try.

## Trying AAWF for the first time

From the cloned project directory, run `python -m aawf gui` and choose
**Try a scripted demo**. Open **Messages** to see the exchange, **Artifacts**
for the work, **Verification** for the verdict and **Report** to save a copy.
This path needs Python 3.10+ and uses no API credit or Docker.

For a first live task, ask a Collaborative Swarm to plan a release. Give one
worker the user workflow, another the failure cases and a third the rollback
plan. Ask for a final recommendation with a reason for each accepted or
rejected suggestion. Set a spending limit before starting. Use the
[user guide](docs/user-guide.md) for model keys, mixed workers, communication
and completion policies, sandbox setup and exporting results.

**For Python integrators** — [bounded program recovery and test challenges](docs/repair-coordination.md)
can retest a repair and request fresh verification. These are opt-in adapter
hooks. The dashboard does not automatically rewrite failing tests.

**Calling AAWF from another app?** Start with the [integration developer guide](docs/integration-guide.md).
Run one free job through HTTP, Python and MCP, then practice recovery after a budget pause.
The [dispatch desk trial](docs/integration-guide.md#independent-dispatch-trial)
shows how a separate application recovered a paused swarm and checked its reviewed answer.
Try the [simplified Python SDK](docs/user-guide.md#simplified-python-sdk)
with `python -m examples.sdk_demo`. This free example saves the result artifacts
and a Markdown report. For the underlying protocol, see the [local HTTP API and Python client](docs/architecture.md#scoped-local-callers).
A host can now grant [mixed-model swarm settings](docs/architecture.md#swarm-settings-for-scoped-callers)
without sharing provider keys. Run `python -m examples.local_lifecycle` for a free integration check.

**Run without a browser.** Initialize a free scripted service once with
`python -m aawf serve --init`, then start it with `python -m aawf serve`.
In another terminal, use `python -m aawf serve --check` or
`python -m aawf serve --stop`. See [headless setup](docs/user-guide.md#headless-local-service)
for SDK access, live configuration and background operation.

**Get notified when work stops.** Enable [application callbacks](docs/user-guide.md#application-callbacks)
to send signed run outcomes to a local app. Try the included receiver with a
free demo. Delivery retries have a limit and the receiver ignores duplicates.

**Connect a local AI assistant.** The optional [MCP server](docs/user-guide.md#connecting-an-mcp-client)
lets a stdio client discover AAWF, submit a bounded job and retrieve its work.
Install with `python -m pip install -e ".[mcp]"`. Live runs are read-only through
this adapter until you explicitly enable paid operations.

**Reuse a specialist team.** [Save roles and team layouts](docs/user-guide.md#reusable-roles-and-team-templates)
for a scoped service. Applications can discover the roster through `client.teams()`
or `aawf_teams` and submit a new goal with a template name.

## How AAWF works

The agents propose actions. The host controller schedules their turns, enforces
permissions and budgets, executes allowed tools, and decides whether completion
requirements have been met.

```mermaid
flowchart TB
    User["You: goal, success criteria, budget"] --> UI["Local dashboard or CLI"]
    UI --> Host["Host controller<br/>Scheduling, permissions, accounting, acceptance"]

    Host <-->|"Agent context and proposed actions"| Team["Agent team<br/>Lead + optional workers + independent verifier"]
    Team <-->|"Separate context for each agent"| Model["Model provider / LLM API"]

    Host -->|"Allowed tool calls"| Tools["Host-owned tools"]
    Tools --> Files["Confined project files<br/>Source, tests, README"]
    Tools --> Docker["Optional Docker sandbox<br/>Run programs, tests and independent checks"]

    Host --> Store["Local SQLite store<br/>Artifacts, messages, reviews, audit and checkpoints"]
    Store --> Report["Live activity and readable reports<br/>Acceptance checklist, HTML / Markdown / JSON"]
    Files --> Zip["Download project ZIP"]
```

Workers can exchange messages when the selected mode permits it; messages are
routed by the host. Verifiers review independently and cannot edit the submitted
source. Single-agent mode is the explicit baseline without an independent verifier.

See the [architecture and execution model](docs/architecture.md) for delegation,
the verification loop, and what happens during each agent turn.

For real-model comparisons of single, fixed-team and adaptive programming runs,
see the [programming evaluation runner](docs/program-evaluation.md), including
host-owned acceptance checks, matched budgets and readable comparison reports.

The main workflows available today are **Python programming and repair**, **read-only
web research**, and **artifact-based planning/exploration**. Choose Solo, Coordinated
Team, Collaborative Swarm or Controlled Experiment in the dashboard; leaving the
preset unset retains adaptive delegation. See [team presets](docs/team-presets.md)
for their communication and capability boundaries.

Current priority is a reliable working harness. See the
[October 21 coordination and progress fixes](docs/harness-reliability-2026-10-21.md)
and [file ownership, handoffs and live validation](docs/file-ownership-2026-10-21.md)
for retained messages, worker handoffs, budget-preserving stops and remaining
live-validation limits.

The dashboard also supports [per-worker file assignments and visible ownership](docs/review-and-file-assignments-2026-10-21.md).
That update adds typed review submissions to reduce avoidable evidence-reference errors.
Python workers now receive a [focused context view](docs/focused-context-2026-10-21.md)
with authorized retrieval of broader metadata; reviewers receive a host-backed
checklist of passing-review prerequisites.
Program leads can now [publish host-assembled manifests and explicitly select a
reviewed final artifact](docs/program-delivery-2026-10-23.md), reducing source-hash,
filename and artifact-reference mistakes without bypassing verification.

Python builds can use [host-approved dependency profiles](docs/python-dependencies.md).
The first additional profile provides PyYAML 6.0.3. Prepare it once with
`python -m aawf sandbox-prepare --profile yaml`, then select **Python packages →
YAML** in the dashboard. Agents still execute offline; no host Python packages
are installed. Program downloads include the tested runtime and package versions.
For imported projects, agents now see [actual changed and unchanged files during
review](docs/import-review.md), helping distinguish delivered work from summary claims.
The [false-approval review controls](docs/review-evaluation.md) test whether a
reviewer catches missing regression tests, stale documentation and vacuous tests,
with a complete repair as a positive control and explicit per-case spending caps.

## Clone and set up

```text
git clone https://github.com/FuzzySilk/aawf.git
cd aawf
python -m aawf demo
python -m aawf gui
```

Install Python 3.10+ and Git first. The scripted demo is free. For live runs,
copy `.env.example` to `.env`, supply your own key and review the model/prices.
No separate Conda environment is required. Docker is optional for planning and
research, and required for Python execution. Run/data directories are created
as needed. Credentials, local run data, screenshots and generated programs are
excluded from this source repository.

## Run it

From this directory:

```powershell
python -m aawf demo
python -m unittest discover -v
python -m aawf eval --ablations --scaling --output runs/evaluation
```

Open `runs/demo/trace.html` in a browser. It includes the agent network, searchable
timeline, artifacts, claims, verification results, costs, and audit-chain status.
`runs/demo/result.json` contains the completion contract; `trace.sqlite` contains
the persistent event log and workspace. Re-running appends another task to the
database and refreshes the latest result/viewer files.

Optional installation: `python -m pip install -e .` makes the `aawf` command
available. Running from source does not require installation or network access.

## Local GUI

Use **Saved runs** to search the full goal text, including older CLI runs in
the configured runs directory. **Next** and **Previous** move through 25
matches at a time. Select a match to open its timeline and report.

Use **Shared reference documents** to supply up to four UTF-8 Markdown, text,
reStructuredText or TSV files (16 KiB combined). The lead, workers and
independent reviewers see the same source material. The files are saved with
the task and sent to its configured model. Python build mode is optional.

Trusted local programs can submit a task and read its settled result using
the [versioned task/result contract](docs/architecture.md#local-task-and-result-contract-v1).

From this directory, using the same Python environment as the CLI:

```powershell
python -m aawf gui
```

After installing AAWF, you can also run `aawf-gui` from your project
directory. Use `aawf-gui --help` for options such as `--port`, `--runs-dir`
and `--no-browser`. The working directory determines the default run folder
and `.env` location.

This opens `http://127.0.0.1:8765/` in your browser. No Node installation, extra
Python packages, or separate Conda environment is needed. Your existing `.env`
supplies the model, prices, and API key; the key stays in the Python process.
Enter a goal, optional acceptance criteria (one per line), and budget, then select
**Start live run**. Live runs use API credits. **Try a scripted demo** is free
and works without a key; it demonstrates coordination with a deterministic provider.

For the legacy execution settings, leave the preset unset and choose
**Advanced settings → Execution mode → Fixed team** when you want a
specific team size. Enter one worker assignment per line. Three assignments and
five agent slots create a lead plus three workers, reserving the fifth slot for
the final verifier. Workers are created by the host; the adaptive spawn-benefit
gate is unchanged. Adaptive mode still lets the lead choose its own team.
The [five-agent Local Data Inspector test](examples/five_agent_data_inspector.json)
contains a complete goal, acceptance criteria, three assignments and bounded
settings. Fixed-team continuation retains existing workers rather than recreating
them. Exactly five slots leave no spare slot for a second fresh verifier if a
revision requires one.

For a fixed Python team, open **Worker briefs (optional)** below the worker
assignments to give a customer spec or test case to one worker. You can also
give independent verifiers the original text. A resumed run keeps those choices.
[GUI instructions and CLI example](docs/team-presets.md#worker-briefs)

The dashboard shows agent activity, messages, published artifacts, independent
verification, a searchable event timeline, token/cost reservations, and final
results. Select an agent to filter the activity. It refreshes every second and
also opens completed CLI runs from the configured runs directory. **Download
trace** saves an offline HTML report for the selected task.

Open **Timing** during a run to see which agents have a model call or tool in
flight and which are waiting for a named agent, a solver slot, or budget
settlement. The chart aligns agents on the same time axis. Select an agent card
to filter its intervals. The totals above the chart cover the whole team and
separately show overlap between workers. Pausing overnight adds no time to
the chart. Saved runs and downloaded reports include interval start/end times
and recorded wake reasons. Gaps represent activity the host could not classify.

### Teams and swarms

Use **How should the agents work?** to choose the arrangement:

| Choice | What it does |
| --- | --- |
| Existing behavior | Uses the advanced execution mode; adaptive is the default and the lead decides whether to delegate |
| Solo | One solver; no independent verifier |
| Coordinated Team | Fixed workers with separate assignments and independent final review |
| Flexible harness | Choose worker delegation and independent review separately. A lead can work alone and still request a verifier. |
| Collaborative Swarm | Fixed workers explore the same goal with different declared approaches and direct peer messaging |
| Controlled Experiment | One run with an explicit strategy and compatible communication policy |

Team presets default to one lead, two workers and two lifetime verifier slots:
five slots total. Three workers with that reviewer pool need six. **Concurrent
solvers** limits active lead/worker turns separately from lifetime slots. Agent
names and event-driven waits make actual peers and dependencies visible; the host
prevents closed wait cycles and enforces message/call/budget limits.

For planning and exploration, **Artifacts only** grants no file, Python or web
tools. Its optional controls include partial/unsuccessful investigation reports,
host progress cards in the **Progress** tab, bounded lead recovery decisions and
experimental simplified recovery actions. Every worker accounts for its work;
it need not solve the entire goal. The lead can reuse evidence, perform a bounded
follow-up, or pause. Final verification remains strict. These controls do not
automatically restart workers or increase budgets.

The investigation/progress/recovery options currently require artifact-only
exploration. For a fixed programming or document team, the CLI can give each
worker private copies of named inputs. Use `--private-source-file PATH` for
each input and optionally `--private-tests` for Docker unittest. An edit stays
in its owner's workspace. Workers hand off an immutable version by sending its
artifact reference along an allowed route. See the [private workspace example](docs/communication-policies.md#private-source-workspaces).
Automatic candidate checking requires a host-supplied contract, not just a natural-language
goal. Each check identifies who submitted the artifact and who requested the
check. A verifier can check its assigned candidate and issue a verdict. If a
replacement is needed, a solver publishes it. See [presets](docs/team-presets.md), [investigation outcomes](docs/investigation-outcomes.md)
and [simplified recovery](docs/simple-recovery.md).

A free configuration preview (no credentials or API calls):

```powershell
python -m aawf run "Explore designs for a small task tracker" --preset collaborative_swarm --artifact-only --simple-recovery --preview
```

### Watch, save and continue

Choose **Report** for a readable final summary, the finished deliverable, every
agent's assignment and reported outcome, full worker artifacts, verification
findings, and unresolved questions. The report covers the whole run regardless
of activity filters. Use **Open report in new tab**, **Save HTML report**, or
**Save Markdown**; the standalone HTML also supports your browser's Print / Save
as PDF command. Paused and blocked runs are clearly labeled as partial results.
Reports are assembled from saved records without another model call. They do
not independently validate agent claims or replace the raw Result JSON and audit
trace. Simple Markdown formatting is supported; raw HTML and active links are
displayed as text. Source files remain separate in the Files tab / project ZIP.

Runs with at least two workers also show [Collaboration observations](docs/collaboration-reporting.md):
peer reads before/after message delivery, report-level citations, candidate content
changes, checks and final evidence retention. These observations do not automatically
establish confirmation or causal benefit. Trace export additionally writes
`<trace-name>-collaboration.json`; historical metrics and saved audit records remain unchanged.

Every trace export also writes `<trace-name>-report.html` and
`<trace-name>-report.md` next to the trace (normally `trace-report.html` and
`trace-report.md`). The offline trace includes its own Report tab and save
buttons, so a downloaded trace remains self-contained. Historical runs can be
read through the dashboard Report tab or re-exported without rerunning agents.

Open **Report → Run settings** to see the requested team, the agents that actually
participated, and the budget and model settings for each session. Choose **Save
run settings (JSON)** in the dashboard or the offline trace to keep the full record.
CLI trace exports also write `<trace-name>-manifest.json`. A continuation adds a
session that identifies changed settings and preserves the outcome of the earlier
session. Older traces identify runtime settings that were never recorded.

The manifest includes the goal, acceptance criteria, assignments, registered
tools, and per-agent tool grants. Imported source, worker briefs and custom
context can be matched using SHA-256 fingerprints. Keep the original inputs if
you want to repeat the experiment. Custom providers can identify their routes
with `manifest_routes()`; otherwise the report identifies only the adapter.
Model output may vary between runs with the same settings.

For a saved Python build, open **Report → Programming scorecard**. Each worker’s
handoff lists which files reached the final program and who read that exact
version. **Messages received before file changes** pairs a delivered message
with the recipient’s first later edit whose model request began after delivery.
It also shows whether those exact file bytes reached the delivered program.
The [free peer debugging experiment](docs/collaboration-reporting.md#peer-debugging-controls)
shows how a useful finding and a neutral status message can both precede a successful edit.
The same section appears in the HTML and Markdown downloads. If the saved
project no longer matches the completed program, file retention is marked
**unconfirmed**.

**Pause run** stops controller work and saves a continuation checkpoint and accounting. A model
request already accepted remotely may still finish; unknown usage is charged at
the reserved amount. Closing the browser tab does not stop the task. Press Ctrl+C
in the server terminal to stop the server and its active GUI task. Only one GUI
task runs at a time. The controller's verification and permission rules still apply.

Each GUI run saves `result.json`, `trace.sqlite`, `trace.html`, and its confined
text-file workspace under `runs/gui_<id>/`. Select a paused or blocked run and choose
**Continue run** to adjust its **total** allowances, optionally enable Python testing,
and provide guidance about a resolved blocker. Use **Draft team follow-up** to
prepare an editable note for the saved team. Review it before submitting the
continuation. Existing usage is not reset. Budget
exhaustion pauses work; time spent paused does not consume the active-time limit.
The GUI remembers new-run form settings in this browser. It supports selected source
imports for Python builds; it does not yet approve restricted tools.

After an interruption, **Settle pending call** appears when the dashboard can
verify the file operation and identify the pending model calls. Select a worker
and enter the provider-reported usage or choose to charge its full reservation
as uncertain. You can settle workers in either order, even across restarts.
Once all calls are settled and the run is eligible, choose **Continue run** to
resume the same team. [Recovery steps and limits](docs/continuation.md#an-interrupted-edit-with-a-pending-peer-call).

Saved
runs remain readable after restart. It displays recorded actions and outputs,
not private model reasoning. Task contents in saved traces should remain private.

Options: `--port 8766`, `--runs-dir path`, `--env-file path`, and `--no-browser`.
The server binds only to loopback and uses same-origin checks plus a per-server
session token. It is a local, single-user tool, not a remotely hosted service.

### Build and test Python programs

You can also [start from an existing Python project](docs/project-inputs.md): select
source files in the dashboard, review the import, and download a readable diff and
changed files afterward. Work happens in a confined copy; the original stays unchanged.

New runs use a requirement-by-requirement acceptance checklist. Put each essential
requirement on its own line under **What does success look like?** A passing review
needs evidence for every item; missing, failed or unverified items block acceptance.
The report shows inspection judgments separately from recorded executed checks.
Python reviewers also run their own sandbox assertions beyond the producer's suite.
See [stronger validation and its limits](docs/acceptance-validation.md).

Python builds can also opt into [host executable acceptance](docs/host-acceptance.md)
in the GUI or with `--acceptance-profile log_report_v1`. This first profile tests
the specific log-report CLI contract. Failed checks block final completion even
after model approval; unchanged source/check/environment results survive continuation.

Start Docker Desktop in Linux-container mode, then refresh the dashboard. Select
**Build & test a Python program**, enter your goal, and start a live run. Agents
can create Python source, a README and `unittest` tests, execute them in disposable
containers, fix failures, and obtain independent review. The **Files** tab lists
saved files; **Download project ZIP** exports them after the run stops. Source is
also available under `runs/gui_<id>/files/`, ready to copy into your own project.

The same programming profile can import, create and export SQLite SQL files.
For example, ask for `totals.sql`, a `seed.sql` fixture and regression tests.
Agents can execute the query using `run_sql(path="totals.sql", setup="seed.sql")`.
Each execution uses a fresh in-memory database in Docker and returns up to 100 rows.
The lead and verifier can test SQL behavior with Python's built-in sqlite3 and unittest.

For text processing, the same profile runs AWK against a saved input file. Ask
for a script, example input and tests, for instance a per-category total from
a tab-separated sales log. The agent can use
`run_awk(path="totals.awk", input_path="sales.txt")`. The source and tests
are included in the project ZIP. The sandbox image supplies mawk.

No extra Conda environment is needed. Docker supplies Python 3.12 for execution;
the host still runs AAWF in your current Python environment. On a new setup:

```powershell
docker pull python:3.12-slim
python -m aawf sandbox-check
python -m aawf run "Create a command-line unit converter with tests and a README" --python-sandbox --max-output-tokens 8192
```

The image is inspected locally and pinned by its immutable ID for each task.
Execution has no network, package installation, host mounts, or API credentials.
Execution supports **Python standard-library programs** and explicitly prepared
[dependency profiles](docs/python-dependencies.md), including PyYAML and release-version comparison with packaging. Agents
cannot install arbitrary packages. They can write desktop GUI source, but the
sandbox cannot display windows; GUI behavior needs manual checking. Other language
runtimes are not built in. Runtime-created files are discarded between
calls; agents must save deliverable source using `write_file`. Build mode requires
real saved files and passing tests on their exact source hash. Team modes also
requires a fresh verifier to execute tests against that same snapshot. Review is
still a quality check, not a proof that the program is bug-free.
See [setup, boundaries and validation](docs/python-sandbox.md).

## A real model

For a local CLI run, start Ollama with an installed model and supply its name. This example was tested with Qwen2.5 7B:

```text
python -m aawf run "Publish one sentence describing rain, then complete with its artifact ID." --single --provider ollama --model qwen2.5:7b --max-cost 0 --timeout 240 --output runs/local-rain
```

The adapter uses the daemon on loopback port 11434, checks local model metadata before sending task context, and reports prompt and generated tokens at zero external model cost. It uses a 16,384-token context window and checks a conservative prompt-size bound before dispatch. The initial live check covers single-agent artifact delivery. The dashboard and live OpenAI experiments keep their existing provider settings. [Ollama chat API](https://docs.ollama.com/api/chat)

The included OpenAI adapter uses the Responses API with one JSON action per turn.
Open `.env` in the project directory and fill in `OPENAI_API_KEY`. If `.env` does
not exist (for example in a new checkout), copy `.env.example` to `.env` first.
Keep the key local; do not paste it into chat. `.env` and `.env.*` are ignored by
Git, except the blank-key `.env.example` template.

The live test baseline is full `gpt-5.4` with medium reasoning. By default,
all roles use the same model. The template
uses standard rates of $2.50 per million input tokens and $15.00 per million
output tokens for prompts up to 272K input tokens. AAWF uses the configured
rates for accounting. Adjust them for a different pricing tier or longer
requests. [OpenAI model pricing](https://developers.openai.com/api/docs/models/gpt-5.4)

```dotenv
OPENAI_API_KEY=your-api-key
AAWF_MODEL=gpt-5.4
AAWF_INPUT_PRICE=2.50
AAWF_OUTPUT_PRICE=15.00
AAWF_REASONING_EFFORT=medium
```

In the dashboard, open **Models by agent role** to override the lead, worker,
synthesizer or verifier. Enter the model ID and both prices per million tokens.
An empty effort on an overridden model uses that model's default. Other roles
retain the run settings. Dashboard continuations keep the saved routes and
prices. Credentials are loaded locally.

For a mixed swarm, choose **Collaborative Swarm**, enter one approach per
line, and open **Models by worker** above **Start live run**. Pick a provider
and **Scan models** for each numbered worker you want to override. OpenAI,
Anthropic (Claude), xAI (Grok), Groq and installed local Ollama models can
work together. Paid overrides require both USD prices per million tokens.
The dashboard still uses OpenAI for the lead and independent review.

Use **Provider API keys** or edit the local `.env` file. Grok uses
`XAI_API_KEY`, Groq uses `GROQ_API_KEY`, and Claude uses `ANTHROPIC_API_KEY`.
Keep `OPENAI_API_KEY` and your default model and prices configured. Ollama
needs no key. Each provider receives its assigned worker's context, which
may include shared files, messages and evidence. See the
[mixed worker guide](docs/user-guide.md#mix-models-in-one-swarm).

Under **Collaborative Swarm**, choose [Worker communication](docs/user-guide.md#worker-communication).
**Standard** keeps the existing behavior. **Scheduled** shares every first
finding and its assigned source with the team before workers finish.
**Autonomous** shows the lead current drafts, requests and missing evidence
packets. It lets workers choose when to communicate, checks for late mail
and allows bounded direct follow-ups before review. The optional
[Accounted completion policy](docs/user-guide.md#completion-policy) permits
documented worker failures with prior contributions and an independently
approved lead answer. Python sandbox projects can use Accounted when the
lead integrates the program without explicit worker file assignments. Tests
and independent program checks remain required. Controlled experiments stay strict.

In **Collaborative Swarm**, each card also has an optional **Evidence packet**.
A worker can attach its exact source to a message or published finding.
The host distinguishes packets a worker owns from peer packets it can cite in prose.
In Autonomous mode, the lead can answer requests during investigation. An
[optional reviewer setting](docs/user-guide.md#letting-reviewers-check-source-ids)
shares all original packets and their IDs with final reviewers and their providers.
In Autonomous mode the lead sees published attachments in its overview.
Enable [Share peer evidence with lead](docs/user-guide.md#getting-peer-evidence-to-the-lead)
to deliver original packets shared between workers without forwarding private
message text. The host flags unsupported source IDs when the lead publishes.
The [request tracker](docs/user-guide.md#tracking-autonomous-requests) reminds
agents about unanswered questions and repeated messages. The lead sees
which peers are waiting without receiving their private exchange.
In Autonomous mode, `answer_request` routes answers and attaches the worker's
assigned evidence by default. An unanswered peer request can trigger one
budgeted standby reply when the worker finishes.
After two consecutive rejections of the same action for the same reason,
an active autonomous worker gets a warning. A third blocks that worker.
The host checks ownership and delivers the text separately from the agent's
interpretation. Use only material suitable for the whole team and its model
providers. See [sharing original evidence](docs/user-guide.md#sharing-original-evidence).

For independent review of text from an evidence-packet team, AAWF checks
cited packet IDs and requires exact excerpts from the reviewed artifact for
each passing criterion. See [automatic quote checks](docs/user-guide.md#automatic-quote-checks-during-review).

The CLI accepts the same role overrides. For example, preview a GPT-5.5 verifier
with a GPT-5.4 lead configured as above:

```text
python -m aawf run "Review a packing plan" --preset flexible --delegation disabled --review-policy required --role-model verifier gpt-5.5 5 30 --role-effort verifier medium --max-cost 0.85 --preview
```

Remove `--preview` to start the run. Supply prices appropriate to your tier
and context length. Each backend estimates its own calls against the shared
run limit. The report lists calls, tokens, accounted model cost and uncertain
calls by role in each session. Tool costs remain in the overall run accounting.
Trusted CLI callers can select an installed Python adapter for a role with
`--role-provider ROLE module:factory`. The dashboard accepts OpenAI model
settings and keeps executable adapter selection on the host.

From the project directory, check configuration and then run the live smoke test:

```powershell
python -m aawf smoke --check-only
python -m aawf smoke
Invoke-Item .\runs\smoke\trace.html
```

`--check-only` validates local settings without sending any API request. It does
not authenticate the key or verify model access. `smoke` is a **paid API run** with
one agent, up to six model turns, a 90-second task deadline, and a $0.25 configured
cost budget. It sends only a synthetic arithmetic task and generated marker. The
agent calls `read_probe`, publishes the result, and completes; a deterministic
Python acceptance check validates both the answer and the tool invocation. No
repository files, environment-file contents, or other local data are supplied to
the model. Independent multi-agent verification is not part of this first probe.

The smoke command exits with 0 on success, 1 for a failed/incomplete task, and 2
for invalid configuration. It saves `result.json`, `trace.sqlite`, and `trace.html`
under `runs/smoke`. Failure diagnostics distinguish authentication, model/access,
quota/rate-limit, connection, incomplete-output, and action-format errors without
printing the API response body or key. Costs are estimates at the configured rates;
unknown usage consumes the reservation. The normal budget caveats below apply.

Once the smoke test passes, run an ordinary task using the same `.env`:

```powershell
python -m aawf run "Write and review a migration checklist" `
  --acceptance "Include prerequisites, rollback, and validation" `
  --max-cost 2 --timeout 300
```

Settings precedence is CLI flags, then existing process environment variables,
then `.env` in the **current working directory**. There is no parent-directory
search and no modification of the process environment. `run`, live `eval`, and
`smoke` accept `--env-file path/to/settings.env`. An explicitly requested missing
file is an error. The parser supports UTF-8/BOM, blank lines, comments, optional
`export`, and single-line quoted or unquoted values. It performs no shell execution,
variable interpolation, escape processing, or multiline parsing.

You can still pass `--model`, `--input-price`, and `--output-price` explicitly. If
you override a configured model, supply both matching price overrides. Live CLI
prices must be positive finite numbers. To change the preset permanently, edit
all three corresponding `.env` values. The runtime has no silent model fallback.

The adapter uses strict native function calls for actions, including typed
`write_file` / `edit_file` arguments so source code is encoded only once. It feeds
the previous executed action and its actual result back as a function-call/output
pair; this is context, not a replay. Legacy structured text envelopes remain
readable. Controller validation and permissions still govern every action.
See the [coding reliability repair](docs/program-reliability-fix.md).

Python builds also maintain a persistent repair checklist after a rejected review.
The lead must record how every failed or unchecked requirement was addressed before
spending another verifier slot. Repair claims appear in the human-readable report;
fresh independent verification still decides acceptance. See
[repair coordination and review-budget guidance](docs/repair-coordination.md).
Program adapters can also use the [bounded automatic repair loop](docs/user-guide.md#automatic-recovery-in-programmed-swarm-workflows)
to retest changes and obtain a fresh review without rerunning workers.

The adapter also uses phase-aware response parsing, sanitized
diagnostics, and bounded recovery. Live smoke and investigation runs have now been
tested; see [protocol findings](docs/openai-action-protocol.md) and
[validation results](docs/validation.md). Run `smoke` to check your own connection.

`--max-action-retries 2` permits up to two additional requests after a malformed
action or output-limit interruption. Use `0` to disable recovery; the maximum is
`5`. Every attempt reserves and consumes the same shared token/cost budget and
counts against `--max-steps`. Recovery never executes an incomplete action or
automatically replays a previously dispatched action. Refusals, unknown usage,
HTTP errors and transport failures are not automatically retried.

Optional `--request-timeout 90` (or `AAWF_REQUEST_TIMEOUT=90` in `.env`) sets the
OpenAI socket timeout; the default is 30 seconds and the maximum is 300. This is
separate from the run's wall-time limit. Transport diagnostics expose safe failure
categories and timing; unknown usage remains charged and is not automatically
retried. See [transport diagnostics and saved trial continuation](docs/transport-and-worker-continuation.md).

Optional `--reasoning-effort low` (or `AAWF_REASONING_EFFORT=low` in `.env`) sends
that setting explicitly. Leave it unset for the model default. Supported values
vary by model; the API checks the combination, and the adapter does not silently
change it. [GPT-5.4 model documentation](https://developers.openai.com/api/docs/models/gpt-5.4)
Reasoning tokens, when reported, are a subset of output tokens, not an extra charge.

The `MODEL_FAILED` trace event records status, incomplete reason, text/phase counts,
JSON/schema rejection categories, and known input/output/reasoning usage. It does
not store rejected model text, reasoning text, remote error bodies, or API keys.
Normal task/artifact/tool records still contain the task data they already stored;
treat the trace directory as private.

By default the command exposes text read/write/edit/list tools inside `runs/live/files`.
Place task inputs there. It does not grant access to the repository, arbitrary
shell execution, the web, email, deployment, or other external tools. Add tools
explicitly through the embedding API when needed. Writing an artifact to shared
memory does not by itself create an output file; the agent may also use `write_file`.
`--python-sandbox` adds the isolated Python build workflow described above.

[Read-only web research](docs/web-research.md) is now opt-in through the dashboard
or `--web-url`. It saves cited source snapshots and supports optional Brave Search
with a separate local key and `--web-search`. Exact approved hosts, request/byte
limits and shared cost accounting apply; the Python sandbox remains offline.
Optional [Research questions](docs/research-evidence.md) require answers linked to
exact saved source lines, separate reviewer judgments about support/completeness,
and verifier-owned reads of every cited line. Read coverage is not proof of truth.
For new independently reviewed runs, enter each requested qualification under
**Required details**. In the **Report** tab, each covered detail shows the
candidate claim ID and its exact text. A detail marked missing or unverified
blocks approval.
Research leads receive answer candidates and an explicit completion action; all
host gates are rechecked when the chosen answer is submitted.
The [research reviewer controls](docs/research-review-evaluation.md) separately
measure false approvals on fixed citation cases. Use `eval-research-reviews --plan`
with an explicit `--total-cost` to preview cases and limits without API calls.

Custom providers implement `estimate(context, max_output_tokens) -> Usage` and
`async next(context, max_output_tokens) -> Decision`. Pass one to `Controller` or
use `--provider your_module:create_provider`. A provider factory takes no arguments;
configure it through trusted application code or environment variables. Plugins
execute Python on the host and must be trusted. See `examples/custom_provider.py`.

## What is implemented

| Area | v0.1 behavior |
| --- | --- |
| Scheduling | Concurrent asyncio agents; adaptive, single and fixed populations; versioned team presets, role pools and solver concurrency; lifetime/depth caps |
| Context | Task context, bounded fork snapshots, recent action results, inboxes, explicitly retrieved workspace; no private reasoning logs |
| Coordination | Host-routed peer/parent messages, policy-specific visibility, cumulative message limits, stable agent labels, event-driven waits and cycle prevention |
| Exploration and recovery | Declared approaches; opt-in varied investigation outcomes, progress cards, bounded corrections and lead follow-ups; current scope is artifact-only |
| Workspace | Persistent artifacts, claims, contradiction links, verification reports, versioned agent state |
| Python builds | Docker tests/checks, approved dependency profiles, selected-project imports and diffs, worker file ownership and preserved regression tests, source-bound review and ZIP export |
| Web research | Opt-in approved public URLs, saved source snapshots, optional Brave Search, line-cited research answers and verifier-owned evidence reads |
| Verification | Fresh verifier context, read-only low-risk tools, independent evidence, artifact-specific verdicts |
| Completion | Exact final artifact selection, requirement checklists, conflict gate, optional executable host acceptance; independent verification by default |
| Budgets | Atomic in-flight reservations; child usage charged to all ancestors; global tools, time, tokens, monetary cost, steps |
| Policies | Host-owned tools, inherited capability subsets, prohibited/automatic/review-after/approval-required tiers |
| High-impact actions | Independent review of exact action proposal plus a separate host approval callback |
| Audit | Atomic state/event writes, append-only SQLite triggers, hash-chained events, HTML export |
| Continuation and reports | Settled checkpoints preserve agents, artifacts and cumulative charges; GUI continuation, readable HTML/Markdown reports and JSON; ambiguous crash replay is refused |
| Evaluation | Synthetic baselines/ablations/scaling, live programming comparisons, reviewer false-approval controls and bounded swarm experiments; no claimed universal team advantage |

Before spawning, the model provides concise decision metadata and bounded 0–1
estimates. The runtime evaluates the spec's heuristic and enforces hard caps.
Exact normalized duplicate objectives and artifact objectives reuse prior work
unless explicitly marked `independent_validation`. Semantic overlap detection is
still a model responsibility; no embedding-based deduplication is claimed.

### Validation status and limits

On November 30, the full suite ran **697 tests**, with **678 passed and 19 optional
skips**. The counter acceptance integration also passed separately in Docker.
See the [validation index](docs/validation.md) for evidence and dated results.

Small live trials have completed independent acceptance with two actual workers,
including a complete proposal plus a useful partial audit. A saved trial also
completed with the same reviewer after a transport interruption. A controlled
negative/partial-worker recovery passed with a live lead and reviewer, but its
workers were scripted. These are distinct results, not broad reliability proof.
The complementary-evidence trial showed shared-workspace discovery and confirmation.
In a later [counter debugging trial](docs/collaboration-reporting.md#observed-live-counter-result),
the investigator sent two private readings and their interpretation directly to
the implementer. Its next decision produced the accepted fix. In a
[free matched control](docs/collaboration-reporting.md#direct-and-lead-relayed-counter-controls),
relaying the request and reply through the lead added two forwarding turns and
produced the same accepted files. A [scripted follow-up](docs/collaboration-reporting.md#one-follow-up-for-missing-evidence)
recovered a dropped reading. When the source lacked that reading, the team kept
its regression and reported the missing input. A [live implementer probe](docs/collaboration-reporting.md#live-implementer-choice-after-a-partial-handoff)
found that one reading already distinguished the repairs. The worker edited the
decoder without a follow-up, and the saved edit passed Docker replay. When
[both repairs fit the first reading](docs/collaboration-reporting.md#live-choice-when-the-first-reading-fits-both-repairs),
the implementer opened its peer's regression file. In a
[paired follow-up](docs/collaboration-reporting.md#paired-repairs-after-reading-peer-evidence),
opposite readings in that file were followed by opposite code edits. Each
edit passed its own installation's Docker checks and failed the other's. See
[live-worker trials](docs/live-worker-recovery.md), [complementary evidence](docs/complementary-evidence.md)
and [saved continuation](docs/transport-and-worker-continuation.md).

The optional spawn adviser estimates the value of adding a worker. A live
training study on small worksheet tasks matched the host heuristic on six
held-out cases. Use `--spawn-adviser MODEL.json` on a CLI run to expose the
estimate to the lead and record it in spawn decisions. [Training and limits](docs/architecture.md#optional-spawn-adviser).

Distributed agents, unrestricted multi-language/package
execution, automatic worker replacement, automatic retrieval of relevant lessons
and general recovery from ambiguous crashes remain planned work. The harness
does not guarantee a successful solution or calibrated verifier judgments.

`max_agents=5` includes the lead, workers, and verifiers over the entire task.
Completed/cancelled agents do not release a lifetime slot. A lead should reserve a
slot for verification. A fresh verifier challenges the specific artifact and
publishes evidence before a verdict. Failed artifacts must be revised into a new
artifact and reviewed again. There is no in-place artifact mutation.

Acceptance criteria are supplied to agents and verifiers. They are not magically
converted into executable checks. For objective correctness, supply a trusted
`acceptance(task, final_artifacts)` callback, or use independent evaluation scores.
`verified: true` means the specified independent review gate passed, not a guarantee
of truth. Confidence is explicitly a model/agent report, not calibrated probability.

### Operator approval for file mutations

To approve file mutations yourself, add `--approve-file-changes` to a CLI run
in an interactive terminal. The prompt shows the requesting agent, exact
arguments and the prior file hash. Type its one-time code to allow that call.
Enter denies it. A changed file requires a new approval. The run's time and
budget limits still apply while a request is waiting.

### Incident and discovery libraries

For reusable notes, run `python -m aawf lessons --library data/my-project search`.
Use `add incident` or `add discovery` with a title, observation, evidence and
advice. Inspect the resulting ID with `show ID`, then record your evidence check
with `review ID --finding "What I checked"`. Use `export ID --output lesson.md`
to produce one reference document for a future run. Each library directory
belongs to its operator. Select the exported file explicitly when sharing it.

### Python release-version tasks

For tasks that compare or sort Python package versions, prepare the approved environment once with `python -m aawf sandbox-prepare --profile versions`. Select **Release versions** in the GUI or pass `--python-sandbox --python-profile versions` on a run. Setup installs the pinned packaging 25.0 wheel. Agent and verifier execution use the same offline image.

Use the **Python release ordering** acceptance profile to check a program and its documented example. The full task is in [release_sort.json](examples/release_sort.json).

### Import selected files from GitHub

Use `python -m aawf project-fetch OWNER/REPO --commit FULL_SHA --file src/app.py --output fetched-project`. Repeat `--file` for each input. Inspect the files and origin manifest, then use `--project-dir fetched-project --project-file src/app.py --python-sandbox` on a run. Fetching is a host operation and uses no model credit.

To bring a change back, download the run's changes ZIP. Run `python -m aawf project-apply changes.zip MY_CHECKOUT --file src/app.py` to inspect the diff, change type and before/after hashes. Repeat it with `--confirm DIGEST_FROM_PREVIEW` to apply that file. Use a checkout you control and keep other writers stopped during application. Each file is a separate decision, including deletions.

## Evaluation without misleading conclusions

The [delegation evidence catalog](docs/delegation-evidence.md) follows three worker contributions through to a repair, a delivered export, and a confirmed schedule.

To choose a workload, run `python -m examples.task_families`. The catalog covers
constraint reasoning, debugging, research, component programming and writing.
Each entry explains how the agents divide the work, what the host can check and
where human judgment is still needed. Use `--check memo` for the writing
controls or `--check all` for all ten entries. These checks use no model credit. The
debugging and component-programming checks require the prepared Docker sandbox.

```powershell
python -m aawf demo --mode single
python -m aawf demo --mode fixed
python -m aawf demo --case coherent_writing
python -m aawf eval --ablations --scaling --repetitions 2
python -m aawf trace runs/evaluation/traces.sqlite --output runs/evaluation/trace.html
```

Seven **synthetic fixture families** exercise the task structures in the spec:
parallel sources, a tiny bug hunt, transformation behavior, ordered writing,
arithmetic verification, overlapping observations, and conflicting observations.
The scripted provider uses known fixture algorithms. Its token counts are synthetic
and its dollar cost is zero. These runs test orchestration and scoring, **not LLM
quality, realistic refactoring, research quality, or the superiority of multi-agent
systems**. Runtime tests separately inject bad verification, contradictory claims,
duplicate spawns, and denied actions.

For actual experiments, use `eval --provider openai` with model/prices, or a custom
provider and `--manifest benchmarks.json`. A manifest is a nonempty JSON array:

```json
[
  {
    "name": "example",
    "objective": "Add each source's values and return the findings object.",
    "inputs": [{"id": "source-1", "question": "Sum the values.", "values": [3, 7]}],
    "expected": {"findings": [{"id": "source-1", "value": 10}]},
    "parallel": true
  }
]
```

Ground truth stays in the host scorer and is never included in model context.
All three variants use the same provider factory, input records, tools, and task
token/cost budgets. The fixed baseline starts a lead plus three workers, with peer
messaging disabled. Single mode has no separate verifier; this asymmetry is explicit
and measured with the no-verification ablation. Order rotates across repetitions.

Metrics include exact-match quality, status, elapsed time, tokens, model/tool cost,
messages, observed duplicate prevention, and verification outcomes. Metrics that
need human labels or richer instrumentation are `null`, not fabricated zeros.
Agentic efficiency uses quality, latency, and monetary-cost ratios; zero denominators
make it undefined (`null`). Cap curves vary a lifetime limit, not a guaranteed number
of simultaneously useful agents. Increase fixture diversity and run real models
before drawing conclusions. Broader repo/refactor/source benchmarks and calibrated
human quality ratings are future evaluation work.

## Safety and operational boundaries

The built-in file workspace rejects traversal, absolute paths, alternate streams,
Windows device names, symlinks/reparse points, and hard links. It is **path-confined
text IO, not an OS sandbox**. Keep the directory exclusively owned by the runtime;
an adversarial process racing filesystem changes is outside this boundary.
Opt-in Python execution uses a separate local Docker container with resource and
network restrictions, never the host interpreter. Containers share the Docker
engine's kernel boundary; keep Docker and the host updated. Docker isolation is
not an absolute guarantee against malicious code or engine vulnerabilities.

Provider and tool plugins run with host privileges and must be cooperative async
code or short bounded synchronous functions. Python cannot forcibly interrupt a
blocking synchronous plugin. Cancellation stops local scheduling; it cannot undo
external side effects or recall an accepted API request. The standard HTTP adapter
has a transport timeout; a cancelled thread may finish its remote request afterward.
Failed/cancelled requests with unknown billing consume their full reserved budget
and set `uncertain_calls`. Provider overages are recorded and stop further work.
Reservations reduce overruns but are not a substitute for provider-side spend caps.

Child budgets are ceilings within their ancestors' remaining limits, not guaranteed
allocations. Siblings share the ancestor budget and cannot each spend its full
balance concurrently. Monetary limits depend on the host supplying correct prices
and trusted providers reporting usage. The adapter conservatively estimates input
tokens using UTF-8 byte length plus overhead; actual response usage is reconciled.

`REVIEW_AFTER` records a review obligation in the trace; it is not a human approval
claim. Configured high/critical tools cannot use that tier: they require independent
review of an exact `{tool, arguments}` artifact and a host approval callback for
each invocation. The default CLI installs no approval callback or high-impact tools.

Traces contain task inputs, tool arguments/results, and artifacts; treat them as
sensitive. Do not place secrets in prompts or tool payloads. The API key is never
logged. SQLite triggers prevent accidental rewriting through ordinary SQL and the
hash chain detects modifications without a recomputed chain. A database owner can
remove triggers/rewrite the chain; external signed anchoring is not implemented.
Persistent traces support inspection and clean, settled checkpoint continuation;
they do not provide automatic recovery from ambiguous crashes or distributed
execution. Use a fresh controller per task and a single writer per database.

## Project map

- `aawf/communication.py`: [V3 peer routing, message limits and result visibility](docs/communication-policies.md); restricted policies support artifact-only teams and private source workspaces.
- `aawf/investigations.py`: [V6 investigation outcomes](docs/investigation-outcomes.md); opt-in artifacts-only workers can account for unsuccessful or partial work while final acceptance stays strict.
- `aawf/work_ledger.py`: [V7 host progress cards](docs/work-ledger.md); durable obligations, evidence references, dependency state and next-step guidance, with a GUI Progress tab.
- `aawf/exploration.py`: [V4 intentional same-problem exploration](docs/intentional-exploration.md), declared approaches and audited attempt coverage.
- `aawf/presets.py`: [CLI/GUI team presets](docs/team-presets.md), free configuration previews and artifacts-only experiments.
- `examples/swarm_schedule.py`: [bounded peer-collaboration trial](docs/swarm-release-trial.md), free preflight and separate final-plan/peer-use assessments.
- `aawf/context.py` and `aawf/scheduling.py`: [artifact-only context reduction and optional final-review reserve](docs/swarm-efficiency.md).
- `aawf/waiting.py` and `aawf/identity.py`: [event-driven peer waits, cycle prevention and stable agent labels](docs/peer-waits-and-identity.md).
- `aawf/artifact_protocol.py`: [typed artifact publication and author attribution](docs/artifact-publication.md).
- `aawf/candidate_checks.py`: [optional candidate self-checks and review readiness](docs/candidate-checks.md), without replacing independent verification.
- `aawf/corrections.py`: [bounded candidate corrections](docs/bounded-corrections.md); opt-in plans tied to failed checks, cumulative allowances and free scheduling controls.
- `aawf/lead_recovery.py`: [V8 lead recovery decisions](docs/lead-recovery.md); use accounted evidence, perform a bounded lead follow-up, or pause without restarting/replacing workers.
- `aawf/recovery_actions.py`: [V9 simplified recovery](docs/simple-recovery.md); typed lead actions, candidate checks under a host contract and a repeated-action pause. Controlled live-lead recovery passed with scripted workers; general live swarm recovery remains unproven.
- `examples/live_worker_recovery.py` and `examples/continue_worker_trial.py`: [bounded live-worker trials](docs/live-worker-recovery.md) and [same-reviewer finalization](docs/transport-and-worker-continuation.md); example runners, not general GUI resume replacements.
- `examples/failed_approach.py`: [restricted-investigation recovery profile](docs/failed-approach-recovery.md), with checked counterexamples and separate recovery evidence; free controls pass, first live trial paused before final acceptance.
- `aawf/recovery_finalization.py` enforces a separate final artifact after recovery when the task requires it. The live trial resumed from its checkpoint and completed with the independently reviewed final. [Recovery finalization](docs/recovery-finalization.md)
- `aawf/scheduling.py`: [V2 role capacity and concurrent solver execution](docs/execution-admission.md), with cancellation and continuation checks.
- [Versioned team configuration](docs/organization.md): V1–V9 contracts and compatibility; presets expose supported configurations. Inspect the original V1 example without API calls using `python -m aawf organization-check examples/organization-team-v1.json`.
- `aawf/runtime.py`: scheduling, action dispatch, coordination, completion gates
- `aawf/budgets.py`, `aawf/tools.py`: budgets, tool policies, contained text IO
- `aawf/models.py`, `aawf/providers.py`: contracts and live provider adapter
- `aawf/config.py`, `aawf/smoke.py`: literal `.env` configuration and bounded live probe
- `aawf/store.py`: append-oriented SQLite state and events
- `aawf/sandbox.py`: bounded Docker execution, source export and program acceptance
- `aawf/worker_regressions.py`: [preserved worker tests and independent reruns](docs/worker-regressions.md)
- `aawf/trace.py`, `aawf/viewer.html`: self-contained trace debugger
- `aawf/collaboration_report.py`: [observed peer reads, citations, candidate changes and retention](docs/collaboration-reporting.md), separate from causal claims and acceptance
- `aawf/benchmarks.py`, `aawf/evaluation.py`: fixtures, baselines, scoring
- `tests/`: runtime, policy, persistence, accounting, adapter, and fixture checks
- `docs/implementation-decisions.md`: amendments and deliberate scope decisions

The OpenAI adapter follows the official [Responses API](https://developers.openai.com/api/docs/guides/migrate-to-responses)
and [structured output / JSON mode](https://developers.openai.com/api/docs/guides/structured-outputs)
documentation checked during implementation. The runtime itself depends only on
the provider protocol.
