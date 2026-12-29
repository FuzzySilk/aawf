# Repair coordination — October 21, 2026

The stronger reviewer caught defects, missing tests and missing documentation,
but the lead sometimes repaired only the function before spending another review
slot. A different source hash proved that something changed, not that every
finding had been addressed.

## Bounded automatic review for program adapters (2026-12-29)

The warehouse adapter calls `aawf.program_recovery.review_program` from the
lead after its first passing full suite. This example assumes a generator
adapter that already dispatches AAWF decisions and sends the next lead context
back into the generator.

```python
yield from review_program(
    context, title="Sensor pipeline", summary=delivery_summary,
    files=current_files, editable=["wire.py", "alarm.py", "calibration.py",
                                   "station.py", "README.md"],
    propose=propose_repair, max_repairs=2,
)
```

Pass the complete current path-to-text mapping, including the existing tests.
Supply explicit editable production and documentation paths. The proposal
generator receives the report, outstanding items, current files, editable
paths, a fresh test filename and prior attempt feedback. Yield the adapter's
usual metered model request, then return the JSON text of the plan. Keep model
reservation and settlement in the provider, including malformed proposals.
Each model call must have its own reservation.

For example, a documentation-only rejection with one outstanding requirement
might produce the following plan. File values are full replacements.

```json
{
  "changes": {"README.md": "Run python -m unittest discover -v in the project directory."},
  "notes": {
    "acceptance_4": {
      "summary": "Documented the test command and working directory.",
      "files": ["README.md"]
    }
  }
}
```

The loop checks all plan entries before the first write. Individual writes
remain separate audited actions. A failed later action can leave a partially
edited workspace. The controller checks the actual changed paths, binds
producer evidence to successful suite events and enforces independent review.
A new verifier reads all submitted files, including added tests. It must judge
the full contract independently of the previous verdict.

The attempt limit applies to one invocation. The host retains its cumulative
budgets and rejected snapshots across restarts. Adapter generators are not
serialized. A continuation must inspect the saved state and account for prior
attempts before starting another loop.

## Challenging a generated expectation

An adapter can pass `test_review=(path, original, requirements, judge)` to
`review_program` for one eligible review during its repair loop. The trusted
adapter must bind a newly created lead test to its original text at creation.
Never register user files, worker baselines, imported tests or hidden checks.
The helper checks the supplied bytes against the adapter's file map. It relies
on that adapter for provenance and judge isolation.

For a failure before the first publication, use the same policy once and
consume it before entering the repair loop.

```python
from aawf.test_challenge import challenge

policy = ("test_station.py", original_lead_test, signed_rules, judge)
if context["last_result"]["success"] is False:
    context = yield from challenge(context, current_files, *policy)
    policy = None
# Continue only after a passing full suite. Pass test_review=policy to review_program.
```

Implement `judge(view)` as a generator using a separately budgeted, stateless
review request. It receives requirements, numbered test source and failing
case names. Withhold implementation, observed output and lead conversation.
Treat tests as untrusted data. Return the JSON string `[]` when uncertain or
when the implementation is at fault. Otherwise return a JSON string like

```json
[{"line": 3, "expected": -375, "quote": "125 * raw - 375", "reason": "Substituting zero gives 0 minus 375."}]
```

Only direct, single-line `self.assertEqual(actual, literal)` calls in failed
unittest methods qualify. Expected values can be integers, integer lists or
`None`. The host checks the exact quote, line and shape, then renders the
literal itself. The judge assesses meaning. A quote match alone cannot prove
a calculation. Invalid batches leave all assertions intact. Inspect
`test_challenge` for the original and ruling, and the subsequent write and
suite events for what actually happened. Require independent final review.

## Implemented behavior

Python program mode now gives the lead a persistent `host_workflow.repair_checklist`.
It contains every failed or unverified criterion from the latest program review,
including the objective and documentation requirements. Passed criteria are not
repair obligations, but the next independent review must still check all original
requirements. Legacy reviews without a criterion checklist keep their existing
review rules.

The lead fixes the files, reruns the full suite on the final bytes, publishes
producer evidence and a final manifest, then calls `record_repairs` once with a
note for each outstanding criterion. Partial submissions are saved, but cannot
admit another verifier until the missing notes are supplied.

