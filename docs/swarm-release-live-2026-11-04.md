# First live peer-collaboration control: assessed November 4, 2026

**The live trial did not pass.** One lead, two same-problem workers and two
independent verifiers ran under the Collaborative Swarm preset. Direct peer
messages and workspace reads worked, but the run paused at its token budget
without an accepted final answer or a valid observed peer-use chain. S1 remains
open. See [the reproducible control and scoring rules](swarm-release-trial.md).

## Findings

Both workers published invalid schedules. One challenged the other's incorrect
claim that touching dependency endpoints were illegal, but their structured
findings, evidence citations and narrative claims did not consistently agree.
The direct exchange was substantive, yet insufficient to demonstrate successful
incorporation into the final work under this control.

Independent reviewers rejected the invalid candidates. The lead later produced
a schedule that passes the deterministic constraints, but it cited its own
findings as worker findings, lacked both completed worker submissions, and had
no remaining verifier slot for fresh review. It is an unverified draft, not a
successful final result. No acceptance or permission check was weakened.

The request context also grew unnecessarily. Read-only reconstruction at the
checkpoint measured roughly 255 KB of serialized request data, including repeated
objectives, artifact metadata and copies of the latest read result. Existing
program/research context projections do not cover this artifact-only workload.
Byte sizes are not billed tokens, and this measurement does not prove that large
context caused the reasoning errors.

Review allocation was a separate blocker: worker candidate review and the lead's
earlier review consumed both lifetime verifier slots. A higher token allowance
alone would not make another independent review available. Several publications
omitted required titles, and one general action contained malformed nested JSON.

## Next implementation priorities

- [x] Focus artifact-only context while preserving exact current evidence, the
  task contract, authorized recall, review independence and historical records.
  Measure byte/reservation reduction offline against saved contexts.
- [x] Make final-review capacity explicit in role guidance and investigate an
  optional host-declared final-review reserve. Preserve existing configurations;
  do not silently expand verifier pools or change old run policies.
- [x] Improve artifact publication schemas and role-specific workflow guidance,
  including required fields and evidence author attribution. Keep independent
  acceptance checks and reference answers outside agent instructions.
- [x] Run free controls for these failure paths before requesting another paid
  trial. Do not mark messaging capability as useful swarm effectiveness.

These are concrete S1 follow-ups, not replacements for the existing roadmap.
The first two implementation items were completed later on November 4;
[implementation and limits](swarm-efficiency.md). Their live effectiveness remains
untested. The assessed trial itself remains incomplete.
Typed publication and author-attribution guidance were also implemented later
that day, with free recovery/privacy controls; [interface and limits](artifact-publication.md).
This does not convert the original failed trial into a success or establish
improved end-to-end model behavior.
The original run and the subsequent approved retry are preserved separately.
No third paid attempt or budget increase was made.

## Local evidence

The first attempt failed under restricted socket permission, before any returned
model action, and conservatively accounted [amount omitted] as unknown usage. A
credential-free diagnostic isolated the permission issue; the runner now checks
reachability before creating agents. The separately approved retry capped at [amount omitted]
accounted [amount omitted]: [amount omitted] reported usage cost and [amount omitted] uncertain
accounting from an interrupted call. Combined accounted cost: [amount omitted], below
the original [amount omitted] ceiling. The local balance estimate is [amount omitted].

The retry made 45 model requests, yielding 43 actions, one malformed action with
reported usage and one interrupted request. Audit integrity and cost reconciliation
pass. Configured model: gpt-5.4-mini, no explicit reasoning effort. This is one
configuration on one small task, not a comparison of models or strategies.

Readable host assessment,
agent report,
measurements.

The last full offline suite passed 440 tests with 16 opt-in skips; after the
connection guard was added, all seven focused trial tests passed. No production
runtime changes were made during the live retry or assessment.
