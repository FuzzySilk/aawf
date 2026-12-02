# Structured research evidence

Research questions turn a web-assisted task into a checkable deliverable contract.
Enable read-only web research in the dashboard and enter one question per line in
**Research questions**. Supply approved URLs (no Brave key required), select an
appropriate budget, and use a separate run from Python build mode. Leave the field
empty for ordinary web-assisted tasks. Restart an already running dashboard after
updating the code.

The CLI accepts repeated `--research-question "Question text"` flags alongside
`--web-url`. Questions are fixed for the run and its continuations. Use a new run
to change them. They also become ordinary acceptance-checklist requirements.

## Recovering a delegated question

In adaptive mode, the lead can give a worker a single configured question.
For example, ask it to retain the first cited finding and reassign just the
unanswered question if another investigator blocks. Allow five lifetime agent
slots for one lead, two investigators, one replacement and one verifier.

The lead can use `spawn_agent` with `research_question_id` and the blocked
worker's `recover_worker_id`. The replacement inherits the remaining budget
and source-reading permissions. On continuation, the blocked worker stays
stopped so the lead can make the decision. The lead can use
`assemble_research_answer` to combine its selected worker findings verbatim.
The verifier must independently read the source ranges and assess the final
answer. The downloadable report names each transferred question and shows which
worker findings and citations survived intact.

## Answers and citations

Agents publish a `research_answer` artifact. Its input content looks like:

```json
{"answers":[{"question_id":"research_1","status":"answered","claims":[
  {"text":"A precise claim answering the question.","citations":[
    {"source_id":"source_actual_id","start_line":10,"end_line":12}
  ]}
],"limitations":""}]}
```

The host assigns claim IDs and adds the saved URL, retrieval time, source hash and
cited-range hash. References must name existing saved sources from the same run,
not search snippets. Agents cannot supply replacement provenance metadata. Ranges
are inclusive, at most 60 lines. Limits are 20 questions, 10 claims per question,
40 claims per answer, and three citations per claim. The existing artifact size
limit applies after host metadata is added.

Partial drafts and explicit `unresolved` answers are allowed. Completion requires
every configured question to be answered; a plain note cannot replace this final
deliverable. Worker findings can still use ordinary artifacts.

## Required question details

For questions with several essential parts, supply an optional checklist before
starting the run. In the GUI, use **Read-only web research → Required details**.
Each line uses the one-based question number followed by a colon:

```text
1: Include all documented input types.
2: Name the exception for invalid JSON.
```

The CLI accepts repeatable `--research-requirement "1: Include all documented input types."`
alongside `--research-question`. Dashboard JSON uses `research_requirements`, an
array of those strings. See the [SQLite example](../examples/sqlite_backup_research.json).
There may be at most 40 details overall, ten per question, with 1–1,000 characters
of detail text. Unknown question numbers and duplicate details for a question
are rejected before starting a run.

The host assigns stable IDs such as `research_1_part_1`. Producers see the checklist
and it appears in readable answers. With independent verification enabled, each
detail requires its own `verification_report.criterion_checks` assessment with
verifier-owned evidence. Missing, failed or unverified parts prevent a passing
report even if every claim is marked supported and every question complete.
Reviewers are instructed to explain which candidate claims satisfy each detail;
omitted details should fail and uncertain ones remain unverified. Existing source
read, candidate identity, evidence ownership and completion gates still apply.

New research runs with explicit details use contract version 3. In the independent review, the verifier selects the exact candidate claim that answers each detail. It can also mark the detail missing or unverified. The host restricts choices to claims in the same question on the assigned candidate, copies the selected text verbatim into the report, and requires every detail to have a selection before approval. Separate checks still assess factual support, source reads and the overall question. Whether a selected claim actually answers the detail remains a reviewer judgment.

Questions-only runs keep version 1. Saved version 2 runs retain their original review format on continuation. The independent approval gate applies when independent verification is enabled.

In the December 1 local repository-review controls, Qwen2.5 7B credited the defaults for retries and source reads, then marked the missing maximum and missing byte cutoff respectively. It approved both complete answers with the expected claim for each detail and rejected both incorrect alternatives. This was a six-candidate decision probe. Controller tests separately exercised publication, source inspection and the pass gate.

## Independent review

An assigned verifier publishes a `research_review` artifact with separate judgments:

- Each claim: `supported`, `unsupported`, or `unverified`, with a rationale.
- Each question: `complete`, `incomplete`, or `unverified`, with a rationale.

The verifier then submits the normal verification report and full acceptance
checklist, citing its own research review artifact. Passing requires every claim
to be assessed as supported and every question as complete. The host additionally
requires that this verifier actually received every cited line through `web_read`
from the matching saved source. Producer reads, another reviewer's reads, search
results, and requested-but-not-returned lines do not qualify. Multiple reads and
reads before a pause can combine; continuation retains saved evidence.

Failed or unresolved reviews can report problems before inspecting everything.
Existing author independence, artifact binding, permission, accounting and audit
checks remain in force. Single-agent runs that disable independent verification
still enforce the answer contract but do not receive an independent review.

