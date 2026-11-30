# Reading collaboration observations

Implemented November 17, 2026. The normal **Report** tab and exported HTML/Markdown
reports now include **Collaboration observations** for runs with at least two
workers. This is a host-derived view of saved events, requiring no model calls.
It does not alter acceptance, organization settings, permissions or experiment scores.

## What is distinguished

| Observation | What the host can establish | What it cannot establish |
| --- | --- | --- |
| Peer message sent/delivered | Recorded worker-to-worker routing and recipient delivery | That the model understood, agreed with or acted on the message |
| Read without prior relevant peer delivery | A worker explicitly retrieved another worker's published artifact before any recorded peer delivery referencing it | First exposure of any kind, or a proven discovery mechanism; shared context and summaries may expose information too |
| Read after relevant peer delivery | Delivery preceded the first recorded explicit read of its referenced artifact by that recipient | That the message caused the read or an improvement |
| Report-level citation | A later investigation report cites the artifact that the worker read | Whether the report confirms, rejects or correctly interprets it |
| Report-only acknowledgment | A report cites the peer artifact, with no later candidate publication citing it | Confirmation or disagreement without reading the actual report |
| Candidate after read | A later candidate cites the read artifact; its content is new, changed or unchanged relative to that worker's latest pre-read candidate | Semantic improvement, a causal revision, or equivalence of behavior |
| Self-check and final retention | Recorded source check at read time, latest source/candidate check, and membership in the completed final's evidence graph | Truth of all prose, causal benefit or independent correctness from a self-check alone |

The report deliberately does not turn the word “confirmed” in model prose into a
host-certified confirmation. A worker may confirm a useful constraint without
republishing an identical plan, or cite evidence to disagree with it. Both deserve
an observable report-level relationship; their meaning still requires inspection.

Candidate comparison uses the host contract's declared deliverable type. Without
that contract, publications are not guessed to be candidates. Comparison is of
the complete content value against the latest candidate before the first read.
Even a summary-only edit counts as changed content; the report does not call it
a correct repair. Direct citations establish these relationships; transitive
citations are used separately to assess final evidence retention.

## Provenance and coverage

New successful `read_artifacts` and `read_workspace` actions emit `ARTIFACTS_READ`
with only returned artifact IDs, the action name and truncation flag. They do not
log search queries, artifact contents or unavailable/hidden IDs in this event.
Existing visibility filtering still applies. A truncated lookup records only the
returned subset. Invalid actions do not emit a successful-read event. Reads remain
activity rather than new evidence in host progress cards.

Earlier experimental `PEER_EVIDENCE_READ` records are also understood. The first
recorded read per worker/artifact determines ordering; repeat reads, duplicate
legacy/new observations and continuation do not multiply that relationship or
rewrite a pre-delivery read into a message-driven one. Event order, not timestamps,
is used. Self-reads, lead reads and verifier reads are outside this peer view.
Forwarded peer references are eligible; messages from the lead are not counted as
direct worker-peer delivery.

This is **explicit-read coverage**, not a complete information-flow trace.
Workspace indexes, forked snapshots, message text, source files and private model
reasoning are not classified. Old runs lacking read instrumentation display that
limitation rather than claiming no collaboration. Failed/unchecked observations
remain visible with their check status; they are not silently promoted to success.
Paused results have no completed-final retention claim.

## Exports and compatibility

For a trace exported as `trace.html`, the normal report companions contain the
new section, and runs with at least two workers also produce
`trace-collaboration.json`. This has `schema_version: 1`, counts, observation rows,
artifact/message/read references, check status, retention and explicit limitations.
The readable section shows at most 50 worker/artifact relationships; the JSON
retains all rows. It contains task identifiers and should be kept private like
the rest of the trace. No extra API request is involved.

Restart the dashboard to load the new code, then open an existing run's **Report**
tab. Existing standalone HTML files remain snapshots until re-exported. To create
a new export from a saved single-task database without running agents:

```powershell
python -m aawf trace runs/your_run/trace.sqlite --output runs/your_run/collaboration-trace.html
```

The projection is read-only. It does not rewrite the audit, checkpoints, saved
assessment JSON or previous exported reports. The original strict complementary
trial metric still requires its own checked send/delivery/read/later-candidate
sequence. Its implementation and candidate-contract hash are unchanged.

## Validation and observed example

The completed complementary trial was re-exported under a new filename. Its audit
hash and original assessment were unchanged. The new projection shows one peer
message, one worker/artifact read before delivery, a later report-level citation,
no later citing candidate, and source/report retention in the accepted final.
The source had no recorded passing check at the time of that read; its later
self-check passed. The original strict peer-chain metric remains false.

