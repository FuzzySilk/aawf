# Focused worker context and review readiness

Date: October 21, 2026

## Implementation

Python workers and synthesizers now receive a deterministic focused context view.
It preserves the complete public objective, acceptance criteria and constraints,
the agent's assignment, fork snapshot, messages, ownership, available tools,
budgets and latest action/result. It retains own/parent artifact metadata and
artifact references from current/recent messages and fork snapshots.

The view defers unrelated artifact metadata, other agents' detailed summaries,
duplicated final-project fields and older bulky results. Older results exceeding
2,000 UTF-8 bytes get labeled summaries; errors and the most recent result remain
intact. Execution summaries retain outcome/hash fields and output tails. Artifact
and source reads have retrieval guidance. Re-reading a file returns current bytes,
not the historical version. Full historical results remain in the audit/checkpoint.

The new `read_context` action retrieves selected broader metadata sections using
the original role and feature filters. It cannot inspect another agent's private
context or consume messages. Existing source/artifact/message reads and agent
queries remain available within their existing permissions. Repeated unchanged
context retrieval participates in the existing no-progress guard.

The lead and verifier retain their full context views. Verifiers also receive
`host_workflow.review_readiness`: unmet passing-review prerequisites, concrete
read/test actions where appropriate, and whether mechanical prerequisites are
currently satisfied. The same prerequisite function enforces the passing-report
gate. Source changes invalidate the relevant checks. Failed/unresolved reports
remain possible without completing passing prerequisites; failed tests do not
prompt endless unchanged reruns. Criterion coverage, evidence provenance and
semantic correctness remain separate obligations. A ready checklist is not a pass.

The existing native call/output history is retained, following the official
[function-calling interface](https://developers.openai.com/api/docs/guides/function-calling).
No provider/model migration, API-managed summarization, extra summarization calls,
credential change, or expanded execution permissions were introduced.

The adaptive trial exposed another avoidable failure: the adapter rejected tool
calls delivered through the general action wrapper solely because a dedicated
native function existed. It now validates either transport against the **same**
exact native argument keys and string types, then dispatches once through the
same host permissions and accounting. Missing/extra fields and wrong types still
fail; no arguments/defaults or source bytes are repaired. Sanitized diagnostics
record `normalized_native_tool_call` when this compatibility path is used. The
rejected trial responses were not retained raw, so their individual argument
validity cannot be reconstructed from the diagnostic category alone.

## Accounting and measurement

`MODEL_REQUESTED.context_profile` records original/projected context byte counts,
the number of deferred artifact entries and compacted history results. These are
diagnostic measurements of the same request context before/after projection,
excluding profile metadata and provider instructions; they are not billed tokens
or proof of equivalent end-to-end cost savings. Actual provider usage still
settles against a reservation based on the actual request payload. Re-reading
information can cost calls, so completion and real usage must also be measured.

No checkpoint data is replaced by a compacted model view. Continuation preserves
original history, ownership, charges and executed-action records.
