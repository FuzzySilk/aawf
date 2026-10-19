# Coding reliability and limits

- Typed native file actions avoid manually double-encoding source as nested JSON.
- Manifests enumerate exactly the current saved source snapshot.
- Optional host-owned required filenames must exist before review and completion.
- Reviewers read current source/README files, execute the full suite themselves,
  and run their own independent assertions in the disposable sandbox.
- Failed or unresolved reviews cannot be bypassed by publishing identical source
  under another artifact ID. Revisions require fresh execution and review.
- Host criteria require an evidence-backed checklist. Execution claims reference
  actual verifier-owned events on the candidate snapshot.

These checks establish coverage and evidence provenance, not semantic correctness.
AI reviewers can miss defects; generated tests can be weak, and a successful probe
can be trivial. Independent host-authored acceptance tests and human inspection
remain useful. Leads can also stall during repair or use their available review slots.

See [acceptance validation](acceptance-validation.md) and [test commands](validation.md).