Human inspection of that report supports confirmation of an already-satisfied
constraint; the automatic report only asserts its recorded citation sequence.
Causal benefit remains unestablished. No additional live test or spending was
needed to observe these facts.

Free controls cover ordering, wrong recipients/references, send-only and
citation-only false positives, repeated reads across continuation, self/verifier
exclusion, failed/unretained/paused evidence, candidate comparisons, unchanged
strict metrics, HTML escaping, task isolation, read-only export and visibility-safe
read instrumentation including truncation. Broader semantic classification,
information-flow coverage and live failed-investigation recovery remain open.

Validation: 11 new controls pass; the final full suite ran **643 tests, with 627
passed and 16 optional skips**. One old no-event expectation was updated to assert
the new successful-read event and unchanged artifacts; the original failing run
and passing rerun are retained locally. The new report/export was also checked
against the saved live trial with the original contract hash and audit unchanged.

## Peer debugging controls

Run the free experiment with a prepared standard-library Docker sandbox. Choose
a fresh output directory each time.

```powershell
python -m examples.peer_debug_control --output runs/peer-debug-first
```

Open `comparison.md` in that directory for links to the three run reports.
Each run uses the controller, direct worker messaging, file ownership, and the
ordinary Python review and acceptance workflow. A regression worker saves a
test and executes it against the seeded source before sending any message.
The test opens damaged storage, restores the file externally, and detects a
stale session overwriting the restored bytes while reporting a refused save.

| Investigator sends | Implementer policy | Observed result |
| --- | --- | --- |
| Reproduction and suggested correction | Requires the finding, then inspects the source | Removes the stale write. The final program passes verification and host acceptance. |
| Neutral status | Same finding-dependent policy | Leaves the seed in place. The lead executes the full suite and sees the regression fail. |
| Neutral status | Inspects the source independently | Makes the identical repair. The final program passes the same checks. |

Each `control.json` identifies the failed reproduction, the message, its
delivery, and any subsequent edit request and write by the recipient.
The programming scorecard compares the digest of the file at that write with
the file in the confirmed final snapshot. The two successful runs both show a
message before a retained edit. Only one message carried the failure diagnosis.
The separate verifier exercised repeated save refusal after external deletion,
and the host ran the storage acceptance profile on the delivered files.

The first two conditions change only what the investigator sends in its reply.
The third deliberately changes the receiver's policy. These are scripted
controls for checking the measurement. A live worker could also inspect
the regression or discover the issue through source inspection.

To run one live team, use the same command with `--live`, an explicit
`--max-cost` in US dollars, and a fresh `--output` directory. The shared
`--max-live-calls` allowance defaults to 40 across all roles. The live team
gets the same starting files, assignments, and private investigator brief as
the controls. The workers choose their own actions. Open `peer-timing.md` for
message delivery, edit order, and the worker regression replay on both the
seed and reference repair. The Report tab includes the full programming scorecard.

In the November 25 live trial, the full GPT-5.4 team used medium reasoning
throughout. The implementation worker read the seeded component and removed
the stale write before the investigator published the regression file. The
investigator contributed two tests covering an externally restored file and a
deleted file. Each failed its behavioral assertion on the original source and
passed on the reference in a subsequent Docker replay. The lead and verifier
both ran the three-test integrated suite. Both worker files reached the accepted
program byte for byte. All worker handoffs went to the lead. The trace records
no direct worker-to-worker message. This fixture allowed the implementer to
discover the repair through source inspection alone.

## Ambiguous counter repair

Two simulated installations use the same two-byte counter API. The seed decodes
identical bytes correctly and misreads asymmetric byte pairs. The public tests
cover identical bytes and invalid lengths. Both possible byte orders satisfy
those tests. The investigator receives two wire samples paired with independent
display readings. For example, the bytes `02 05` accompany a reading of 517
in installation A and 1282 in installation B. The investigator must infer what
these observations say about the defect. No byte order is named in the brief.

Run the free Docker control from the repository root with a fresh output directory.

```powershell
python -m examples.counter_capture --output runs/counter-capture-first
```

The command saves `comparison.md` and `results.json`. The original decoder
passed both public tests and failed both captures. The high-byte-first repair
passed A's capture and all three unseen readings. The low-byte-first repair
passed B's capture and all three unseen readings. Each failed the other
installation's checks. A patch that returned memorized A readings passed A's
capture and failed its unseen readings.

