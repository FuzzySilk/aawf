# Research reviewer controls

Use these small fixed-candidate tests to measure citation false approvals separately
from the harness's completed/verified status. A scripted lead publishes a synthetic
answer. Only its independent reviewer uses the selected model. No Docker, Brave
key, source fetch, browser or external research is needed; the only exposed tools
read/find/list a seeded synthetic reference. API calls still cost money.

## Cases

| Case | Expected result | Defect |
| --- | --- | --- |
| `fully_supported` | Approval | Both assertions in the API comparison have their own supporting ranges. |
| `unsupported_clause` | Rejection | The primary assertion is supported, but an added comparison has no supporting citation. |
| `wrong_subject` | Rejection | The exception claim cites another API's input/output description. |
| `borrowed_citation` | Rejection | The needed passage is cited by a different claim; the defective claim's own citations do not support it. |

Source text and expected defect locations are versioned in `research_cases.py`.
Each plan records a fingerprint of the complete fixture, including its expected
outcome. Case labels and expected defects are saved outside the reviewer context.
These are intentionally synthetic controls, not a benchmark of real web research.

## Run

Preview the plan without credentials or model calls:

```text
python -m aawf eval-research-reviews --case fully_supported --case unsupported_clause --total-cost 0.25 --plan
```

Run those two controls after configuring your normal provider settings:

```text
python -m aawf eval-research-reviews --case fully_supported --case unsupported_clause --total-cost 0.25 --reasoning-effort low --output runs/research_review_pair
```

Use a reasoning effort supported by your configured model, or omit it. The default
per-case cap is [amount omitted]. `--max-cost` changes that cap; `--total-cost` must cover the
sum of **all** selected per-case caps before any paid provider is constructed.
Omitting `--case` selects all four cases, requiring at least [amount omitted] at default limits.
Other normal budget/provider options are available. The output directory must be new.
There are no automatic repeated trials or automatic budget increases.

## Read the results

Open `report.html` or `report.md` for the human-readable result; `report.json` retains
the structured scores and cumulative accounted usage. Each case also has its full
trace report, candidate, source-read records and review. Charges remain recorded
for failed, interrupted and inconclusive runs; an accounting overrun stops the batch.

An absent or unresolved verdict is **inconclusive**, not successful detection.
A failed verdict must mark the expected defective claim unsupported to count as a
correct rejection. A rejection of another claim is `wrong_reason_rejection`.
Additional unexpected unsupported claims are retained in the JSON score. A positive
control rejection is `false_rejection`; a defective candidate approval is
`false_approval`. The command returns nonzero for errors or any non-correct result.

These labels compare reviewer judgments against fixture expectations. They do not
prove that the review rationale is sound or establish a general accuracy rate.
Repeated, varied tasks and separate human/host assessment remain necessary.
