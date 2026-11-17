# Preserving worker regression tests

Implemented November 3, 2026, after a team trial exposed lost coverage when the
lead rewrote a worker's tests. This guard retains executed worker tests outside
the editable program workspace and checks them against the integrated program.

## Capture and execution

At a worker or synthesizer handoff, the host looks for a successful `run_tests`
execution covering all handed-off file bytes and all owned Python test files in
the run's immutable execution environment. The latest relevant failure supersedes
an earlier pass. Eligible original tests are stored in the audited run database;
an ineligible handoff records why capture was unavailable.

After the lead or assigned verifier successfully executes the full current suite,
the host also runs each preserved suite in Docker. It copies the current program
into a disposable workspace and overlays the original test files there. The
delivered workspace remains unchanged, and generated code never runs on the host.

Each extra execution counts against the tool budget. No additional model request
is needed. Results bind the baseline, current source, environment and executing
agent; unchanged results can be reused by that same agent. A verifier executes
its own checks and does not inherit the producer's verdict. Source changes
invalidate prior results. Missing, interrupted or unavailable results cannot pass.

Readable reports include preserved-suite results and explicit test-change decisions.
The original tests and results survive clean pause/continuation. Historical
handoffs without captured baselines are not backfilled or silently regraded.

## Legitimate changes to a test expectation

A failing original suite blocks a passed review or final completion. It may enter
independent review so a reviewer can assess whether the program is wrong or an
original test expectation conflicts with the unchanged task contract.

The lead and assigned verifier can use `read_worker_test` to inspect exact original
test code, subject to their existing read permission. Only the assigned verifier
can submit `review_test_change`. That decision requires changed test files, its
own failed preserved-suite execution, reading every original test in that baseline,
reading the current source, successful current tests, independent assertions,
its own published evidence and a written rationale. It binds the specific
candidate and execution. It does **not** approve the program: formal independent
review, all existing completion gates and any host acceptance checks still apply.

## Validation and limits

- Offline suite: **382 tests, 366 passed and 16 opt-in skips**.
- Twelve focused regressions cover capture, failures, independent execution,
  permissions, explicit decisions, source/environment binding, caching, tool
  accounting, interruption and continuation.
- A real Docker control passed: rewritten tests missed an injected numeric-input
  coercion bug, preserved worker tests caught it, and a false passed review was
  blocked. Repairing production code allowed fresh review and completion.
- **No API credit was spent on implementation or those local checks.** A subsequent
  [live two-worker trial](worker-regressions-live-2026-11-03.md) passed at [amount omitted]:
  both original suites ran independently for lead and verifier, and all worker
  files survived unchanged. Live failed-suite recovery and explicit test-expectation
  decisions remain untested; this clean trial does not establish those paths.

This protects eligible recorded test cases, not arbitrary semantic correctness.
Capture currently requires one successful suite selection covering all owned
tests and current handed-off bytes; tests executed only with `run_check`, untested
files and unsupported naming/selections do not establish a baseline. An explicit
reviewer's rationale remains a model judgment and can be wrong.

The guard does not restore rewritten files automatically or add preserved tests
to the ordinary program ZIP. Baselines remain in the run database; users should
retain useful cases in the delivered test suite as well. Strict exact-file
retention metrics remain separate and can still fail even when this guard passes.
The earlier team's failed preservation assessment remains unchanged.

Run the focused Docker control without API access:

```powershell
$env:AAWF_DOCKER_TESTS='1'
python -m unittest tests.test_worker_regressions_docker -v
```