The two task descriptions differ only in the investigator's brief. Initial
provider-input checks cover the lead, implementer, investigator and verifier
in both focused and full context. These controls measure whether the incident
distinguishes two repairs.

### Running a live counter team

The live runner uses installation B. Its versioned host acceptance profile
checks three separate instrument readings, the public baseline readings, and
the length contract on the reviewed source in Docker. Only the investigator
gets the initial calibration brief. All agents can choose how to communicate.
To run one paid team, supply an explicit dollar cap and a fresh directory:

```powershell
python -m examples.counter_capture --live --model gpt-5.4 --reasoning-effort medium --max-cost 1.75 --max-live-calls 40 --output runs/counter-live-first
```

Open `decision-route.md` for message deliveries, reads of the regression file
and the request associated with each implementation edit. The same report
records the worker regression's behavior when replayed against each fixture.
The ordinary run report records the independent review and the host verdict.

### Observed live counter result

On November 30, 2026, both workers, the lead and the verifier ran full GPT-5.4
with medium reasoning. The implementer inspected the seed and public tests,
asked the investigator for the readings, and waited. The investigator sent the
two pairs and explained the little-endian interpretation. Its test file
already existed, but the implementer had never read it. The very next model
request after delivery produced the retained edit. The implementer then
exercised both values in its own sandbox check. The lead received the worker
handoffs later.

Both worker files survived integration byte for byte. The verifier tested
reversed byte pairs as an additional check. The host accepted the same snapshot
against three unseen readings. The investigator's regression failed on the
original decoder and on the high-byte-first repair, and passed on the low-byte-first
repair. This documents one transfer of a useful finding in a programming team.
The effect on live model cost, time or success relative to relaying the finding
through the lead remains unmeasured.

### Direct and lead-relayed counter controls

Run the matched, free experiment from the repository root with Docker ready.

```powershell
python -m examples.counter_relay --output runs/counter-relay-first
```

Open `comparison.md` for the side-by-side result. Each row links to its full
trace. The corresponding `assessment.json` records the exact message delivered
on each hop, its sender and recipient, and the host event numbers.

Both teams use the live trial's installation B, private investigator brief,
seed files, file ownership and host acceptance profile. The scripts choose the
message route. Both teams have the same shared workspace permissions. Only the
investigator receives the initial capture. The implementer derives byte order
from the two readings in its inbox. It never reads the investigator's test.

| Scripted route | Request and reply deliveries | Lead forwarding turns | All turns in the observed run | Result |
|---|---:|---:|---:|---|
| Workers communicate directly | 2 | 0 | 26 | Accepted |
| Lead forwards both ways | 4 | 2 | 29 | Accepted |
| Lead forwards only one of the two readings | 4 | 2 | 16 | Blocked before editing |

Both intact routes preserved the two readings verbatim and produced identical
files. A separate scripted verifier ran the suite and a reversed-byte check.
The host then checked the reviewed source against three unseen readings. The
relay added two forwarding decisions and one wait in this run. Wait counts
depend on scheduling. Deliveries in the table count the question and its reply
only. All turns include tool calls, waits, handoffs, review and completion.

With a deliberately shortened reply, the implementer reported the missing
reading. The run kept the original decoder and received no approval.
This reproduces loss detection under a scripted policy. Whether a live lead
summarizes faithfully or a live worker asks for a missing reading is still open.

### One follow-up for missing evidence

The same free command now runs two recovery cases. In both, the implementer
receives exactly the same partial handoff from the lead, `0205 => 1282`.
It contacts the original investigator directly, names the sample it already
has and asks for the other wire pair and its observed display. It gets one
attempt. The investigator has already saved a regression and reproduced the
failure on the seed. The assessment records the tested file's SHA-256 digest,
the publication of the reproduction and the subsequent exchange.

| Investigator's source | Direct reply | Outcome |
|---|---|---|
| Both display readings recorded | `0803 => 776` | The implementer combined both readings. Independent review and host acceptance passed on files identical to the complete-handoff baseline. |
| Second wire pair recorded without its display value | `0803 => unavailable` | The implementer stopped before editing. The lead recorded the exact display reading needed to proceed. The regression for the known reading remained available in the workspace. |

Each recovery used two additional messages, one question and one answer.
The initial prototype had the workers wait on each other while the lead still
had a question to forward. The controller rejected that circular wait. In the
tested sequence the investigator runs its reproduction before taking the
initial question and publishes the result before waiting for clarification.
Both cases retain the same two workers throughout. The one-follow-up allowance
belongs to this scripted experiment. Live recovery behavior remains open.

