# Host-assembled program publication and explicit completion

Date: October 23, 2026

## Why this changed

Leads previously reconstructed source hashes, filenames and test references in a
generic artifact. They also sometimes completed with an unreviewed artifact even
when another publication of the same source had passed review. These mistakes
consumed model calls without improving the program.

## New behavior

- `publish_program(title, summary)` is available to the integrated program lead.
  The host supplies the current source hash, exact saved filenames and the latest
  successful full producer-suite event on that source. It checks existing source,
  test and rejection prerequisites first and refuses publication while teammates
  are still active. The summary remains the agent's account of the result.
- Identical publication requests reuse the existing immutable artifact ID, including
  after continuation. Changed source, title, summary or producer execution evidence
  creates a distinct publication. No new publication inherits an old ID's review.
- `host_workflow.delivery` lists current-source manifests, their exact IDs, review
  status and mechanical completion blockers. Its `eligible_artifact_ids` field
  identifies candidates that pass the built-in program and controller checks.
  It is advisory; custom host acceptance and every normal gate run on completion.
- `complete_program(artifact_id, summary)` requires an explicit selection. It calls
  the existing completion path. It does not publish, pick an ID, request review or
  approve the program automatically. Generic artifact/completion actions remain
  compatible for existing providers and saved workflows.
- OpenAI program leads receive strict typed functions for both actions. The final
  artifact field is constrained to eligible IDs when available. Host enforcement
  remains authoritative even if a provider returns a forged or stale ID. Native
  and generic-wrapper transports use the same argument validation and accounting.
- Workers continue to publish ordinary handoff artifacts. Verifiers receive no
  delivery-candidate context and cannot call these lead-only actions. Reviewers
  still inspect source, execute their own suite/checks and assess each criterion.

The new functions use the existing strict format described in the official
[OpenAI function-calling documentation](https://developers.openai.com/api/docs/guides/function-calling).

## Boundaries and limitations

This removes mechanical metadata work, not the agent's decision when a program is
ready. Publication is not proof of correctness. Tests can be incomplete, reviewers
can miss defects, and a lead can still choose an unhelpful action. Failed snapshots
remain rejected; repair notes and fresh independent review are still required.
Current eligibility becomes stale if files, reviews, claims or agent activity change;
the host rechecks at execution. No new tools, filesystem access or budget allowance
are granted. Repeated identical publication attempts participate in the existing
progress guard rather than creating unlimited duplicate artifacts.
