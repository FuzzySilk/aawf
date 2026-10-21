# Typed reviews and visible file assignments

Date: October 21, 2026

## Why this change

The successful five-agent text-toolkit run still wasted calls correcting review
submissions. The generic action envelope validated an action name and a JSON
string, but did not constrain the nested review fields. Reviewers sometimes
omitted published evidence or placed execution-event IDs in artifact-reference
fields. These were host rejections, not failures of the underlying program.

File ownership was already enforced by the host, but the dashboard only accepted
worker objectives as free text. Users could not supply structured file scopes or
see the current ownership table and completed handoffs.

## What changed

OpenAI verifiers now receive a strict `aawf_verification_report` function. It has
typed verdict, findings, evidence, confidence and criterion-check fields. Artifact
references and execution-event references have separate fields. Available own
artifact IDs, execution-event IDs and host criterion IDs constrain the choices.
Inspection and unchecked criteria cannot cite execution events; execution criteria
must cite them. The generic function no longer advertises review submission to
verifiers. Other provider implementations keep the same controller action contract.

Local shape validation rejects malformed native submissions before dispatch and
records sanitized failure categories with token usage. Existing bounded recovery
and budget reservations apply unchanged. Previous executed calls are supplied as
history, never replayed by the host. The controller still checks the verifier role,
evidence ownership, independent execution, criterion coverage, source hashes and
verdict consistency. A valid JSON schema is not proof of correctness.

The dashboard now accepts optional per-worker file lists in fixed-team Python
build mode. Duplicate paths, case aliases, file/directory collisions and unsafe
paths are rejected before launch. Assignments persist with the task on continuation.
The Files tab shows current ownership and recorded handoffs, including files that
were missing at handoff. Agent cards show owned-file counts and read-only reviews.

## Using it

Restart the dashboard server to load the Python changes, then reload the page.
Enable **Build & test a Python program**. Under **Advanced settings**, choose
**Fixed team**, enter one worker objective per line, and enable **Assign writable
files to each worker**. Enter relative file paths, one per line, for each worker.

An empty file list means that worker cannot write files. Leave the option disabled
to retain automatic first-writer ownership. The lead can write unassigned files
for integration and receives workers' files when they finish. Explicit assignment
does not guarantee a file exists or is correct. Continue to use required output
files and acceptance criteria for those checks.

Unchanged objective text retains its file list when reordered. Editing an
objective clears that worker's list; review the displayed lists before launch.
Form preferences survive reload. The Files tab also works on older saved runs
that already contain ownership records.
