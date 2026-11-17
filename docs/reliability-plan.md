# Reliability before feature expansion

This plan records the early reliability work. For current priorities and completed
milestones, use the [roadmap](ROADMAP.md): a configurable harness and bounded swarm
research are now being developed alongside reliability. A successful lead-plus-verifier run is necessary evidence,
but does not demonstrate useful worker delegation or a multi-agent advantage.

## First correction: temporary reservation contention

Previously a failed model-budget reservation immediately stopped the agent, even
when another in-flight call temporarily held the needed allowance. When that
agent was the lead, task shutdown could cancel an otherwise viable review.

The controller now distinguishes spent budget from unsettled reservations. If a
request fits the remaining unreserved ceilings but not the currently available
allowance, it waits for settlement without sending an API request or consuming a
model turn. It then refreshes context/estimates and retries ordinary admission.
Inbox messages survive this refresh. Settling actual usage can still exhaust the
budget; uncertain calls still consume their full reservation. Task deadlines,
cancellation, overrun detection and hierarchical accounting remain in force.
`MODEL_BUDGET_WAIT` makes the wait visible in the audit timeline. This does not
guarantee review headroom, fair scheduling, affordable child budgets or completion.

Regression scenarios cover independent token contention, cost contention, both
combined, review completing after settlement, genuine exhaustion after settlement,
deadline cancellation with unknown-usage accounting, and messages arriving during
the wait. These deterministic tests validate the controller, not model quality.

## Next validation gates

1. Keep an offline baseline across single, fixed and adaptive fixture modes. Use
   repetitions and preserve every result; do not describe scripted scores as LLM
   performance.
2. Freeze a small realistic task set: one coherent task best done directly, one
   with independent investigation/implementation subtasks, and one needing a
   repair after failed verification. Specify tools and acceptance checks up front.
3. Repeat real-model runs with the same model, settings and total budgets. Record
   successful useful worker contributions, rejected spawns, review/revision costs,
   actual completion, unnecessary repeated actions and accounting gaps. Report
   failures as well as successes. The single-agent verification asymmetry must
   remain explicit.
4. Change one coordination behavior at a time and rerun the same cases. Prioritize
   undersized child budgets, lifetime review slots, evidence-backed claims and
   recovery from failed workers/reviews. Do not force delegation to improve counts.

Completion of this plan requires repeated real-model evidence. More tools, a larger
budget or a passing scripted benchmark alone do not establish adaptive reliability.
