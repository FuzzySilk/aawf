# Bounded peer-collaboration trial

Prepared November 4, 2026. This is an S1 control for the Collaborative Swarm
preset, using a fictional deployment-planning problem. It does not deploy software
or implement AAWF's internal scheduler.

Two workers inspect the same seven-job plan with different declared approaches:
construct a feasible correction, and audit dependency/resource counterexamples.
They can send findings directly to each other. The lead compares both submitted
plans, publishes a final artifact and requests an isolated independent verifier.
The host additionally checks every job, dependency, resource overlap and deadline.
No file, network, Docker or application execution tools are granted.

New runs use the V5 final-review reserve: one of the two existing verifier slots
is protected until the lead has a synthesis covering every completed worker
submission. [Capacity rules](swarm-efficiency.md). Older saved V4 trials keep
their original policy and results.

## Running the control

From the repository root, the default command is free:

```text
python examples/swarm_schedule.py
python -m unittest tests.test_swarm_schedule -v
```

The preflight accepts a known valid plan and rejects six defective cases. Tests
also exercise the real controller with a scripted provider and reject unsupported
peer-use claims. Scripted costs are synthetic accounting fixtures, not API charges
or evidence of model effectiveness.

After configuring your own `.env` and choosing a paid cap, run once into a fresh
directory. For example, with a [amount omitted] total cap:

```text
python examples/swarm_schedule.py --live --max-cost 1 --output runs/swarm_release
```

The runner requires an explicit cap and refuses a nonempty output directory.
It never starts a second paid run or increases the cap automatically. Ordinary
live startup checks socket reachability without sending an API request, credentials
or task data, before creating agents. This catches local connection restrictions;
it cannot guarantee later API success. Ordinary
budget reservations may pause the run before the numerical cap is reached.
There is no continuation command in this example yet; saved artifacts, audit
events and the controller checkpoint remain available. A future continuation
must restore this example's host acceptance and read-observation hooks before
claiming equivalent validation. A generic continuation alone is not equivalent.

## What counts as evidence

The assessment reports two separate outcomes:

1. **Task acceptance:** framework completion, independent model verification and
   a final plan passing the deterministic host constraints.
2. **Observed peer use:** a correct baseline finding was published by one worker,
   sent directly to a different worker, delivered, actually returned by a host
   workspace read, and subsequently cited by that recipient's valid plan. The
   recipient plan must correct a job implicated by the finding and appear in the
   final result's evidence lineage.

Greeting messages, claimed reads, invalid diagnoses, missing delivery, lead relays,
verifier messages, plans published before the read and abandoned candidates do
not meet the second condition. No runtime permissions or verification requirements
are relaxed to obtain a positive result. Read receipts are produced by a trusted
runner observer, not by an agent assertion.

A person must still inspect the finding explanation and the recipient's summary.
The automated score cannot establish semantic influence. Both workers see the
same flawed baseline, and collaboration is explicitly requested. Even a positive
result establishes only task-directed observed use on this fixture; it cannot
prove a causal benefit over independent work, spontaneous collaboration, general
reliability or superiority to a single agent. Those require separate comparisons.

## Saved output

- `experiment.json`: exact task, organization, tools/capabilities, acceptance,
  budget, sanitized model settings, case and runner hashes; no API key.
- `result.json`, `usage.json`: framework result and cumulative accounting.
- `acceptance.json`, `acceptance.md`, `acceptance.html`: host checks, peer-use
  chains, role counts, audit/accounting checks and explicit interpretation limits.
- `trace.sqlite`, `trace.html`, `trace-report.html`: durable events, artifacts,
  model decisions and a readable report.

The ordinary report contains the final plan and agent contributions. The separate
acceptance report distinguishes task correctness from collaboration evidence.
The runner leaves semantic assessment marked `pending`; a dated human/host review
should record its reasoning separately without modifying the original trace.

These manifests are specific to this example. General experiment manifests,
population-over-time measurements and cross-condition comparisons remain on S2–S6.

The [first live trial assessment](swarm-release-live-2026-11-04.md) records an
incomplete outcome, including context duplication and exhausted review capacity.
Direct messages alone did not meet the useful peer-collaboration milestone.

## Local evidence

Preparation only: free preflight and six regression tests pass, including a full
scripted two-worker/controller/verifier cycle with reconciled synthetic usage.
Full offline suite: 456 tests, 440 passed and 16 opt-in skips. Live validation is
still pending. The first approved attempt failed immediately under restricted
network permission, with no returned actions. Its [amount omitted] conservative unknown
usage remains recorded; this is not confirmed provider billing. A subsequent
credential-free diagnostic reproduced the local socket denial and succeeded with
the required permission. The new connection guard and seven targeted tests pass.
No automatic retry occurred. Original assessment.