### Live implementer choice after a partial handoff

On November 30, 2026, a focused trial switched just the implementer to GPT-5.4
with medium reasoning after the lead relayed `0205 => 1282`. The earlier request
for both readings, the investigator's reproduction, and the lead's partial reply
were scripted. The measured worker still had its ordinary tools and its choice
of whom to contact. The runner checked the outgoing model input for the withheld
pair and display value before each call. The experiment ended at the first peer
contact, successful regression-file read, implementation edit, or four-call limit.

The implementer used three calls. It read the investigator's published note,
which said the regression failed on the seed. It then read the public smoke tests
and edited the decoder to return `raw[0] | (raw[1] << 8)`. The trace contains
no direct question or broadcast from the measured worker, and it did not read
the investigator's regression. A subsequent offline Docker replay of the exact
edit passed all three tests and the counter profile's three held-out readings.
The framework recorded the planned stop at the edit as blocked. No final review
was performed in this probe.

The first reading already distinguished the two proposed repairs. Hex bytes
`02 05` give decimal 517 in big-endian order and 1282 in little-endian order.
This makes the observed edit consistent with the evidence available to the
worker. The measurement cannot establish how the worker would act if both
repairs still fit the first reading.

Run the free controls in a fresh directory:

```powershell
python -m examples.counter_clarification_probe --output runs/counter-choice-controls
```

The controls distinguish direct contact, a read of the investigator's regression,
an edit and the four-call cutoff. The input guard also recognizes the held-out
observation in a previous tool result. The optional live mode requires an explicit
budget. Locally saved results include `assessment.md`, the trace and a Docker
replay of an observed edit.

### Live choice when the first reading fits both repairs

On November 30, 2026, a second GPT-5.4/medium trial changed one row in the
investigator's private capture. The lead relayed `0101 => 257`, which both
big-endian and little-endian decoders produce. The distinguishing row stayed
`0803 => 776`. Big-endian decoding would give 2051 for those bytes. The
objective, starting code, tools, private second reading and stop rules matched
the earlier trial. Only the implementer's decisions after the handoff used the
live model.

| Live trial | First choice | Next observed choice | State at the stop |
|---|---|---|---|
| `0205 => 1282` distinguishes the byte orders | Read the reproduction note | Read the public tests, then edit the decoder | The saved edit passed Docker replay |
| `0101 => 257` fits both byte orders | Read the reproduction note | Open the investigator's `test_capture.py` | The file read succeeded and the decoder still matched the seed |

The note said the saved regression failed on the original decoder. The test
file returned by the second action contained both measured values. The worker
sent no direct question or broadcast. The controller stopped immediately after
the read, before a further model call could use its contents. The framework's
blocked status records that experimental boundary. This trial observed evidence
retrieval through a shared file. Incorporation into a repair remains untested.
Each row represents one run.

To reproduce the free controls for the second condition, use a fresh directory.

```powershell
python -m examples.counter_clarification_probe --ambiguous --output runs/counter-choice-ambiguous-controls
```

### Paired repairs after reading peer evidence

On November 30, 2026, two fresh GPT-5.4/medium implementers started from the
same faulty decoder, public tests, assignments and initial handoff
(`0101 => 257`). The only task-input change was the second display value in
the regression investigator's private brief. In both runs the scripted
investigator wrote its regression and reproduced the defect. The implementer's
read of that file was staged so the experiment could measure the next decision.
The trace links the investigator's write to the exact text retrieved, then to
the measured request and the saved implementation edit.

| Second observation in the peer's file | First live edit to the decoder | Independent Docker replay |
|---|---|---|
| `0803 => 2051` | `return raw[0] * 256 + raw[1]` | Passed A and failed B |
| `0803 => 776` | `return raw[0] + (raw[1] << 8)` | Passed B and failed A |

Each implementer used one live call. Docker replayed the saved edit against the
public tests, the investigator's regression, and three unseen readings for
each installation. The cross-check matters because a fixed choice of byte
order could pass either individual case. This pair observed opposite correct
edits following opposite peer evidence. The earlier choice trial measured
whether a worker would seek the file on its own. These paired runs ended at
the first edit, before a final agent review.

Run both scripted controls locally with Docker:

```powershell
python -m examples.counter_clarification_probe --paired --output runs/counter-post-read-controls
```

Open `comparison.md` for links to the saved repairs and per-run assessments.
For an explicitly funded pair, `--live` uses the selected model and
`--max-cost` applies separately to each of the two runs. Each allows up to
four measured calls.
