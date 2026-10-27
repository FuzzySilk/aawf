# Continuation and review coordination

Updated October 26, 2026.

Two different mistakes can look like a broken or duplicated review: an agent
acting on an old stop message, and a lead selecting review evidence instead of
the artifact that was reviewed. The controller now provides clearer current state
and explicit guidance for those cases.

## Current state after continuation

Unfinished agents keep their IDs, tools, histories, counters and accumulated costs.
Their status becomes pending and their summary says they resumed. The previous
summary remains in `last_result.previous_stop_reason`; it is not presented as a
current blocker. Completed agents and verdicts are retained unchanged.

The controller writes the complete resumed roster before starting model calls.
Restore preflight itself writes nothing, so dashboard validation does not mutate
a stopped run. Agent context explains that `agents`, `verification_status` and
`budget` describe current state while old messages/wait results are historical.

The stateless OpenAI adapter normally adds the actual most recent function call
and result to its request. On the first resumed decision it instead uses current
context with the saved history, without attaching the old exchange after that
context. This prevents an obsolete wait result from occupying the newest tool
output position. New actions restore the ordinary call/result presentation.
No action is automatically replayed, and API accounting is unchanged.

The adapter continues to manage context explicitly, as described in the
[official OpenAI conversation-state documentation](https://developers.openai.com/api/docs/guides/conversation-state).
The choice to suppress this old exchange at a continuation boundary is an AAWF
design decision, not a promise that a model will always interpret history correctly.

## Reusing reviewers and choosing deliverables

- Repeating a request for an active or completed review returns that reviewer and
  its current review status. It does not create another agent.
- Requesting review again when the assigned reviewer is paused or budget-exhausted
  raises a budget boundary and pauses the requester. Continue the existing run with
  sufficient total limits; the host will not silently reset that review's account,
  turns or lifetime slot. Explicit cancellation/failed-agent recovery are unchanged.
- Review metadata identifies verifier-authored artifacts and the candidate they
  relate to. Completion feedback directs the lead to inspect that candidate before
  deciding which artifact to deliver.
- A review note does not inherit approval from its candidate. If the task really
  requires delivering the review itself, it still needs its own independent review.
  The host never silently changes the lead's selected artifact IDs.
- A revised artifact remains unreviewed even if an earlier version passed. Failed
  or unresolved reports, source checks, permission rules and acceptance gates remain
  binding. Fresh reviewers still cannot see unrelated reviewer findings.

## Validation and limitations

Offline regression tests cover a budget-exhausted lead/reviewer pair that resumes
and completes using the same IDs and accumulated costs; historical wait results;
roster publication before model calls; no writes during restore preflight;
provider payload construction; suspended reviewer reuse; review-note selection;
and no inherited approval for notes or revised candidates.

These changes improve orchestration and context. They do not establish that an
answer is complete or that its citations support its claims. Source inspection
coverage and research-quality controls remain separate planned work. Real-model
behavior after these coordination changes still requires targeted live validation.
