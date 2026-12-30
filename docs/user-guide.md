# AAWF user guide

**Adaptive Agentic Work Framework · Version 0.1.0 · December 29, 2026**

AAWF is a local Python program for giving a goal to one AI agent or a team. You choose the outcome, the evidence and tools the agents can use, how much they can spend, and what counts as success. The lead can solve the task, assign parts to workers or combine several investigations of the same problem. You can watch the work, inspect a review, continue a saved run, and take the finished files or report with you.

Use the **dashboard** to watch and interact, the **CLI** for repeatable settings and experiments, and the **local API or Python library** when another application needs an agent harness.

[First run](#first-run) · [Writing a task](#writing-a-task) · [Choosing a team](#choosing-a-team) · [Budgets](#models-and-budgets) · [Programming](#building-and-repairing-software) · [Research](#research-and-reference-documents) · [Results](#reading-and-saving-results) · [Recovery](#when-a-run-stops) · [Integration](#using-aawf-from-another-program) · [Experiments](#running-experiments) · [Ideas](#possible-uses-and-starter-projects) · [Command index](#command-index)

## First run

Install Python 3.10 or later. The core uses the standard library. Your existing Python or Conda environment is sufficient. Docker becomes necessary when you want to execute generated code. The following commands use PowerShell. If you already have the project, open a terminal in its directory and run the last command.

```powershell
git clone https://github.com/FuzzySilk/aawf.git
cd aawf
python -m aawf gui
```

1. The dashboard opens at `http://127.0.0.1:8765/`. Choose **Try a scripted demo**. It uses no API credit.
2. Select a named agent. Open **Messages**, **Artifacts** and **Verification** to see the difference between a conversation, a deliverable and a review.
3. Open **Report** for the outcome. Choose **Save Markdown** or **Save HTML report** for a portable copy.
4. To try a real goal, configure a model below. Enter the goal and criteria, choose a preset and spending cap, then select **Start live run**.

Keep the terminal open. Closing the browser tab lets the task continue. Use **Pause run** before shutting down if you intend to resume. The dashboard accepts `--port 8766`, `--runs-dir PATH`, `--env-file PATH` and `--no-browser`. The current directory determines the default settings file and run folder. Optionally, `python -m pip install -e .` installs the `aawf` and `aawf-gui` entry points.

### Connect a model

On a fresh checkout, create a local settings file. This command preserves an existing one:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `.env` in a text editor. Use your own key and the rates applicable to your account. CLI flags take precedence over process environment variables, followed by the chosen settings file. Keep credentials out of prompts, shared documents and version control.

| Setting | What to enter |
| --- | --- |
| `OPENAI_API_KEY` | Key for live OpenAI calls. By default all roles share the configured model. |
| `ANTHROPIC_API_KEY` | Optional Claude worker credential. |
| `XAI_API_KEY` | Optional xAI Grok worker credential. |
| `GROQ_API_KEY` | Optional Groq worker credential. |
| `AAWF_MODEL` | Model ID. The project has tested full `gpt-5.4` with medium reasoning. |
| `AAWF_INPUT_PRICE`, `AAWF_OUTPUT_PRICE` | USD per million tokens. AAWF uses these amounts for reservations and accounting. Update both when changing the model or billing tier. |
| `AAWF_REASONING_EFFORT` | A setting supported by your model, such as `medium`. An empty setting uses its default. |
| `AAWF_REQUEST_TIMEOUT` | Socket-operation timeout in seconds. The adapter default is 30, with a maximum of 300. Overall task time has a separate limit. |
| `BRAVE_SEARCH_API_KEY`, `AAWF_BRAVE_COST_PER_SEARCH` | Optional discovery credential and per-search allowance. Reading a supplied public URL needs no Brave key. |

Run `python -m aawf smoke --check-only` to validate settings locally. To authenticate and exercise the model, run `python -m aawf smoke`. This **paid test** uses a small synthetic task with a host-checked answer. [Example settings](../.env.example)

## Writing a task

The **goal** describes the job and its audience. A **success criterion** says how someone could tell that a requirement was met. An **artifact** is something an agent publishes, such as a finding, plan or program handoff. A **verifier** reviews an assigned candidate against the criteria. The **controller** owns tool permissions, budget reservations, scheduling and completion. An agent saying “done” by itself cannot finish a run.

For example, enter this goal: “We release our CSV importer on Friday. Read the attached test results and support tickets. Give the release manager a one-page ship, stage or hold recommendation.” Under **What does success look like?**, enter one requirement per line:

```text
Explain both support reports and cite the evidence for each conclusion.
Distinguish reinstalling the application from restoring customer data.
State what must pass before production rollout and who needs to act.
Identify the uncertainties and the evidence that would resolve them.
```

Attach the evidence or enable a way to obtain it. Name any files you expect. If you need proof, specify an observable check, such as reopening data after an interrupted write. Written criteria guide review. Deterministic checks require a matching executable acceptance profile or a host-supplied acceptance function.

## Choosing a team

Use **How should the agents work?** in the dashboard.

| Preset | When to choose it | How it works |
| --- | --- | --- |
| Existing behavior / adaptive | You want the lead to decide whether to delegate. | Give it a goal and ceilings. It may finish alone. Advanced execution settings also support single and fixed modes. |
| Solo | One author can do the job, or you want a baseline. | One solver. Independent verification is disabled. |
| Flexible harness | You want one author plus a reviewer, or another explicit delegation/review policy. | Delegation can be disabled, adaptive or fixed. Review can be disabled, optional or required. |
| Coordinated Team | Deliverables can be divided, such as a parser, tests and documentation. | One assignment per worker. The lead integrates contributions and obtains independent final review. |
| Collaborative Swarm | Different approaches to the same question could complement or challenge each other. | One approach per worker, direct peer exchange, lead synthesis and independent final review. |
| Controlled Experiment | You want to measure one particular organization. | Choose strategy and compatible communication policy. Each invocation starts one run. |

**Three workers with two verifier slots require six lifetime agent slots**: one lead, three workers and two possible reviewers. A second reviewer slot leaves room for fresh review after a repair. **Concurrent solvers** separately limits active lead/worker turns. Increasing the lifetime allowance alone does not create more workers. Turn, message, time and spending limits bound agent conversations.

Try a free preview of a three-worker configuration:

```powershell
python -m aawf run "Decide whether a Friday release should proceed" --preset collaborative_swarm --approach "Investigate failures" --approach "Evaluate customer impact" --approach "Challenge the rollback plan" --artifact-only --max-agents 6 --max-cost 1 --preview
```

The command previews the organization. Supply the release evidence before launching a real decision task. For a lead working alone with required review, use `--preset flexible --delegation disabled --review-policy required`.

### Communication and exploration controls

- **Direct peer** allows worker-to-worker messages. **Coordinator mediated** routes exchanges through the lead. **Isolated** supports independent attempts. Check delivery, subsequent work and the final artifact when judging whether a message helped.
- **Artifacts only** grants no file, Python or web tools. Agents work from supplied context and published evidence. For supported private-workspace experiments, `--private-source-file` seeds named files into each private copy. Workers hand off immutable versions along allowed routes. Add `--private-tests` for isolated Docker tests. [Communication and private workspace examples](communication-policies.md)
- For artifact-only exploration, `--investigation-outcomes` permits partial, negative, inconclusive or blocked investigations. `--work-ledger` adds host progress cards. `--lead-recovery` adds bounded follow-ups. `--simple-recovery` enables the experimental simplified actions. Each later option includes the earlier capabilities. Every worker accounts for its investigation, and the final deliverable still faces acceptance checks. Automatic candidate checking needs a host-defined contract. [Presets](team-presets.md) · [Recovery actions](simple-recovery.md)
- Use `--final-review-slots` in supported exploration configurations to protect capacity for the combined result. An optional CLI `--spawn-adviser MODEL.json` gives the lead a learned estimate of delegation value. The controller still decides whether a proposed spawn is permitted. [Spawn adviser](architecture.md#optional-spawn-adviser)

## Models and budgets

Under **Models by agent role**, override model, prices and effort for the lead, worker, synthesizer or verifier when needed. A role route takes effect when that role actually runs. CLI equivalents are `--role-model ROLE MODEL INPUT_PRICE OUTPUT_PRICE` and `--role-effort ROLE EFFORT`. Trusted CLI hosts can use installed Python provider factories globally or per role. These plugins execute with host privileges.

### Mix models in one swarm

For example, give a local worker the first pass at a release plan, ask Claude to find a counterexample and have Grok design a rollback drill. An OpenAI lead can compare the results and request independent review.

1. Configure OpenAI as usual for the dashboard. Add the keys for your chosen providers to `.env` as `NAME=value` lines. Alternatively, open **Provider API keys** below the start button, select a provider and save its key. This replaces that provider's entry in the local plaintext `.env`. The dashboard never displays saved values. For other environment filenames or process overrides, edit settings directly. Keep credentials out of goals, model names and version control.
2. Choose **Collaborative Swarm** and enter one approach per line. For separate assignments, use a fixed team. Allow enough agent slots for the lead, every worker and the planned verifiers.
3. Open **Models by worker**. Each numbered card shows its assignment. Select a provider and **Scan models**, then pick a candidate or type its ID. Scanning does not run a prompt. A listed model can still lack tool support or account access. Groq and xAI are separate services.
4. For each paid override, enter input and output prices in USD per million tokens for your billing tier. Use conservative rates if pricing varies. Recheck them after changing models. OpenAI workers can also override reasoning effort. Ollama uses the local daemon at `127.0.0.1:11434` and counts tokens at zero API cost. Install a local model first. Large worker prompts may need a model supporting a 32,768-token window and sufficient memory.
5. Check the assignments before starting. Numbers follow line order. Unassigned workers inherit **Models by agent role**, then the run default. Individual selections apply to fixed workers only. Adaptive spawns use the worker role. Refreshing the page clears individual overrides for new runs. Continuing a saved run keeps its assignments and rates and loads credentials afresh.
6. Check the session routes in the run report. Dollar and token ceilings cover the whole team. Usage totals by role combine workers. The budget uses your configured prices and provider usage, so check actual charges with each provider.

**Privacy**. Each provider gets the context for its own worker. Shared artifacts, messages or file contents can travel to other workers, the lead and reviewers. Using one local worker does not keep a mixed run local. A failed request does not silently switch providers.

### Worker communication

In **Collaborative Swarm**, choose **Worker communication** before starting.
The choice stays with the run when you continue it.

| Mode | When to use it | What the host does |
| --- | --- | --- |
| Standard (default) | Keep the original behavior for existing tasks. | Active agents can communicate. Completed workers stop receiving mail. |
| Scheduled exchange | A decision requires combining separate pieces of evidence. | Holds workers after their first publication until all have published, then sends each finding and any assigned packet to the lead and every peer. Workers can revise before completing. |
| Autonomous | Test whether the team recognizes information gaps on its own. | Leaves timing, recipients and evidence sharing to the agents. Checks for new mail before worker completion and permits direct follow-ups on standby. |

For **Scheduled**, ask each worker to publish a concise first assessment and
review incoming evidence before submitting its conclusion. The host sends
the first 1,900 characters with a reference to the full artifact. Any assigned
packet travels in full, including to other providers. Three workers use nine
recipient deliveries for the round. The team still has normal message and byte
limits. A missing first publication or insufficient message capacity can block
the round. The waiting workers hold no solver slots. The round does not hide
shared artifacts or prohibit earlier voluntary messages.

For **Autonomous**, avoid prescribing who should contact whom if you want to
observe self-organization. A message arriving during a completion call sends
the worker back to review its inbox. A completed worker marked **standby**
in the model roster can receive up to two direct requests before the first
verifier starts. Each request allows one reply to the sender using the same
worker and budget. The original submission stands. Broadcasts skip sleeping
workers, and a reply cannot wake another sleeping worker. Standby uses no
model calls while idle. If the requester stops before the reply, the host can
reject delivery. A worker may also run out of turns or fail to answer.

In Autonomous mode the lead gets a fresh overview at each decision. Each
visible worker has a status, standby availability, the latest visible
publication preview (including drafts), and an indication of whether the
lead received the original evidence packet. The overview tracks the most
recent question or request in each conversation with the lead. It recognizes
QUESTION and REQUEST messages and text containing a question mark. A return
message may leave the question unanswered. Private peer messages and unshared
packet contents stay out of the overview.

If the lead reports a blocker while a worker finishes, publishes or sends mail,
Autonomous allows one fresh assessment per run when turns remain. The lead
can still stop. This refresh uses the usual budget and records `BLOCKER_REFRESHED`.

Look for `FINAL_MAIL_PENDING`, `STANDBY_REQUESTED`, `STANDBY_ANSWERED`,
`STANDBY_UNANSWERED` or `SCHEDULED_EXCHANGE` in the trace. Delivery alone
does not prove that a model used the information correctly. Compare the
answer with the original sources and the independent review.

### Completion policy

Choose **Collaborative Swarm** and **Autonomous** to see **Completion policy**.

* **Strict** is the default. Every requested worker must execute and complete.
  Controlled experiments always use this rule.
* **Accounted** lets the lead finish if a worker fails or reports a blocker
  after publishing a visible artifact, sending the lead a message or contributing
  an original packet delivered to the lead through an authorized relay before
  the final draft. The host requires an executed turn, a recorded stop reason
  and traceable contributions
  before the lead publishes its final answer. This tracks participation. It
  does not establish that a contribution was correct or useful.

The lead must cover remaining gaps, cite all completed exploration submissions
and pass independent review on its own final answer. Missing, cancelled,
active, paused and budget-exhausted workers do not qualify. The host records
the exceptions in the report and the `SWARM_COMPLETION_ACCOUNTED` event.
A failed worker remains failed. Continuing the same run preserves its policy
and leaves already accounted workers stopped.

For programming, select **Collaborative Swarm**, **Autonomous**, **Accounted**
and the Python sandbox. Leave explicit worker file assignments off. Specify
required files separately. The lead integrates the work and publishes the
program. A worker exception cannot replace required files, a passing full
test suite, independent source inspection, verifier tests and assertions, or
configured host acceptance checks. Changes to reviewed bytes require fresh
tests and review.

When the lead writes or edits a path owned by a blocked or failed direct
worker in Accounted mode, AAWF transfers that path through the normal file
assignment checks and records `STOPPED_FILE_RECLAIMED`. Other files stay
with their owners. Active workers keep their files. To retain existing Python
source, skip the write. A literal `KEEP` replacement is rejected in this mode.

While the team works, the lead sees active workers and open requests in
`coordination`. The lead can reply, ask another worker for a missing record
or wait for progress. Custom adapters must let the lead choose actions during
this phase. Waiting unconditionally until every worker stops prevents replies.

For evidence-packet tasks with a text deliverable, the OpenAI reviewer can
select numbered lines from the assigned draft. The host stores the original
quotes and checks them against that draft. Blank lines are skipped. Drafts
over 200 nonblank lines or with a line over 1,000 characters use literal
excerpts. The reviewer still decides whether the evidence supports each
requirement. After two consecutive report rejections of the same error type
the host warns the verifier. A third blocks that verifier without granting
approval. Inspect the last rejection before continuing.

Use Strict for explicit worker file assignments, formal investigation reports, work ledgers and
recovery workflows that require a submission from every worker. For a fixed
direct-peer team using the Python API, set `swarm_exchange` to `autonomous`
and `swarm_completion` to `accounted` in the task context to opt in.
Normal continuation cannot change the policy.

### Tracking autonomous requests

Choose **Autonomous** exchange to enable the tracker with either Strict or
Accounted completion. Tracking adds context to existing calls. A standby
follow-up can use an additional model call within the existing budget.

Each solver gets a `dependencies` section. `requests_to_you` lists incoming
questions and `your_requests` shows dependencies on teammates. The lead also
gets `peer_dependencies` with names and status only. Private peer text and
attachments remain between the original participants. Verifiers do not get
the tracker. The host rebuilds it from saved messages and delivery events on
restart. Each list shows up to ten entries, prioritizing outstanding items,
with a count of omitted entries.

For custom providers, send `message_agent` with type `QUESTION` or `REQUEST`,
or use `broadcast` with category `question`. Each broadcast recipient gets
a separate request ID. A question mark or common phrases such as
`please provide` can also flag a request. These heuristics can miss requests
or flag a rhetorical question.

Use `answer_request` to let AAWF route a reply. For a single open request
the only required argument is `message`. With several open requests, include
the `request_id` from `requests_to_you`. For example, send these arguments
with the actual request ID.

```json
{
  "request_id": "message_...",
  "message": "The signed register lists no restrictions for this time.",
  "response": "zero"
}
```

**Sharing default.** AAWF attaches the answering worker's complete assigned
packet to `answered` and `zero` responses. Set `attach_source` to `false`
to withhold it. An `unavailable` response omits the packet by default.
Normal message routes, byte limits and verifier isolation still apply.
The host rejects ambiguous, undelivered or already answered requests.
For an explicit correction use `message_agent` with `agent_id`, `reply_to`
and `response` as before.

When a worker finishes with a delivered, unanswered request from a still
active peer, the host can bring it back for one reply to the oldest eligible
request. This consumes one of its two standby opportunities. The original
submission stays final. The host reuses the request without resending it.
There is no automatic chain of follow-ups. No recovery starts after review
begins. Silence can still leave a dependency open.

- `pending_delivery` becomes `open` when the recipient gets the request.
- Use `answered` for a reported answer, `zero` for a supported zero, or
  `unavailable` when the answer cannot be established. Include the basis.
  A reply can show as `reply_sent` until delivered. A later linked reply can
  correct an earlier one. The lead sees private answers as `reply_reported`
  or `unavailable`.
- An unrelated message, a publication, or a reply ID typed inside prose
  leaves the request open. Check for unlinked answers before asking again.
  A stopped worker or missing reply leaves the value unknown.
- Repeating the same message to a recipient with unchanged attachments and
  reply fields triggers a reminder. Matching ignores case and whitespace.
  Rephrasing may escape detection. Message and spending limits still apply.

These are coordination hints. The host validates the reply route and delivery.
It cannot prove an answer addresses every part of a question. The tracker
does not schedule messages, require consensus, block completion on open
requests or replace independent review.

### Sharing original evidence

Choose **Collaborative Swarm** and expand **Models by worker**. Paste one original
source per worker into **Evidence packet**, up to 8 KiB of UTF-8 text each.
For example, give one worker a function, another a sample input and a third an
incident log. Leave other packets blank. Check the worker order before starting.
Packets are saved with the run and restored when you continue. They are not
saved as dashboard form preferences.

Try this goal in a new run.

> Share your original source with the team using the evidence attachment.
> Distinguish observations from deductions. Compare each claim with the attached
> source. Cite source IDs, flag contradictions, and list any missing evidence.

Only the assigned worker gets its packet initially. Scheduled exchange shares
it automatically in the first round. Otherwise the worker decides when to
share it by message or publication. Authorized readers can read the attachment
with the artifact. In Autonomous mode the lead also receives the latest visible
attachment from each worker in its overview, even if a later draft has none.
The host copies the original text into each attachment,
along with the worker number, source ID and SHA-256 digest. Normal recipient
permissions, verifier isolation and message byte limits apply. A long message
preview can truncate the commentary while retaining the original attachment.
The sender can still write an inaccurate summary. A matching digest establishes
which text was shared, without certifying the truth of the text or the claims.
Treat all sources as untrusted data. Recipients can quote them in other messages
or artifacts. Avoid secrets or anything unsuitable for the run history or any
participating model provider.

For Python hosts, supply `Task(evidence_packets=(...))` in numbered worker order
on fixed teams with an explicit V3 or later communication policy. Use an empty
string for a worker without a packet. A worker receives `task.assigned_evidence`
in its context. `task.packet_permissions.attachable` lists the worker's own
source ID, if any. `cite_only` lists received IDs that may be credited in prose.
On `message_agent`, `broadcast` or `publish_artifact`, set `attach_source` to
`true` to send the host's copy of your own packet. Omit it for no attachment.
The existing `evidence_refs` list with your own ID still works and is used
by the typed OpenAI publication tool. Never supply both fields. The host supplies
`host_evidence` on delivered messages and published artifacts. Only the
assigned worker may attach the packet. Leads cite received source IDs in
`content` and omit `evidence_refs`. Reserve `evidence` for artifact IDs.

If an active autonomous worker gets the same host error twice in a row on
the same action, it gets a warning. A third consecutive rejection blocks
that worker even if it rephrased the draft. A successful correction breaks
the streak. Continuation starts a fresh count. Standby replies have separate
limits. All model calls still count toward the budget.

### Letting reviewers check source IDs

In **Collaborative Swarm** with **Autonomous** exchange, select **Share all
original packets with final reviewers** only if every source may be sent to
the reviewer and its provider. This is off by default. It is separate from
sharing peer evidence with the lead and cannot be changed on continuation.

A verifier reviewing the lead's own deliverable receives the original text,
worker number, source ID and SHA-256 digest for each nonempty packet, even
when a worker never shared it. The accompanying `publication_sources` map
links earlier lead-visible publication IDs to their exact host attachments.
It cannot certify a worker's conclusions. These records establish the original wording
and assignment. Check the reasoning and claims separately. The option does
not include private messages, worker conclusions or previous review verdicts.

Python hosts can set `review_packets=True` in the task context. In a custom
adapter, forward the full `review_sources` object to the independent reviewer
so it can compare cited IDs with the records.

### Getting peer evidence to the lead

In **Collaborative Swarm**, choose **Autonomous**, enter the workers' evidence
packets and enable **Share peer evidence with lead**. Leave it off when a
private attachment should stay between its original participants. This
setting also authorizes sending the original to the lead's model provider.
It is off by default and cannot be changed by continuing a saved run.

After a worker receives an original attachment from its owner, the host can
copy that packet into the lead's next overview. This works even if the owner
has stopped. The lead sees the original, without the private conversation.
A quoted ID, an unread message or an unshared packet cannot authorize the
copy. The host checks both routes. Each extra delivery counts once against
the message and byte limits. If the limits prevent retrieval, the overview
reports `communication_limit`. Direct deliveries and published attachments
remain available independently.

Python hosts can set `Task.context["relay_evidence"]` to `True` at creation
for an autonomous direct-peer team with visible agents and evidence packets.
Look for `SOURCE_RELAY_DELIVERED` in the audit trail. `SOURCE_LINEAGE` links
each cited full source ID to assignment, message delivery, artifact access
or a relay. It records unsupported references separately. Receipt and citation
alone cannot establish that a claim follows from its source.

For autonomous packet tasks the lead's publication result includes
`citation_readiness`. When `missing` contains IDs, inspect the latest overview,
request the originals or publish a corrected draft within the remaining
budget. The host still checks the submitted draft before independent review.
A ready result covers full source IDs only. Reviewers must still assess
the facts and conclusions.

### Automatic quote checks during review

When an evidence-packet team requests independent review of a text artifact,
AAWF checks the exact candidate before recording an approval.

- Full host source IDs cited in the text must belong to the author or come
  from messages, artifact reads, authorized relays or overview attachments delivered to that
  author. A bad ID goes back to the producer.
- Every passing criterion requires one to eight verbatim excerpts from the
  assigned artifact's content. The host checks each excerpt separately,
  including punctuation and case. The title, other drafts, worker notes and
  source packets cannot fill a gap in the memo.
- A mismatched quotation goes back to the same verifier for correction. No
  verdict is recorded from that request. If the candidate lacks the required
  statement, the verifier should mark it failed or unverified. The lead can
  publish a new version and request a fresh review. The normal budget, turn
  and lifetime agent limits still apply.
- Open the report checklist to see the matched excerpts alongside the
  verifier's explanation. Matching text establishes that the wording exists.
  The reviewer still judges relevance, completeness and factual accuracy.

Custom reviewers should honor `target_quote_policy` and include a
`target_quotes` list on every criterion. Use an empty list for an omission.
Keep citing the verifier's independent evidence artifacts. Structured program
and research submissions retain their specialized checks. For a release memo,
choose a text deliverable and put each release requirement on a separate line
in the success criteria.

### Local CLI example

For local inference, start your local Ollama daemon and install a suitable model. The CLI's tested local path is single-agent artifact delivery:

```powershell
python -m aawf run "Publish a one-sentence explanation of a checksum." --single --provider ollama --model qwen2.5:7b --max-cost 0 --timeout 240 --output runs/local-checksum
```

| Limit | CLI setting | Effect |
| --- | --- | --- |
| Dollars and tokens | `--max-cost`, `--max-tokens` | Cumulative ceilings shared by the team. A conservative reservation must fit before a call starts. |
| Available agents | `--max-agents`, `--worker-slots`, `--verifier-slots` | Lifetime capacity. Completed agents have used their slots. |
| Parallel turns | `--solver-limit` | Concurrent lead and worker turns. |
| Time and turns | `--timeout`, `--max-steps` | Active task seconds and model turns per agent. |
| Response size | `--max-output-tokens` | Per-call ceiling. Reasoning can use output tokens. Raising this limit also increases the reservation. |
| Malformed responses | `--max-action-retries` | Zero to five additional attempts. Each uses time, a turn and budget. |
| Finishing allowance | `--completion-reserve-percent` | Protects a fraction of tokens and cost for integration and review. |

Ordinary CLI `run` defaults include five agent slots, 200,000 total tokens, 120 active seconds, 60 steps per agent, 2,048 output tokens per call and a USD 5 cap. GUI and benchmark defaults differ. Set an explicit cap and inspect a preview. A cap is neither a price quote nor a completion guarantee. A request can reach the provider before a connection fails; uncertain usage remains visible in the run.

## Building and repairing software

1. Start Docker with Linux containers. Run `docker pull python:3.12-slim` and then `python -m aawf sandbox-check`.
2. Select **Build & test a Python program**. Name the source, tests and README you expect. Use the standard library, or prepare an approved package profile with `python -m aawf sandbox-prepare --profile yaml` or `--profile versions`. Select the same profile on the run.
3. For a fixed team, assign disjoint writable files. Give the lead integration responsibility. Optional numbered worker briefs can convey a customer spec or test case, with a separate choice to share it with reviewers. CLI settings include `--worker`, `--worker-files`, `--worker-brief` and `--review-brief`.
4. Check executed tests, independent assertions and the reviewed source version. After the run stops, **Files → Download project ZIP** gives you the program. Unzip it and follow its README.

```powershell
python -m aawf run "Build a CLI that totals expenses by category from UTF-8 CSV. Include runnable instructions and tests." --python-sandbox --required-file expenses.py --required-file test_expenses.py --required-file README.md --acceptance "Test quoted categories and empty input" --max-cost 1 --timeout 300 --output runs/expenses
```

Agents save deliverable files into the workspace. Test execution uses disposable offline containers. Runtime-only files disappear between calls. SQLite SQL queries and AWK scripts can also be saved, exercised and exported through this profile. Agents can write Tkinter source; ask for headless logic tests and a separate checklist for manual window testing. Approved dependencies include PyYAML and Python release-version handling. Arbitrary package installation and desktop display are outside the built-in environment.

A host acceptance profile such as `release_sort_v1` runs checks against a predefined contract. Select one only when the task implements that contract. An unrelated profile can correctly reject a program that satisfies your own goal. [Sandbox details](python-sandbox.md) · [Host acceptance](host-acceptance.md)

### Automatic recovery in programmed swarm workflows

A Python adapter can opt into `aawf.program_recovery.review_program` after
the integrated project passes its initial suite. This is the workflow used by
the warehouse experiment. The GUI's ordinary lead still manages its own
repair checklist.

Set `max_repairs` from 0 to 5 (default 2). Zero stops on the first rejection.
Allow one verifier slot initially plus one for each possible revision, with
matching lifetime agent slots. Model calls, tool calls, time and cost remain
subject to the original shared budget. A malformed plan or failed retest
uses an attempt. The count limits proposals in this loop, not provider
transport retries, which have a separate budgeted limit.

The lead receives failed and unchecked requirements, findings, current files
and any failed retest output. It can replace explicitly permitted files and
add a separate regression test. Existing test files are protected. A bad
expectation in a protected test can therefore require a separate review.
The controller checks a new program snapshot, verifies evidence for each
repair note and requires a fresh independent pass. An exhausted limit, missing
report or unavailable reviewer slot cannot grant approval.

### When the test itself looks wrong

First compare the failed expectation with the original requirement. Save the
failure and the previous source before changing anything. If the requirement
is ambiguous, ask for clarification. A mismatch alone cannot tell you whether
the code or the test is wrong.

Python adapters can opt into [independent expectation review](repair-coordination.md#challenging-a-generated-expectation).
For example, a generated test might expect 0 for a raw reading of 0. If the
commissioned formula is `125 * raw - 375`, the correct expectation is -375.
An isolated review call can cite that rule and explain the calculation.
The host records the original, the failed run and the ruling in a
`test_challenge` artifact before applying a permitted correction and retesting.
The final verifier still checks the whole submission. A declined challenge
leaves the test intact. There is no dashboard switch for this feature.

### Start from existing code

Use **Start from an existing project** to select and preview input files. Agents work in a confined copy. **Changes** shows the diff, including added and deleted paths. Download the changes ZIP for review or the full project ZIP for the entire working copy. For a public GitHub repository, `project-fetch` can fetch explicitly named files at a full immutable commit SHA.

```powershell
python -m aawf project-preview ./my-project --file calc.py --file test_calc.py
python -m aawf run "Repair rounding and add a regression test" --python-sandbox --project-dir ./my-project --project-file calc.py --project-file test_calc.py --output runs/rounding --max-cost 1
python -m aawf changes runs/rounding --output rounding-changes.zip
python -m aawf project-apply rounding-changes.zip ./my-project --file calc.py
```

The last command previews one change. To apply it, review the diff and repeat with `--confirm DIGEST_FROM_PREVIEW`. Each file is a separate choice. For interactive approval of agent writes *inside* a CLI workspace, use `--approve-file-changes`. The terminal shows the proposed action and prior hash. [Import and export instructions](project-inputs.md)

## Research and reference documents

For document work, use **Shared reference documents**. Supply up to four UTF-8 `.md`, `.txt`, `.rst` or `.tsv` files totaling up to 16 KiB. All agents, including independent reviewers, can see them. Selected materials are saved with the run and may be sent to the configured provider.

For public research, open **Read-only web research**. Supply starting HTTPS URLs and any extra exact hosts you approve. List research questions separately and number their required details. Ask for source IDs and line citations. AAWF saves extracted source snapshots so you can inspect the passages the agents actually read.

```powershell
python -m aawf run "Write a short reference on Python JSON decoding." --web-url https://docs.python.org/3/library/json.html --research-question "Which inputs does json.loads accept?" --research-requirement "1: Identify supported input types" --web-requests 12 --max-cost 1 --timeout 300 --output runs/json-reference
```

Enable **Brave Search** when agents need to discover pages. Configure the key, enable search for the run and approve the hosts. CLI controls are `--web-search`, `--web-host` and `--web-searches`. Each search consumes the search, HTTP and dollar allowances. Redirects, failures and robots checks also consume HTTP requests. Snippets help discover sources; a retrieved page provides citation evidence. Use **Report → Save source snapshots** to export line-numbered material. To check the connection, `python -m examples.brave_smoke` runs one real scoped search without an LLM call. [Web setup](web-research.md) · [Evidence and review](research-evidence.md)

## Reading and saving results

In **Saved runs**, search by words from the goal. **Next** and **Previous** page through 25 matches. Select a run to open it. Select an agent to filter its activity. The report covers the whole team.

| Your question | Where to look |
| --- | --- |
| What did the team deliver? | **Report** for a readable summary, worker contributions, artifacts, review findings and open questions. **Result** for the machine-readable completion record. Check the status before using a partial result. |
| Why is a worker waiting? | **Timing** shows model calls, tools, waits, solver-slot contention and recorded wake reasons. **Timeline** shows the sequence of actions and failures. |
| Did workers help each other? | **Messages** shows who sent what to whom. **Artifacts** shows what was published. The collaboration report and programming scorecard help trace peer reads, revisions and which files reached the final deliverable. |
| Was this requirement checked? | **Verification** shows the verdict, cited evidence and outstanding requirements. Distinguish a model's inspection judgment, an executed test and a host acceptance check. Match the check to the final revision. |
| What remains to be done? | **Progress** shows host work cards when enabled. Check blocked agents, review findings and open questions in **Report**. |
| How can I reuse the result? | **Files** exports the project ZIP. **Changes** exports imported-project differences. **Report** saves HTML or Markdown. **Download trace** preserves the interactive offline view. |

A dashboard run typically lives under `runs/gui_<id>/`. Keep the entire runs directory for operational backup, including its request-receipt database. A saved run includes the SQLite trace and workspace, a JSON result, and generated views. For sharing, choose the smallest useful export: program ZIP for a user, memo for a release manager, trace for an investigator. The trace can contain goals, file contents, tool results and messages. Review it before sharing.

The report's **Run settings** records requested and actual teams, per-session model settings and budgets. Export the settings JSON and keep the original inputs when repeating an experiment. Running the same prompt twice can produce different designs. To regenerate an offline view from an existing database:

```powershell
python -m aawf trace runs/demo/trace.sqlite --output runs/demo/review.html
```

A passing verifier records an independent judgment. A passing host check establishes the behavior covered by that check. Neither establishes every claim in a handoff. For important decisions, open the selected artifact and find the exact evidence for each release condition. A model's reported confidence is not a calibrated probability. [Scorecards and collaboration reports](collaboration-reporting.md)

## When a run stops

| What you see | What to do |
| --- | --- |
| Active, but little visible movement | Inspect **Timing** and **Timeline**. A named wait, an outstanding model call and an agent waiting for a solver slot need different responses. |
| Paused for budget, turns or time | Select the saved run and **Continue run**. Set a new **total** limit. If it has used 0.30 and you set 2.00, it has 1.70 left. Time spent paused is excluded from active runtime. |
| Blocked by review or missing evidence | Read the verifier's actual finding. Supply a specific clarification or enable a supported missing capability on continuation. A corrected candidate needs fresh review. |
| Files were written just before a crash | Reopen the same runs root. For supported shared and private writes/edits, the host reconciles saved intent with the observed file or database state. Conflicting evidence can leave the run interrupted for inspection. |
| **Settle pending call** appears | Identify the exact call. Use known provider totals and a reference when available, or charge its full reservation as uncertain. Settle each outstanding call once, then continue if eligible. |
| “Team requires more slots” | Count lead, all fixed workers and the verifier pool. Increase lifetime slots or reduce the team. Changing concurrency alone cannot satisfy this check. |
| Docker unavailable or GUI behavior untested | Run `sandbox-check`, verify Docker's Linux engine and selected image/profile, then refresh. For a desktop app, execute the manual GUI checklist on a machine with a display. |
| A useful draft exists but the run failed | Export the partial report or files and inspect what was actually tested. A draft, failed review and accepted final are different outcomes. |

Use **Draft team follow-up** for an editable continuation note. Preserve completed workers, earlier reviews and cumulative charges by continuing the same eligible run. **Start live run** creates a new task. Some ambiguous interruptions cannot safely resume. For a clean stop, pause first and wait for the checkpoint. [Detailed continuation runbook](continuation.md) · [File recovery and durable requests](architecture.md#durable-lifecycle-controls)

## Using AAWF from another program

A trusted application on the same machine can submit work to the running dashboard. Use the versioned local HTTP contract, the dashboard session token in `X-AAWF-Token` and JSON request bodies. For example, submit this free demo envelope to `POST /api/v1/runs`:

```json
{"version":1,"task":{"request_id":"guide-demo-001","kind":"demo"}}
```

Save the returned run ID. Retrieve the settled result with `GET /api/v1/runs/{run_id}/result`. A 409 can mean the result is still active or unsettled. For a lost start acknowledgment, retry the identical payload with the same request ID; the host returns the original run handle across restarts. Use a new ID for a genuinely new request. The result exposes status, artifacts, open questions, usage, reviews and host checks.

For narrower permissions, a host can register a scoped local caller with its own token, workspace, run count and budget grant. For embedding in Python, construct a `Task`, `Budget`, provider and `Controller`, supply a store, and await `controller.run()`. A host can register tools, permissions, approval callbacks, custom context and deterministic acceptance checks. Use a fresh controller per task and trusted plugins. The default dashboard serves one active local run at a time; the agents within it can work concurrently. Remote multi-user hosting remains optional future work. [Request and result formats, lifecycle operations and scoped caller example](architecture.md#local-task-and-result-contract-v1)

For a mixed team from another app, have the host enable `allow_swarm` and
name the available models. The caller chooses aliases for individual workers
and roles. See [the scoped swarm example](architecture.md#swarm-settings-for-scoped-callers)
for a three-worker Autonomous run with Accounted completion.

### Headless local service

Building an app? The [integration developer guide](integration-guide.md)
walks through submission, safe retries, callbacks and budget recovery with
runnable Python, HTTP and MCP examples.

Run AAWF as a local process for one trusted caller without a browser.
The service accepts one active job at a time. Agents within a job can
work concurrently. It binds only to `127.0.0.1` and serves the versioned API.
There is no dashboard, provider-key editor, remote access or automatic startup
at login. After installation, `aawf-serve` accepts the same flags as
`python -m aawf serve`.

**Try it free.** Run these commands from the same project directory.
Initialize once, then start the process.

```powershell
python -m aawf serve --init
python -m aawf serve
```

The first command creates `data/service/service.json` and a random
`data/service/caller.key`. It refuses to replace existing settings.
Keep the directory private to your OS account. Give the calling app only
its token and port. The token permits access to this caller's runs.
Never commit or paste it into a goal. Demo mode accepts only scripted
demo submissions and starts with a lifetime allowance of ten demos.

In a second terminal run `python -m aawf serve --check`. The authenticated
response shows readiness, mode, activity and a per-process identifier.
It checks the listener without spending money. It does not test provider
billing, Docker availability or remaining quota. Try this in Python from
the project directory.

```python
from pathlib import Path
from aawf import AAWF

token = Path("data/service/caller.key").read_text().strip()
client = AAWF(token, port=8766)
print(client.health())
run = client.demo(request_id="first-service-demo")
print(run.run_id)
print(run.wait(timeout=30).summary)
```

Use `python -m aawf serve --stop` from the second terminal or press Ctrl+C
in the first. Wait for the service to exit before restarting. Shutdown closes
the listener and requests a pause for active work. Interrupted calls may
carry uncertain usage. On restart use the same directory and
`client.attach(run_id)` to inspect status. A paused live run needs explicit
`resume()`. Scripted demos cannot resume. Repeating an identical submission
with its original request ID returns the saved handle.

**Configure live work.** Create a separate directory and token. Supply the
usual OpenAI model, price and key settings first. These commands initialize
and launch a live host on port 8767. Starting it makes no model calls.
Submitting a live task can spend credit.

```powershell
python -m aawf serve --init --live --service-dir data/live --port 8767
python -m aawf serve --service-dir data/live --env-file .env
python -m aawf serve --service-dir data/live --check
python -m aawf serve --service-dir data/live --stop
```

Run the last two commands in another terminal. Use the same `--service-dir`
for every management operation. By default live mode permits one lifetime
run with a cumulative [amount omitted] ceiling, six agent slots, swarm configuration and
artifact-only access. With the service stopped, edit `grant` in
`service.json` to change `max_runs`, `budget`, `allow_swarm`, `allow_files`,
`allow_python`, `worker_catalog` or `role_catalog`. Python requires both file
and Python grants plus the sandbox. [Model alias examples](architecture.md#swarm-settings-for-scoped-callers)
use the same grant fields. Keep provider credentials in the host environment
or its selected .env file. Restarting preserves lifetime counts and receipts.
Choose a separate private directory and port per caller.

**Windows background operation.** After initialization, this PowerShell
example starts the demo host in a hidden process and records the process
handle. Check readiness before submitting work. Use the final commands when
you want to stop and wait for the process to exit.

```powershell
$service = Start-Process -FilePath (Get-Command python).Source -ArgumentList '-m','aawf','serve' -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -PassThru
python -m aawf serve --check
python -m aawf serve --stop
$service.WaitForExit()
```

If startup is still in progress, retry the check. If it continues to fail,
run the launcher in the foreground to see configuration or port errors.
Avoid forcing termination during active work.

### Application callbacks

Use this when a local app should wake up after a run settles. The headless
service delivers events for jobs submitted through its HTTP API, SDK or MCP
adapter. Standalone CLI and dashboard jobs use separate storage. Delivery is
off by default. One service directory supports one local receiver.

**Try a free demo.** From the repository root, use a separate demo directory
so your existing service and live budget stay untouched. Choose unused ports.
Run these commands once, leaving the receiver running in this terminal.

```powershell
python -m aawf serve --init --service-dir data/notify-demo --port 8768
python -m aawf callbacks --init --service-dir data/notify-demo --port 8770
python -m examples.callback_receiver --key data/notify-demo/callback.key --inbox data/notify-demo/inbox.sqlite
```

In a second terminal start the service.

```powershell
python -m aawf serve --service-dir data/notify-demo
```

In a third terminal submit a scripted job. No model key is needed.

```powershell
python -c "from pathlib import Path; from aawf import AAWF; print(AAWF(Path('data/notify-demo/caller.key').read_text().strip(), port=8768).demo(request_id='notify-demo-01').run_id)"
python -m aawf callbacks --service-dir data/notify-demo
```

The receiver prints the matching run ID, `run.completed` and an event ID.
Check the counts again after delivery. Repeating the same submission returns
the same run without another notification. Use a new request ID for a new job.
Stop the service with `python -m aawf serve --stop --service-dir data/notify-demo`
and press Ctrl+C in the receiver terminal.

**Connect your own app.** For an existing service, skip service initialization.
Use `python -m aawf callbacks --init` with that service's directory and your
receiver port. Restart the service when idle. The host reads `callbacks.json`
at startup. Set `enabled` to false to disable delivery or change `max_attempts`
from the default 4 to an integer from 1 through 6. Keep the directory private.
Give a notification-only receiver just the separate `callback.key`. An app
that also fetches reports needs its own authorized service access.

Handle `POST /aawf/events` on 127.0.0.1. Follow the
[Python receiver](../examples/callback_receiver.py) to verify the signed bytes,
save each event ID once and acknowledge duplicates. Acknowledging means the
event is safely stored. Do slower processing from the saved inbox.

| Status | Suggested app response |
| --- | --- |
| `completed` | Check `verified` and retrieve the report with `client.attach(run_id).result()`. |
| `paused` | Inspect usage and `budget_pause`. Ask before raising limits. |
| `blocked`, `partial` | Inspect the saved work and unresolved questions. |
| `failed`, `cancelled`, `interrupted` | Check the latest status and any uncertain usage before deciding how to proceed. |

`waiting` counts launches awaiting outcomes. `pending` means a notification
awaits delivery or retry. `delivered` records acknowledgments. For `exhausted`,
check the receiver's inbox and query the service for any missed results.
`other_destination` counts records for another key or port. Restoring those
settings can reactivate unfinished deliveries. See the
[callback contract](architecture.md#application-callback-contract) for timing and signing.

### Connecting an MCP client

An assistant that supports local MCP over standard input and output can
launch the adapter as a subprocess. The [headless service](#headless-local-service)
owns spending, tools, agent permissions and persistent state. The MCP adapter
makes short local API calls. Closing the assistant leaves accepted runs on
the host. A client that only accepts an HTTP MCP URL needs a different
transport. The headless HTTP port speaks AAWF's API.

**Free first run on Windows.** From the repository, create a Python environment
if needed, install the optional extra and initialize a dedicated demo service
once. Keep the last command running in its terminal.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[mcp]"
.\.venv\Scripts\aawf-serve --init --service-dir data/mcp-demo --port 8768
.\.venv\Scripts\aawf-serve --service-dir data/mcp-demo
```

In another terminal run the [example client](../examples/mcp_demo.py).
It discovers tools, submits a free scripted job, polls the run and prints
a verified summary and report excerpt. The default ID reuses the same demo.
Use a new `--request-id` for another run.

```powershell
.\.venv\Scripts\python -m examples.mcp_demo --service-dir data/mcp-demo
```

**Client registration.** Use the following structure if your client takes
an `mcpServers` object. Replace both <AAWF_ROOT> placeholders with the absolute repository path. Other
clients may have separate command and arguments fields. On Linux and macOS
use the launcher in `.venv/bin`. The adapter reads the local token itself.
Keep the key out of prompts, arguments, client configuration and version control.

```json
{
  "mcpServers": {
    "aawf-demo": {
      "command": "<AAWF_ROOT>/.venv/Scripts/aawf-mcp.exe",
      "args": ["--service-dir", "<AAWF_ROOT>/data/mcp-demo"]
    }
  }
}
```

Ask the connected assistant to check AAWF health, start one scripted demo
using request ID `assistant-demo-001`, save the run ID and summarize the
verified result with the number of agents and cost. Stop the host when
finished with `python -m aawf serve --service-dir data/mcp-demo --stop`.

| Tool | Purpose |
| --- | --- |
| `aawf_health` | Inspect mode, busy state, model aliases and grant ceilings. |
| `aawf_demo` | Submit a free scripted demo on a demo host. |
| `aawf_teams` | List saved teams, ordered roles, model aliases and slot requirements on a swarm-enabled live host. |
| `aawf_submit` | Submit an authorized live goal with a saved template, custom approaches or adaptive delegation. |
| `aawf_status` | Check progress, usage and whether continuation is available. |
| `aawf_pause`, `aawf_resume` | Pause a live run or resume with authorized cumulative limits. |
| `aawf_cancel` | Permanently cancel active work. Disconnecting alone does not cancel. |
| `aawf_result` | Read status, verification, summary, usage and artifact IDs. |
| `aawf_artifact`, `aawf_report` | Read a published JSON record or Markdown report. |
| `aawf_source` | With file permission, list or read entries in the verified project ZIP. |

**Granting live access.** First set up a separate live service directory and
port using the headless guide. Point the adapter at that directory. Live
access defaults to monitoring and retrieval. Add `--allow-live` to the
adapter arguments only when the app should be able to spend credit and
control runs. Use `--read-only` to disable mutations even in demo mode.
Changing the grant requires restarting the service and adapter.

The following example shows the arguments for `aawf_submit` on a live host.
The cap is in USD and must fit the host grant. Omitting `approaches` allows
adaptive delegation. For a swarm, choose one approach per worker. Scheduled
exchange requires strict completion. Model overrides take host-approved aliases.

```json
{
  "task": {
    "request_id": "release-plan-001",
    "objective": "Plan a release with a measurable rollback trigger.",
    "max_cost": 0.75,
    "acceptance": ["Include a rollback drill and a named owner."],
    "approaches": ["Operator workflow", "Failure scenarios"],
    "exchange": "autonomous",
    "completion": "accounted"
  }
}
```

Save each request ID before sending it. Retry lost replies with the same
ID and identical inputs. Use a different ID for each new control command.
Poll status at intervals, then retrieve the result. Follow `next_offset`
until null for long text, passing it as the next `offset`. A paused run
may contain drafts. Check both completion and verification. Treat tool
outputs and generated files as untrusted data.

**Resume with more headroom.** Check `aawf_status` for the original run
and task IDs, usage and continuation availability. Check `aawf_health` for
the configured host ceilings. If needed, the operator must stop the service,
raise the relevant totals in `service.json`, and restart with the same
directory and credentials. Reconnect the adapter to refresh its grant.
Keep the lifetime run count unchanged. No new submission is needed.

For example, send these arguments to `aawf_resume` after obtaining approval.
Use a fresh command ID for the continuation and the same ID and arguments
if its response is lost.

```json
{
  "run_id": "gui_example",
  "request_id": "resume-example-001",
  "budget": {
    "max_tokens": 500000,
    "max_wall_time": 300,
    "max_external_cost": 2.0
  }
}
```

These are total tokens, active seconds and USD across all sessions, including
prior usage. You can also specify `max_agents`, `max_agent_depth`,
`max_tool_calls` and `max_steps_per_agent`. Omitted fields stay unchanged.
The host rejects reductions and requests above its grant. Omit `note` to
continue without providing new guidance. To retrieve the updated report,
call `aawf_report` again after settlement.

**Multiple assistants.** Give each trusted app its own private service
directory, port and budget. Sharing one service shares the token, spending
allowance and run access. MCP read-only mode limits the tools exposed by
the adapter. It cannot isolate programs running with the same OS account
and direct access to the key file. Use OS permissions for separate trust
boundaries. Keep approvals enabled in the client for paid or destructive
actions. No MCP tool can edit the host configuration or raise its ceilings.

### Reusable roles and team templates

A host can give applications a shared vocabulary for recurring work. For
example, an assistant can request the **investigation** team and supply a
new objective and three records. The service supplies the same ordered worker
briefs and verifies the approved model routes each time.

**Create a library.** Use an initialized live service directory with
`grant.allow_swarm` enabled. From the project directory run the first command
once. Run the second after editing the library. Both commands are offline.

```powershell
python -m aawf teams --service-dir data/live --init
python -m aawf teams --service-dir data/live
```

The first command creates `data/live/teams.json` without overwriting existing
work. Start or restart the updated service and MCP adapter after upgrading
AAWF. The host reads library edits on discovery and on each new submission.
Changes to `service.json` still require a restart.

| Starter template | Layout | Ordered worker roles | Lifetime agent slots |
| --- | --- | --- | --- |
| `investigation` | Autonomous swarm with Accounted completion | Evidence analyst, critical reviewer, operations planner | 6 including two review slots |
| `release-plan` | Coordinated team | Operations planner, critical reviewer | 4 including one review slot |

The critical reviewer is a worker who can challenge the plan. A separate
verifier judges the final submission. Worker numbers stay stable within a run.
Use the listed order for evidence packets or numbered assignments. Swarm
workers receive the full goal and their own approach. Coordinated team
workers receive their own subtask with the shared goal in context.

**Edit a library.** This example uses the optional aliases `local` and
`primary` from the [scoped grant example](architecture.md#swarm-settings-for-scoped-callers).
Remove the `model` and `role_models` fields to inherit host defaults.

```json
{
  "version": 1,
  "roles": {
    "planner": {"name": "Release planner", "brief": "Describe rollout and rollback steps."},
    "tester": {"name": "QA specialist", "brief": "Identify failure modes and check recovery.", "model": "local"}
  },
  "teams": {
    "launch": {
      "layout": "swarm",
      "workers": ["planner", "tester"],
      "exchange": "autonomous",
      "completion": "accounted",
      "max_active_solvers": 2,
      "verifier_slots": 1,
      "role_models": {"lead": "primary"}
    }
  }
}
```

Use distinct role IDs in each roster. Reuse a role across teams by listing
its ID in each. For `layout` set to `team`, omit `exchange` and `completion`.
Scheduled exchange requires strict completion. The service validates the
whole library. Correct any rejected entry before submitting a template.
Keep credentials, private evidence and task-specific data out of briefs.
Agents can see assignment text and it appears in saved run records.

**Select a team.** In MCP, call `aawf_teams`, then pass a template name to
`aawf_submit` on an authorized live connection. This example can spend credit.

```json
{
  "task": {
    "request_id": "investigation-001",
    "objective": "Evaluate the provided dispatch records and explain conflicting totals.",
    "template": "investigation",
    "evidence_packets": ["Opening stock 20. Counted 15.", "Six items dispatched.", "One dispatched item returned."],
    "max_cost": 0.75
  }
}
```

In Python, use the [SDK](#simplified-python-sdk) connected to that service.

```python
print(client.teams())
run = client.submit("Prepare a rollback checklist for a desktop app update.",
                    template="release-plan", request_id="release-check-002",
                    budget={"max_external_cost": 0.75})
```

Template selection is available through the scoped service, SDK and MCP.
The browser dashboard still uses its existing manual team controls. Callers
can set goals, acceptance criteria, inputs and lower budgets. They cannot
combine a template with replacement worker briefs, model choices, a preset
or exchange settings. If the resolved team changes, a retry with the same
request ID can be rejected as a conflict. Reconnect to the original run ID
to continue. A paused run retains its saved assignments and model routes.
Current grants still apply on resume.

### Simplified Python SDK

From a checkout, run `python -m examples.sdk_demo` for a free self-contained
example. It starts a temporary local host, runs a scripted task and saves a
Markdown report and numbered JSON artifacts under a new folder in `runs/`.
The temporary host and demo trace close when the example exits.

For your own application, install the project with `python -m pip install -e .`
in its Python environment. Use a running dashboard or a
[scoped caller host](architecture.md#scoped-local-callers). In this example
`AAWF_CALLER_TOKEN` is a private environment variable set by your application
to the token issued by that host. It is separate from provider API keys.
Port 8766 is the example scoped host. The dashboard defaults to 8765.

The following example **uses the host's model budget**. It requires a swarm
grant and five lifetime slots for one lead, two workers and two reviewers.

```python
import os
from aawf import AAWF

client = AAWF(os.environ["AAWF_CALLER_TOKEN"], port=8766)
run = client.swarm(
    "Assess release readiness and propose a rollback drill.",
    ["Look for data-loss risks", "Plan a recovery rehearsal"],
    completion="accounted",
    budget={"max_external_cost": 1.00},
    request_id="release-check-001",
)
print(run.run_id)
result = run.wait(timeout=300)
print(result.status, result.summary, result.cost)
if result.status == "completed" and result.verified:
    result.export_artifacts(run.run_id)
    run.export_report(f"{run.run_id}/report.md")
else:
    print(result.open_questions)
```

- **Submit** with `client.submit(goal, **settings)` for standard v1 settings.
  `client.swarm(goal, approaches, ...)` defaults to autonomous exchange and
  strict completion. Choose `exchange="scheduled"` for scheduled exchange.
  Pass `worker_models`, `role_models` and `team` settings as granted by the host.
- **Retry safely.** Save a unique request ID before sending a task. Reuse it
  only for an identical retry, including after a lost reply. A fresh ID can
  launch another paid task. Omitted IDs are generated for each call.
- **Reconnect** with `client.attach(saved_run_id)` on the same host. Use
  `run.status()` for progress or `run.result()` for immediate retrieval.
  `run.wait()` polls until settlement, including pause, block, partial delivery,
  cancellation or failure. A polling `TimeoutError` leaves the run active.
  Each HTTP request has its own `request_timeout` (10 seconds by default).
- **Control** with `run.pause()`, `run.resume(note="...", budget={...})` or
  `run.cancel()`. Each accepts a separate `request_id` for retries. Wait for
  settlement after a control request. Budget changes are cumulative.
- **Inspect** the typed `RunResult` for `usage`, `agents_used`, `reviews`,
  `open_questions`, `host_acceptance`, `evidence` and `artifacts`. Incomplete
  results can include drafts. Check both status and verification before use.
  `UnsettledRun` means an audited result is unavailable. Inspect the host
  before resubmitting. `LocalAPIError.status` gives the HTTP error code.
- **Save** one published artifact with `run.export_artifact(id, path)` or
  all returned records with `result.export_artifacts(new_directory)`.
  Use `run.export_project("project.zip")` for actual source from a verified
  program. The host rejects changed source or an unavailable final manifest.
  Exports require new destinations and never execute downloaded code.

### Reuse findings from earlier agents

Use the private lessons library to record an incident or discovery, what happened, supporting evidence and advice. Run `python -m aawf lessons --library data/my-project search` to find entries. Use the library's `add`, `show`, `review` and `export` subcommands to record and check one. Export a reviewed entry as Markdown and explicitly attach it to a future task. This gives a team reusable experience with a known source and keeps unrelated histories separate.

## Running experiments

AAWF can also answer questions about the harness itself. Write the scoring criteria before running the candidates. Keep source material, goal, model, effort and spending ceilings comparable. Save the initial positions if you want to distinguish a changed verdict from confirmation. Record failures, partial results, time, cost and uncertainty alongside correctness.

| Question | Starting point |
| --- | --- |
| Does the controller coordinate and stop as designed? | `python -m aawf demo` or `python -m aawf eval --ablations --scaling`. Default scripted fixtures are free and deterministic. |
| Do different teams actually deliver working programs? | `eval-programs` uses host-owned Docker checks and an explicit aggregate cap. Use `--plan` with the selected matrix and limits before funding live runs. |
| Do reviewers falsely approve bad work? | `eval-reviews` and `eval-research-reviews` exercise programming and citation controls. Inspect a command's help for case, provider and cap options. |
| Can many workers handle independent inputs? | `python -m examples.partitioned_scale --large-pair --output runs/large-control` runs a free 16/32 comparison. The optional live variant uses GPT-5.4 workers and a scripted merge. |
| Did worker advice survive synthesis? | `python -m examples.csv_release_decision --dispositions --output runs/release-control` exercises the free workflow. With `--live` it funds a fresh swarm and memo-only review. `--replay-from` can isolate lead synthesis using an audited earlier handoff. |
| Which other workloads have controls? | `python -m examples.task_families` lists reasoning, debugging, research, programming and writing cases. Inspect each case before selecting Docker or a live provider. |

Use a new output directory for each study. A controlled experiment preset configures one organization; an evaluation runner can compare multiple runs. The CSV suggestion appendix and the 16/32 scaling protocol belong to their benchmark scripts. To get a suggestion appendix in an ordinary task, request it in the goal and acceptance criteria. [Architecture and measured results](architecture.md) · [Delegation evidence](delegation-evidence.md)

## Possible uses and starter projects

The examples below are prompts and setups to adapt. Supply actual source material and define a check before starting. Choose a swarm when workers can challenge a shared decision, a coordinated team when they have separable outputs, and a solo agent when one author can cover the task.

| Project | Give the agents | Ask for and check |
| --- | --- | --- |
| Friday release decision | A collaborative swarm, release notes, anonymized tickets, test output and rollback instructions | Ask for ship/stage/hold, a memo and dispositions for worker suggestions. Check that adopted gates appear in the memo and address customer data. |
| Repair a bug in an existing tool | A coordinated Python team, the relevant source/tests and a minimal failing input | Give one worker reproduction and another the fix. Require a test that fails on the old behavior, passes on the repair and stays in the exported project. |
| Build a desktop utility | A Python build, sample tasks and storage requirements | Ask for a Tkinter task tracker with persistence, separate logic, tests and launch instructions. Test damaged storage headlessly, then run the manual GUI checklist. |
| Create a useful report from local data | A Python/SQLite or AWK build, a synthetic sample and an expected result | Ask for weekly totals with explicit duplicate, quoting and empty-input rules. Compare the exported script's output with a hand-calculated fixture. |
| Write a source-backed operations note | A research team, approved official documentation hosts and two numbered questions | Ask for a short procedure with a citation beside each major claim. Open the saved source lines and check preconditions and exceptions. |
| Investigate an intermittent incident | A swarm, a sanitized timeline, logs and competing explanations | Give workers different investigative approaches. Request confirmed facts, disproved hypotheses and the cheapest discriminating next test. A negative finding is useful evidence. |
| Review a migration or backup plan | A swarm, the proposed procedure, sample records and recovery objectives | Have one worker walk the happy path, another interrupt each step, and another assess rollback. Require a rehearsal on disposable data and explicit treatment of later writes. |
| Resolve conflicting requirements | Shared reference documents, stakeholder notes and a decision deadline | Ask for a decision record identifying agreements, contradictions and decisions needing an owner. Check each conflict against the original wording. |
| Prepare an onboarding or support guide | A flexible lead with required review, product notes and a target reader | Request a ten-minute first task, expected outputs and troubleshooting. Have a new reader follow it; record any manual steps the reviewer could not execute. |
| Compare two designs within a budget | An isolated controlled experiment followed by synthesis, identical constraints and a scoring rubric | Ask for costed alternatives and counterexamples. Score the outputs before inspecting authorship. Repeat on another case before generalizing. |

**A ready-to-use swarm prompt**

> We are changing how a small team backs up its shared task database. Using the attached procedure and incident notes, recommend whether we can switch on Monday. Examine normal operation, a crash halfway through backup, and a restore after new records have been added. Exchange findings when a detail changes another worker's test. Give the operator a one-page decision, a rehearsal checklist and unresolved questions. For each worker suggestion, record adopted, rejected with a reason, or still open. Put every adopted release gate in the operator's checklist.

Use **Collaborative Swarm**, three approaches (normal operation, interruption, restore), six lifetime slots if reserving two reviewers, and **Artifacts only** for a document review. If you need executed proof, provide an appropriate disposable fixture and enable programming tools in a separate build/test task. For acceptance, ask for the exact operation that could lose data, the observation that would reveal it, and what to do if the rehearsal fails.

## Command index

Run `python -m aawf --help` to list commands and `python -m aawf COMMAND --help` for current options and accepted values.

| Commands | Purpose |
| --- | --- |
| `gui`, `demo`, `smoke`, `run` | Dashboard, credential-free fixture, paid connection test and live/custom-provider task. |
| `organization-check`, `run --preview` | Validate a versioned team configuration or preview resolved run settings before spending. |
| `sandbox-check`, `sandbox-prepare` | Check local Docker readiness and prepare an approved environment. Preparation can use network access. |
| `project-preview`, `project-fetch`, `changes`, `project-apply` | Preview selected inputs, fetch immutable public inputs, export changes and apply reviewed files individually. |
| `trace`, `lessons` | Regenerate offline views or curate private incident and discovery notes. |
| `eval`, `eval-programs`, `eval-reviews`, `eval-research-reviews` | Evaluate modes, executable program quality and reviewer judgments. |

For the internal model of an agent turn, see the [architecture and diagrams](architecture.md). For implementation history, completed milestones and deferred research, see the [roadmap](ROADMAP.md).
