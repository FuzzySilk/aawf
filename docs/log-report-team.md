# Two-worker programming validation: log report

The [example request](../examples/log_report_team.json) asks a fixed team to create
a Python standard-library JSON-lines log summarizer. It is a practical coordination
test, not a single-versus-multi comparison or a claim that fixed teams are optimal.

## Responsibilities

- Worker 1 owns `log_reader.py` and `test_log_reader.py`: input validation,
  whitespace normalization and physical-line error diagnostics.
- Worker 2 owns `log_summary.py` and `test_log_summary.py`: exact level/service
  counts, deterministic ordering and preservation of input records.
- The lead owns `log_report.py`, `test_log_report.py` and `README.md`: CLI,
  subprocess integration tests, documentation and final delivery.
- An independent verifier inspects the final source, reruns the full suite and
  performs its own checks. A fifth lifetime slot permits a fresh review if needed.

Fixed mode communicates through the lead. Explicit file assignments preserve
ownership until handoff. Worker counts alone are insufficient: inspect actual
write events, focused test results, handoffs and whether their code survives in
the integrated program. This does not measure autonomous delegation decisions.

## Running the example

Start the local dashboard with `python -m aawf gui` and enable Python build mode.
Use the example's objective, acceptance criteria, fixed worker assignments and
required-file list. The JSON is the dashboard run-request format, not a Python
script. Docker must be running with the standard-library image prepared.
The example now selects the [Log report CLI host acceptance profile](host-acceptance.md),
which blocks final completion if its behavioral checks fail. Select that profile
under **Independent acceptance checks** when entering this example manually.

The example caps the entire team at [amount omitted] five lifetime agents, 600 seconds and
4,096 output tokens per call. These are ceilings, not a promise of completion.
There is no automatic extra run or budget increase. Live execution uses the
owner's configured model and prices and consumes API credit.

The finished CLI is intended to run as:

```text
python log_report.py application.jsonl
python log_report.py application.jsonl --service api
python -m unittest discover
```

The example specifies the exact JSON input/output contracts and error behavior.
Download the saved source ZIP only after inspecting its run status and acceptance
results; exports from paused runs can contain unfinished work.

### Reproducible command-line trial — November 3, 2026

The full source checkout now includes a guarded runner using the same request:

```text
python examples/log_report_team.py --output runs/my-team-control
```

This free preflight creates a new directory and exercises the host checks in
Docker against a correct fixture and three deliberately defective fixtures:
wrong physical line numbers, missing zero-count levels, and invalid-UTF-8
tracebacks. Their deliberately weak producer suites pass; host checks must reject
the three defects. Reference source is never copied into the agent workspace.

After inspecting the preflight and choosing to spend up to the example's [amount omitted] cap:

```text
python examples/log_report_team.py --output runs/my-team-control --live
```

The runner requires the exact preflight request, check fingerprint and immutable
Python environment. It starts from an empty program workspace, records a single-use
marker before API calls, and refuses accidental repeat launches. No automatic
paid retry or budget increase occurs. A paused run retains its normal checkpoint
for explicit GUI/CLI continuation. Current model/prices come from your local `.env`;
saved provider metadata excludes the key.

After agents stop, `acceptance.json`, `acceptance.md` and `acceptance.html`
separately report framework completion, model review, host completion checks,
fresh Docker tests/behavior checks, worker contributions and reconciled cost.
`trace-report.html` retains the ordinary per-agent report. A passing automated
assessment also exports `log-report-verified.zip`; README commands and examples
remain explicitly pending manual assessment, not silently approved by the export.

Worker contribution checks require both distinct file assignments, completed
workers, actual writes, host-observed handoff hashes and owned artifacts, plus
successful worker tests on those exact bytes in the selected environment. All
assigned worker files must survive unchanged in the integrated source for this
conservative check to pass. Lead-only tests, stale tests, unexecuted claims and
mere agent counts are insufficient. Legitimate lead revisions need separate
inspection; this measure does not infer semantic attribution from edited code.

Validation on November 3: the full offline suite ran **369 tests (354 passed,
15 opt-in skips)**. All four Docker control expectations passed separately, with
zero API requests. New regressions reject stale worker tests, wrong environments,
lead-only test evidence, missing writes/handoffs, rewritten worker output and
duplicated assignment coverage. The subsequent live outcome is recorded below.

## Independent acceptance

