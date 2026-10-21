# Harness reliability work — October 21, 2026

The owner clarified that useful coordination and completed work are the priority;
single-versus-multi-agent comparisons are secondary. The previous three failed
builds are failures to fix, regardless of whether the evaluation runner worked.
This change set uses saved traces and local tests, with **no additional API calls**.

## Findings and changes

**Messages disappeared from input after one delivery.** The audit retained them,
but an agent could lose an interface agreement after choosing its next action.
Context now includes up to ten recently delivered message previews (1,000
characters each, at most ten artifact references). `read_message(message_id)`
retrieves the complete original for its sender or recipient. Retention is rebuilt
from the audit after restart; it does not redeliver messages. Verifiers remain
isolated, and agents cannot read other agents' private exchanges. Older messages
remain in the audit and can be recalled by known ID; this is bounded recent memory,
not a general long-term memory system.

**Repeated actions were allowed until the ordinary budget ran out.** File writes
now return their hash and whether the bytes changed; identical writes do not
rewrite the file. Model and tool-call accounting still applies. Python builds
record each agent's observed activity separately from its claims. The guard:

- Warns after three consecutive repetitions of signatures in the last twelve
  monitored actions; stops after six. Test signatures include source and arguments;
  a new source or new check is distinct. Each agent has its own history, so an
  independent verifier's execution is never replaced by a producer's result.
- Also warns after six lead file updates with the same missing-deliverable list,
  and pauses after twelve. This catches small variations of the same module while
  other required files are never created. Creating a missing file, a new execution
  check, or a coordination action resets this count. It does not apply to workers
  as a project-wide completion requirement.
- Pauses a looping lead with a settled checkpoint. A looping worker stops and
  sends a blocker to its parent, which can take over. A looping verifier stops
  without violating the prohibition on peer persuasion. The task does not
  automatically spend more money or replay tool calls after a pause.

These are conservative heuristics, not semantic proofs of stagnation. Legitimate
retries/restorations remain possible before the thresholds, but prolonged valid
work can still need explicit continuation. The guard can miss different-but-useless
actions. Normal token, cost, time and turn limits remain in force. On explicit
continuation the repetition counters reset; saved files, messages and charges do not.

**Test failures fell out of recent action history.** Python context now retains
the latest relevant test outcome on the current source, with bounded failure
output and its event ID. Old-source results do not count. Reviewers see only their
own execution feedback. A later full-suite failure on the same source now supersedes
an earlier pass; it cannot be hidden by older green evidence. The guidance asks agents to compare a failing assertion
with the public requirements before altering either code or tests, and removes
the suggestion to rerun unchanged failing tests. It does not bless deleting tests
or weakening the requested behavior.

**Workers treated whole-project requirements as their own assignments.** In the
fixed pilot, workers edited other workers' modules; no peer handoff messages were
sent. Workers now receive a distinct subtask completion scope, no final-project
manifest template, and project omissions labeled as integration context rather
than their own missing deliverables. Leads are guided to coordinate active workers
and wait for handoffs before final tests/review. Observed contribution records show
which files a worker wrote and whether current bytes still match its last write.
This first stage provided visibility and guidance. The subsequent
[file ownership implementation and live validation](file-ownership-2026-10-21.md)
adds enforced ownership, transfers, automatic handoffs and worker stage feedback.