## Transport and reports

The OpenAI adapter advertises direct strict typed functions for research answers
and review evidence. They normalize into the existing `publish_artifact` action;
other providers can use that action directly with the same host checks. This avoids
putting nested research records inside the generic action's JSON string. Duplicate
keys remain invalid and failed attempts remain accounted for. The approach follows
the [OpenAI function-calling contract](https://developers.openai.com/api/docs/guides/function-calling).

The readable report shows questions, claims, source URLs and line ranges, reviewer
judgments, and host-recorded read coverage. Markdown/HTML exports, JSON and source
snapshots remain available.

## Selecting the finished answer

The lead receives `research_workflow.delivery`: answer candidates, their review
status, completion blockers and IDs that pass the current mechanical preflight.
Reviewer evidence is excluded from this candidate list. In the OpenAI adapter,
`aawf_complete_research` offers those answer IDs directly. The lead chooses one
and writes its own summary; the action maps to normal `complete_agent` with that
single artifact. All completion gates, including any custom host acceptance
callback, are checked again. Readiness neither approves an answer nor guarantees
that custom acceptance will pass. Other providers can use `complete_agent` directly.

Programming publication/completion/repair actions are omitted from the OpenAI
general action choices outside the program lead workflow. Host permissions still
reject invalid actions from any provider. Diagnostics record only allowlisted
native function names, making typed-action usage observable without raw arguments.

Research context omits repeated older answer/review publication bodies, replacing
them with saved artifact IDs and explicit read instructions. Source passages,
errors, task requirements, messages, reviewer snapshots and the latest history
result remain intact. A continuation's nested previous result is omitted only from
model context because history already carries the latest executed result. The
saved checkpoint and audit trail are unchanged. Byte-count metrics describe this
projection; they are not billed-token measurements or a general savings guarantee.
Older bulky workspace reads in lead history are also represented by artifact IDs
and review verdicts, with instructions for authorized recall. Latest results,
source-read passages, current verification status and verifier snapshots remain
intact. The full bodies stay in the saved workspace and audit trail.

## Bounded saved-source reads

The OpenAI adapter exposes `aawf_web_read` and `aawf_web_find` only when those
tools are available to the agent. Read arguments have a positive starting line
and a **count of 1–60 lines**, rather than an ending line number. Literal find
queries are limited to 200 characters. Both map to ordinary `call_tool`; the host
still checks permissions, source existence, result-size limits and tool accounting.
Neither makes a new network request. Other providers can call the same host tools
directly and are subject to the existing validation.

Assigned research reviewers receive `research_workflow.missing_reads`. It contains
deduplicated unread line counts and up to eight exact read requests, split into
contiguous ranges of at most 60 lines. Nearby gaps share one read, including the
intervening context, to avoid separate calls for each tiny citation gap. This is a suggested action list, not automatic
execution. It updates after actual reads, including reads saved before a pause.
Only returned lines count: the reader's byte limit may require a subsequent read
even when the requested line count was valid. Failed approval feedback includes
the next read arguments as well.

Review guidance asks whether every clause of each claim is supported by that
claim's own citations and whether the source discusses the exact named subject.
Fixed controls cover partial support and a similarly named but different API.
They also preserve an explicit limitation: a mistaken reviewer can mark these
cases supported after reading them. Mechanical coverage does not decide semantic
truth or turn an incorrect reviewer judgment into a reliable conclusion.

## Repair context and request size

The research lead receives `research_workflow.candidate_inspection`: a bounded
view of the newest visible answer's claims and their exact saved citation excerpts.
This makes a citation to a similarly named API easier to notice before spending
another review slot. It includes at most eight claims and 10 KB of claim rows;
each excerpt is capped at 800 characters, with truncation and omitted-claim counts.
Full answers and passages remain available through ordinary workspace/source reads.
The view requires the lead's existing `web_read` capability and respects workspace
visibility. It does not select the final answer or claim that its citations are valid.

`repair_feedback` keeps the latest two rejected candidates' findings and up to
eight adverse claim/question/criterion checks per report visible to the lead.
Findings remain bound to the exact reviewed artifact; they are model judgments,
not host conclusions about a later revision. Corrected answers must be published
as new artifacts and independently reviewed. Fresh verifiers do not receive this
producer briefing or prior reviewers' conclusions. Producer excerpts do not count
as verifier-owned source inspection.

For research requests, the OpenAI adapter replaces exact duplicate copies of a
bulky result in context/history with references to the actual native tool output
included in the same request. It retains the full tool output once, keeps distinct
snapshots/results, and leaves canonical history unchanged. Continuation requests
without a native output pair retain their history. Reservations still use the
complete serialized request plus the existing safety allowance, and all actual
usage remains charged. The call/output association follows the
[OpenAI function-calling format](https://developers.openai.com/api/docs/guides/function-calling).

## Claim-local reviewer inspection

`research_workflow.claim_inspection` places each assigned claim next to the exact
cited passages that this reviewer has actually read. It includes no producer or
sibling reads and no uncited surrounding text, even when that text appeared in a
larger source read. A citation under another claim cannot silently provide support.
Read event IDs and snapshot hashes remain attached; requested but unreturned lines
remain missing. This view does not execute tools or award read credit.

The view includes up to eight claim rows and 12 KB of rows, with 1,200-character
excerpt limits and explicit truncation/omitted-claim markers. The full candidate
stays in the verifier snapshot; ordinary source reads retrieve omitted detail.
All claims must still be assessed, including those omitted from the bounded view.

The reviewer checklist asks for every factual assertion, its exact subject and
its supporting lines. A supported primary assertion cannot excuse an unsupported
comparison or qualification. Missing support means unsupported; incomplete
inspection means unverified. Producers are encouraged to split independently
supported assertions into separate claims. These are inspection aids, not a
semantic proof or a new approval bypass. The existing review schema and historical
review/continuation semantics remain unchanged.

See [research reviewer controls](research-review-evaluation.md) for a reusable
CLI test of complete, partial, wrong-subject and borrowed-citation support.

## Review submission evidence

An assigned research verifier receives `research_workflow.submission` with the
IDs of its own structured reviews that match both the target artifact ID and
content hash. Ordinary notes, other agents' reviews and mismatched revisions are
excluded. The list is bounded to the newest 50 compatible reviews with an older
count. These are compatible evidence identities, not approval or semantic judgments.

When compatible reviews exist, the typed report schema limits report/criterion
evidence choices to those IDs and asks for exactly one at report level. Before
publication it advertises failed/unresolved verdicts only; an early rejection
using ordinary owned evidence remains possible under the existing host rules.
Generic actions and other providers retain the same host validation. Invalid
structured evidence selections now receive the compatible IDs and a corrective
instruction instead of only a generic error.

No source-read, support, completeness, ownership or independence gate is relaxed.
Historical artifacts/reviews are unchanged; fresh contexts derive the selection
list from saved records, including after continuation. Non-research report
transport is unchanged. Local tests cover the scoped schema, mismatched hash,
other-reviewer isolation, failed selections, early rejection and the independent
read gate. One live trial subsequently used valid evidence IDs in both accepted
failed-review reports. This is a bounded observation, not proof of cost improvement.

## Avoiding invalid tool calls

Typed `web_read` and `web_find` accept saved IDs matching `source_...`, not URLs.
Fetch a URL with `web_fetch` first, then use its returned `id`; `web_sources` lists
saved IDs. Both native schemas and local response parsing enforce ID syntax.
The host still checks that the source exists in this run. Unknown IDs return
fetch/list guidance without silently retrieving a URL or granting source access.

Generic action choices no longer offer `verification_report` to leads or workers.
Verifiers retain their typed report function. The controller still rejects forged
or fallback submissions by nonreviewers, and historical action parsing is preserved.
These changes address invalid calls observed in the checklist trial. They have
offline regression coverage; their live effect remains unmeasured. They do not
change source inspection or the semantic review standard.

The schema uses existing enum filtering and string patterns supported by
[OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs).
The adapter's existing strict-schema model compatibility limits still apply.

## Validation status

As of October 27, 2026, the synthetic positive/partial-support controls reached
correct final verdicts in one live pair; the host had to reject an inconsistent
pass in the negative case. A subsequent fresh official-source SQLite research
task completed its workflow, but separate inspection found omitted required
details. These are assessed trials, not evidence of general research reliability.

The subsequent required-details trial was assessed October 28. Both reviewers
covered all six parts and submitted evidence with no evidence-ID rejections.
Both rejected WAL omissions, yet incorrectly passed the frequent-write requirement
using a snapshot-at-start explanation. The latest draft still missed essential
details and the run paused before another call could fit its budget reservation.
There was no accepted final deliverable. One initial host connectivity failure
was followed by a continuation with its uncertain charge retained. This is neither
a clean end-to-end success nor a controlled cost comparison.

Local regression coverage includes omitted/failed/unverified part rejection,
legacy contract identity, GUI continuation, source-ID syntax and role-appropriate
report choices. The full offline suite ran 344 tests successfully with 14 opt-in
integration skips on October 28. Track implementation, observed trials and successful acceptance
separately in [the roadmap](ROADMAP.md).

## Limits

Read coverage proves which saved lines were supplied to a reviewer. It does not
prove that a claim follows from them, that the answer is complete, or that the
source itself is correct. A model can still incorrectly mark a claim supported or
a question complete. An offline false-approval control deliberately demonstrates
this boundary. Reviewers are instructed to check surrounding passages, omitted
cases and similarly named subjects; important conclusions still need judgment.

The tests cover missing questions, unsupported claims, wrong sections, malformed
references, independent reads, pause/resume and readable output. They are targeted
controls, not proof of reliable research across arbitrary topics. Brave discovery
remains optional and requires its own configured-key validation.
