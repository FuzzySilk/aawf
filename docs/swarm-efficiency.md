# Artifact context and final-review capacity

Implemented November 4, 2026. These changes reduce repeated input and protect an
explicit allocation for final review. They do not establish reliable live swarm
completion or change what counts as independent verification.

## Smaller artifact-only requests

Artifact-only runs now use a deterministic context projection. Repeated objectives
in the artifact index and agent roster reference the exact task/agent objective
already supplied. Older large artifact publications, workspace reads and metadata
reads become references with retrieval instructions.

The task contract, acceptance criteria, current agent objective, snapshot, messages,
latest result, latest history entry and error results remain intact in the controller
context. Unrelated objectives are not replaced. The canonical artifacts, checkpoint
and audit events remain unchanged. Full records can still be requested through
`read_workspace`, `read_context` and `query_agents`, subject to the same permission
and topology filters. This projection adds no model-generated summaries.

When a native tool output carries the exact latest result, the OpenAI adapter sends
that body once and replaces byte-identical copies with references to that output.
It retains the call/output association described in the official
[function-calling documentation](https://developers.openai.com/api/docs/guides/function-calling).
No new output format, model, pricing, reasoning setting or API-side state is used.
Continuation paths without a native output retain their complete result.

Programming and research workflows retain their existing projections. Smaller
serialized requests are not a guarantee of smaller billed usage or better reasoning.

## Exact contract references in artifact-only transport

A further November 4 implementation removes repeated contract text from the
OpenAI user message only. The controller and other provider integrations retain
their full context fields. The complete task objective, acceptance criteria and
constraints remain in the request.

When the current agent objective, forked snapshot task text, validation requirement
text or a review's criterion text exactly matches a long task field, the adapter
uses an explicit `*_reference` to that field in the same request. Distinct or even
slightly changed text remains intact. An existing reference field is not overwritten.
The adapter retains criterion IDs, verdicts, rationales, findings, evidence IDs,
native function schemas and current readiness feedback.

Unreviewed status rows omit empty reviewer/report lists and null review-note links.
Recorded reviews and nonempty reviewer IDs or note relationships are retained.
The request explains the reference paths and omitted empty fields. If that
explanation would make a small request larger, the adapter keeps the original.

This does not abbreviate the latest action result, native tool output, messages,
artifact content, historical error results or the verifier's assigned evidence.
Authorized `read_context` responses still return full metadata. No saved artifact,
checkpoint, event, contract, model setting or spending limit is changed.
Reservation estimates use the same serialized payload that is sent; the accounting
margin is unchanged. This adds no model calls or persistent provider state.

Regression controls resolve every reference against exact original text, check
Unicode and near-matches, retain review failures and evidence, verify provider
isolation and continuation, and check actual-payload reservation accounting.
Smaller request bytes alone do not demonstrate live completion reliability or
actual token/cost savings. Live validation remains pending.

The full offline suite after this addition exercised 521 tests: 505 passed and
16 optional integration tests skipped. Eight transport regression tests cover
exact references, small requests, native results and accounting. No paid API call
was made for this implementation.

## Optional final-review reserve

Organization V5 extends V4 same-problem exploration with `final_review_slots`.
It must be a positive integer within the existing `verifier_slots` pool. It does
not add agents or increase token/dollar limits. V1–V4 retain their existing admission
rules; omitting this option from an existing preset still selects its old version.

For a reserved review, the host requires:

1. The requester is the lead and authored the candidate.
2. Every declared worker has executed and completed its attempt.
3. The candidate's evidence graph includes every submitted attempt, including
   rejected alternatives.

Other candidate reviews can use only unreserved slots. For example, with two
verifier slots and one reserved final slot, at most one early candidate review
can start. The second slot remains available for the lead's qualifying synthesis.
With two reserved slots, neither can be used for early candidate reviews.

This checks readiness and provenance, not correctness or semantic use. Reviewers
still receive independent contexts and must publish their own evidence and satisfy
the existing verification contract. Host acceptance remains separate. A reserved
review can fail, and failed/cancelled reviewers still consume lifetime capacity.
Retries cannot recycle slots; reusing an existing review does not allocate another.
The reserve does not guarantee enough shared budget or time for review.

The host marks reserved reviewers in their snapshots and records the designation
in `VERIFICATION_STARTED`. Reports display reserve usage, and agent context shows
remaining candidate/final capacity. These records survive continuation. A saved
V4 run cannot be relabeled as V5, and continuation cannot change the reserve.

## Choosing it

In the dashboard, choose Collaborative Swarm or a same-problem Controlled
Experiment, then select **Reserve one verifier slot for the final combined result**.
It is off by default and unavailable for Solo or decomposition. Existing saved
form preferences without this option keep their old behavior.

The CLI supports an explicit count. Previewing is free:

```text
python -m aawf run "Compare alternative designs" --preset collaborative_swarm --artifact-only --verifier-slots 2 --final-review-slots 1 --preview
```

A dashboard request can specify `team.final_review_slots`; a Python caller can use
`OrganizationV5(final_review_slots=1)`. Direct organization JSON requires all V5
fields. The release-planning example opts into one reserved final slot for future
runs; historical experiment manifests stay unchanged.

## Verification and remaining work

Regression checks cover strict versioning, legacy behavior, early-review denial,
missing attempt references, final-review admission, reuse, lifetime exhaustion,
failed spawn, immutable continuation, exact evidence retention, filtered recall,
independent reviewer visibility and native-output deduplication. The scripted
peer-collaboration control runs through the real controller with no external calls.

Validation: 467 tests, 451 passed and 16 opt-in skips. Ten new regression tests
cover this change. JavaScript syntax and form-state/request checks also pass. An
initial suite run hit one transient local HTTP connection abort; the affected test
and a subsequent full suite passed. No paid model calls were made.

Stronger artifact publication schemas, attribution guidance, and successful live
validation remain open. These changes do not retrofit a failed trial into a success.

## Local evidence

Additional offline reconstruction of the candidate-check checkpoint compared the
new transport with the prior source snapshot: lead request bytes fell 11.93%,
worker requests 14.62–15.21%, and the verifier request 3.60%. These are four
reconstructed endpoint requests, not the aggregate usage of the prior live run.
Original audit records remain intact; no model call or continuation was made.
Measurements.

Offline reconstruction of the saved retry checkpoint reduced serialized request
bytes by 56.88% for the lead, 39.62–40.03% for workers and 22.67–25.33% for reviewers.
The exact current task/evidence and original audit records were checked unchanged.
These measurements are not billed tokens, observed API savings or a paid rerun.
Measurements.