Each note contains:

- The host criterion ID and a concrete explanation of the change or new check.
- Changed filenames, checked against host-captured hashes from review admission.
  Historical reviews without those hashes explicitly report an unknown baseline.
- Producer evidence published after the rejected review. The candidate itself and
  earlier reviewer conclusions cannot substitute for producer repair evidence.
- Optional execution IDs. When supplied, these must refer to successful producer
  sandbox checks after the review, on the exact current source snapshot.

Notes are bound to the candidate ID, source hash and rejected review ID. New
source, a new candidate or a newer review requires matching notes. New reports
determine the next outstanding checklist. Existing notes and host file baselines
live in the append-only store, so clean continuation retains them without
replaying tools. Notes do not change old verdicts or approve any deliverable.
The existing prohibition on re-reviewing unchanged failed/unresolved source is
retained; repair notes cannot override it.

The checklist gate operates before creating another verifier or allocating its
account. One program review must finish before a different candidate can start
review. Fresh verifiers receive neither the repair checklist nor earlier review
conclusions through the new context fields. Existing current-source reads,
full-suite execution, independent probes and requirement checks remain mandatory.

## Slots and spending

`host_workflow.review_planning` recommends preserving slots for an initial review
and a possible re-review. When independent verification is required, model-driven
worker spawning cannot consume the last free lifetime slot. This does not force
delegation, increase the host limit, recycle stopped agents or reserve money.

The context shows the largest observed completed-review token/cost usage and the
remaining budget after that amount. With no review history, estimates are unknown.
These are advisory planning figures, not a prediction or admission guarantee;
ordinary shared budget reservations still govern every model/tool call. The lead
can work directly, use active workers, or stop for host continuation with larger
limits. In fixed-team mode, the existing host assignment rules still apply.

## Visibility

The human-readable report includes **Repair history**, with candidate/review IDs,
changed files and evidence references. It explicitly labels the entries as
producer claims. JSON records and the full audit timeline remain available.

The lead also receives a concrete repair-note template and a suggested full-suite
action when current-source tests are missing. The OpenAI adapter advertises a
strict native `aawf_run_tests` function alongside `aawf_run_check`. Both still pass
through the same tool permissions, snapshot checks and accounting. Running checks
or invoking unittest inside `run_check` does not replace the required `run_tests`.
Stage-specific guidance distinguishes publishing a manifest, publishing producer
evidence, recording notes and requesting review. The checklist separately lists
eligible producer artifact IDs and successful execution-event IDs. Manifests
cannot serve as repair evidence, and an evidence artifact containing a source hash
alone cannot be mistaken for the final manifest. These are suggestions and validated
references; the host does not fabricate repair claims or dispatch actions for the lead.

## Scope and limitations

### Typed repair submission — November 3, 2026

The OpenAI adapter offers `aawf_record_repairs` to a program lead once a current
candidate, outstanding review criteria and eligible producer evidence exist.
Its strict schema supplies the current candidate/review IDs, criterion IDs,
actual changed-file choices and eligible artifact/execution references. Empty
known file/check sets allow only `[]`; historical unknown file baselines retain
their previous host behavior. Files mean changes since the latest rejected
candidate, not every file repaired earlier in the run. New inspection or test
evidence can use `files=[]` without implying a code change.

The model still writes the claims and selects relevant evidence. The host checks
permissions, source freshness, coverage and provenance again at dispatch. A schema
generated before a source change grants no authority over the new snapshot.
Generic historical repair actions remain readable and dispatchable through the
same checks. Recording notes never supplies an independent passing verdict.

See [implementation, validation and remaining limits](repair-admission-2026-11-03.md).

This implementation covers the single shared Python program workspace. Generic
research/planning artifacts continue using the existing revision workflow; they
do not acquire an inferred global repair relationship.

The host validates checklist coverage, file differences and evidence provenance.
It cannot prove that a change actually fixes the cited requirement, that prose
evidence is accurate, or that an executed assertion is meaningful. A lead can
still make incorrect claims; independent re-review must reject those claims.
This is not a learned scheduler, a semantic repair engine, or guaranteed completion.
Broader repeated autonomous trials and host-authored acceptance cases remain needed.
