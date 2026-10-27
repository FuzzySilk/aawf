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
