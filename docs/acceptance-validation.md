# Requirement-by-requirement validation

New tasks use validation version 1. The host assigns stable IDs to the original
objective, each success criterion and each constraint. Models cannot remove or
replace those requirements. Put separately testable requirements on separate
lines in the GUI's **What does success look like?** box, or repeat CLI
`--acceptance`. Include documentation and expected error behavior explicitly.
The objective remains a required item even when no separate criteria are supplied;
AAWF does not claim to have automatically extracted every clause from prose.

## Review and completion

Every independent review records a `criterion_checks` list. Each row includes:

- Host criterion ID and text; status `passed`, `failed` or `unverified`.
- Method: inspection, execution or not checked, and a specific rationale.
- Evidence artifacts published by this verifier, also cited in the overall report.
- For execution claims, IDs of this verifier's actual sandbox execution events.

The host rejects unknown/duplicate IDs, missing evidence and passing verdicts with
any missing, failed or unverified row. Failed/unresolved reviewers may stop early;
omitted requirements are recorded as unverified. Execution references must identify
real sandbox completions by the same verifier. Passing execution claims require a
successful result and, for program manifests, the matching source hash. Producer
or other-verifier evidence cannot substitute for the reviewer's own evidence.

Overall verdicts must agree with the checklist: failed requires a failed criterion,
unresolved requires an unverified criterion, and passed requires every criterion
to pass. A malformed report submission is a correctable invocation error, not a
reason to mark correct source as failed. Program context includes an exact manifest
template so incorrect field names do not repeatedly send a candidate back to review.

The accepted review is bound to a hash of the host requirement contract as well as
its immutable candidate artifact. Existing program checks still require the exact
manifest, required files, current-source reads and independent full-suite execution.
Failed criteria are visible to the lead for revision; subsequent reviewers remain
isolated from earlier reviewers' conclusions.

Single-agent mode remains the explicit baseline without independent verification.
Its results do not gain a passing independent checklist merely by completing.

## Independent behavioral checks

Python build mode adds `run_check(code, timeout_seconds=30)`. It executes reviewer
assertions against a fresh source snapshot in the same restricted Docker sandbox
as `run_tests`: no host mounts, network, credentials or persistent writes, with the
existing resource/output/timeout limits. Check source is bounded to 24 KB and
recorded in the normal tool audit; result metadata includes its hash and the
candidate source hash. Generated code never executes in the host interpreter.

A version-1 Python review needs its own successful `run_check` in addition to its
own successful full-suite run. Reviewers are instructed to choose a meaningful
edge case or counterexample beyond the producer's tests. They can import modules,
create temporary fixtures and invoke the submitted CLI inside the container.
Changes inside that container are discarded, leaving submitted source intact.

The OpenAI adapter uses a strict native `aawf_run_check` function with a direct code
string, avoiding nested JSON encoding. Its default timeout is 30 seconds. The host
tool API supports integer timeouts from 1 to 60 seconds for custom providers.
Calls follow existing tool permissions, accounting and cancellation; this does
not grant source-editing rights to verifiers.

## Reports and continuation

Python repair attempts additionally use a [persistent producer checklist](repair-coordination.md)
before re-review. These notes track claimed fixes and do not substitute for the
independent criterion assessments described here.

The dashboard's Verification view and HTML/Markdown reports display the checklist,
including rationale, evidence references and execution event IDs. Inspection is
explicitly labeled as reviewer judgment, distinct from recorded execution.
Each checklist is associated with its reviewed artifact; earlier drafts' results
do not establish acceptance of a final revision. Runs without reviews show
unverified requirements rather than a green checklist.

New checkpoints retain the contract and validation version across continuation.
Historical checkpoints without a version retain legacy rules; they are not silently
upgraded or retroactively certified. Historical reports say no checklist was
recorded. Start a new task to use stronger validation for older saved source.
Library users can explicitly select `Task(validation_version=0)` for historical
compatibility; the GUI and CLI create version-1 tasks and expose no downgrade.

## What these checks do not prove

The host validates coverage and provenance, not the truth of arbitrary prose.
A reviewer can still misunderstand a requirement, cite an irrelevant test or run
a trivial assertion. A successful process exit is not proof that a check is
meaningful. Producer-written code/tests and reviewer-written probes remain
untrusted code; Docker is the execution boundary, not a correctness oracle.

The next step is a suite of host-authored acceptance cases, including hidden
counterexamples and human assessment of documentation. Repeated trials should
measure missed requirements and false approvals, not just successful runs.
