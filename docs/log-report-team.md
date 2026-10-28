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

The example caps the entire team at $1, five lifetime agents, 600 seconds and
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

## Independent acceptance

Before a live trial, validate separate host-authored checks against a known-correct
fixture and deliberately broken fixtures. Checks should cover parser validation,
line diagnostics, zero-count levels, service ordering/filtering, CLI subprocesses,
invalid UTF-8, missing files, empty stdout on errors and unchanged input bytes.
Keep those checks outside agent inputs and execute them only in the isolated
Docker sandbox after the team stops. Bind results to the exact source hash.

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
before ordinary completion when selected; its live agent-driven repair remains unvalidated.
