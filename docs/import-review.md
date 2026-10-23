# Reviewing changes to imported projects

Agents receive a host-calculated list of actual added, modified, deleted and
unchanged files under `host_workflow.import_changes`. It compares the current
working copy with the original selected-file baseline. It does not include
unselected files or modify the original project.

This helps the lead and reviewer distinguish saved work from claims in artifact
summaries. The context also lists changed conventional test files and documentation.
Independent `run_check` assertions test behavior, but they do not add regression
tests to the downloaded program. Existing passing tests are not evidence that new
tests were delivered. File changes alone do not prove useful coverage or correctness.

Put independent deliverables on separate success-criteria lines, for example:

- Correct the reported behavior while preserving the public interface.
- Save a regression test that fails with the original bug and passes with the fix.
- Update the README's obsolete behavior description.

The framework still depends on reviewer judgment for semantic requirements.
Required files, source/environment identity, independent reads and passing tests
are mechanical prerequisites, not proof that every claim is true. A reviewer can
still overlook a requirement. Review the Changes tab and final source when it
matters; do not rely solely on a completed badge or confident summary.

For host-assembled program artifacts, the initial verifier view omits the
producer's completion summary and confidence. The canonical artifact and audit
record remain unchanged and can still be read explicitly. This reduces exposure
to a producer's claimed conclusion while preserving source and execution metadata.

`host_workflow.source_inspections` retains exact current files the verifier has
already read, including read-event IDs, byte counts and hashes. Up to 8,000 UTF-8
bytes of whole-file content stay visible across turns, prioritizing tests/docs.
Included content is explicitly complete; larger files have metadata and an
explicit omission flag, and can be reread. Changed files lose their prior-read
evidence. This supplements the existing read gate; it does not bypass it or infer
whether a test or document is correct.

For independently checkable validation, run additional host-authored behavior
checks and verify saved deliverables. A disposable mutation test can temporarily
restore the original bug underneath the delivered regression suite; that suite
should then fail. This is a useful targeted check, not a universal proof of
coverage. Never mutate the original project or the reviewed final workspace for it.

The [bounded review-control suite](review-evaluation.md) makes several of these
failure modes reproducible, scores false approvals separately from inconclusive
runs, and includes a positive control to detect indiscriminate rejection.
