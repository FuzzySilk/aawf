# Programming coordination and live validation — October 21, 2026

The priority is a useful agent harness: workers should finish distinct pieces,
communicate usable handoffs, and let the lead integrate and independently verify
the result. Mode comparisons remain optional diagnostics.

## Implemented

`aawf/ownership.py` now enforces exact file assignments in Python program mode.
An adaptive producer can include `files: ["module.py"]` in `spawn_agent`, or
use `assign_files` with a direct child's agent ID. An empty assignment is an
investigation-only scope. Assignments grant no additional tools or permissions.

A worker with an explicit assignment cannot write outside it. Otherwise, the
first write claims an unowned path. Other producers, including the lead, cannot
overwrite it while it belongs to that worker. Transfers reject overlapping paths,
case aliases, directory/file prefix collisions and invalid workspace paths.
Multi-file conflicts are checked before assigning files or consuming an agent slot.

On worker completion, the host requires an owned handoff artifact when the worker
has files or an explicit scope, records the actual file hashes (including missing
files), returns ownership to the parent, and sends a HANDOFF with artifact IDs.
The record distinguishes observed bytes from claims of correctness. A full parent
mailbox can suppress immediate delivery, but the durable handoff remains visible
in the parent's workflow context. The lead can reclaim a stopped descendant branch
with `assign_files`, or cancel/await it first. Active grandchildren must finish
or be cancelled before their parent can hand off.

Ownership and handoff records use the audited Store and survive settled checkpoint
continuation. Verifiers cannot acquire writable files and receive no producer
handoff context. The controller, budgets, Docker isolation, final-source checks
and independent verification gates remain in place.

For host-configured fixed teams, `task.context.fixed_file_assignments` is a list
aligned with `fixed_subtasks`, for example:

```json
{
  "fixed_file_assignments": [
    ["text_stats.py"],
    ["line_filter.py"],
    ["toolbox.py"]
  ]
}
```

The three programming cases now provide structured assignments (case version 2).
They are not directly comparable to version 1 without disclosing that change.
The GUI supports optional explicit per-worker file assignments; see
[typed reviews and file assignments](review-and-file-assignments-2026-10-21.md). Adaptive agents can use the
new actions without a GUI change. Existing saved files with no ownership record
are claimed when first written; historical ownership is not invented.