Before a live trial, validate separate host-authored checks against a known-correct
fixture and deliberately broken fixtures. Checks should cover parser validation,
line diagnostics, zero-count levels, service ordering/filtering, CLI subprocesses,
invalid UTF-8, missing files, empty stdout on errors and unchanged input bytes.
Keep those checks outside agent inputs and execute them only in the isolated
Docker sandbox. The selected profile runs at final completion, and the runner
repeats independent assessment after the team stops. Bind results to the exact
source hash and immutable execution environment.

Assess README examples separately. Framework completion, model approval, producer
tests and independent acceptance are distinct results. One passing task is useful
evidence, not proof of reliable performance on arbitrary programming tasks.

## Validation outcome — October 28, 2026

The first trial used a lead, two workers and a verifier. Both workers repaired
initial focused-test failures, completed their handoffs and contributed source
and tests that survived unchanged in the final program. The lead integrated
those files, and all 13 generated tests passed. The model verifier approved.

Independent acceptance nevertheless failed: invalid UTF-8 input produced an
uncaught decoding traceback, contrary to the contract. The producer tests and
reviewer's checks missed it. The README also used a shell-dependent unittest glob
instead of a portable discovery command. This is evidence of useful worker
integration and a verification gap, not full autonomous success.

A separate host-assisted copy was repaired without further model calls. A new
regression failed on the original behavior; after repair all 17 tests, the held-out
behavioral checks, README example and portable discovery command passed in Docker.
The original trial and its failed acceptance result were preserved. The repaired
source is not covered by the original model approval.

Before launch, the independent acceptance checks passed on a correct fixture and
rejected two broken fixtures with otherwise passing producer suites. This guards
against vacuous grading but does not establish general correctness. No framework
runtime changes were needed for this original trial. The subsequent
[host acceptance gate](host-acceptance.md) now enforces those behavioral checks
before ordinary completion when selected. A separate
[controlled live repair has since completed](host-acceptance.md#completed-repair--november-3-2026);
it does not change the original team's failed acceptance result.

## Fresh trial outcome — November 3, 2026

The owner approved one fresh run with a [amount omitted] total cap. A lead, two implementation
workers and one independent verifier completed the program in **48 live calls
costing [amount omitted]** (679,372 tokens), with no uncertain usage or budget overrun.
Three rejected actions were retained/accounted: two ambiguous path requests and
one artifact publication missing its type. No paid rerun or host source edit occurred.

Both workers saved their assigned source/tests, executed successful focused suites
and completed handoffs. The lead integrated the CLI, tests and README. Independent
review and the configured host completion gate passed. Separate Docker assessment
passed **15 generated tests** and the full behavior profile, including invalid UTF-8.
The README's exact example/expected JSON, full-suite command and three focused
test commands also passed in Docker. This demonstrates functional program acceptance.

The conservative contribution metric nevertheless returned **false**: both worker
implementation modules and the summary tests survived unchanged, but the lead
rewrote `test_log_reader.py` after handoff. It retained six test methods while
removing cases such as an empty message and numeric service input. Original
worker tests did execute successfully on the handed-off bytes; the failing metric
is final retention, not missing worker test execution.

A separate disposable mutation changed the parser to coerce service values to
strings. The final generated suite passed that invalid program, while the original
worker suite and host behavior checks rejected it. The submitted program was
unchanged throughout this assessment. Thus the rewrite lost demonstrable regression
coverage; treating it as a harmless hash mismatch would hide useful evidence.

The original automated acceptance report remains false. A separate readable
assessment records functional success, useful worker implementations, README
validation and the failed preservation check without rewriting the metric.
This is one fixed team with lead-mediated communication, not swarm topology or
autonomous delegation evidence.

The subsequent [worker regression guard](worker-regressions.md) now preserves
eligible tested worker suites and reruns them against integrated source. Offline
and real Docker controls pass, including the demonstrated coverage-loss failure.
This does not change the original trial's failed strict retention result or prove
that real agents will consistently preserve coverage.

## Guarded trial outcome — November 3, 2026

A subsequent fresh guarded trial passed strict contribution retention, host
acceptance and independent review. Both workers' source/tests survived unchanged;
lead and verifier each passed both preserved suites on final source. Separate
Docker assessment passed 11 generated tests, host behavior and README commands.
Cost was [amount omitted] across 46 calls under an explicitly approved [amount omitted] cap, with no
uncertain usage, overrun, paid retry or host source edit. This completes the finite
team baseline; configurable organization is next. Broad reliability and live
failed-suite recovery remain unproven. See the
[complete assessment and limitations](worker-regressions-live-2026-11-03.md).
