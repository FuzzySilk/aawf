# Realistic programming comparisons

Implemented October 21, 2026. `eval-programs` runs fresh model-driven builds in
single-agent, fixed-team and adaptive modes, followed by common host-authored
acceptance checks. The older `eval` command remains the deterministic orchestration
fixture suite; its scores are not evidence of real-model capability.

## Run a comparison

Preview without credentials, Docker or API requests:

```powershell
python -m aawf eval-programs --plan --case text_toolkit --total-cost 3
```

Run with the model, prices and optional reasoning effort in your local `.env`:

```powershell
python -m aawf eval-programs --case text_toolkit --max-cost 1 --total-cost 3 --output runs/toolkit_comparison
```

Docker Desktop must be running with the sandbox image already available (see
[Python sandbox setup](python-sandbox.md)). The output directory must be new.
The runner never overwrites an earlier experiment or automatically resumes spending.

Cases are `csv_totals`, `text_toolkit`, and `storage_repair`. Repeat `--case` or
`--mode` to select a subset; omit them to run all three cases/modes. `--repetitions`
creates repeated fresh builds, rotating mode order between repetitions. For example,
all three tasks, three modes, two repetitions and [amount omitted] per run require `--total-cost 18`.
That is a maximum authorization, not an estimate of expected spending.

## Controls and accounting

- Each cell gets a fresh workspace, controller, provider and audit database. Seeds
  are limited to the specified public repair files. One cell cannot read another.
- Model settings, prices, task contract, tools and per-run token/cost/time/turn
  limits match. Default per-run limits: [amount omitted] 1.2 million tokens, 600 seconds, 80 turns
  per agent, 100 tool calls, and 2,048 output tokens per call.
- Single mode has one agent and no independent review. Fixed mode assigns three
  named subtasks and reserves five lifetime slots (lead, three workers, verifier);
  workers communicate through the lead. Adaptive mode chooses its own delegation
  within five lifetime slots. Review consumes the same per-run budget.
- The sum of planned per-run caps must fit the explicit aggregate cap before any
  API call. Unused allowance is not silently transferred between modes. A reported
  overrun stops the matrix. Unknown usage retains the controller's conservative
  charges; provider prices remain host configuration, not billing reconciliation.
- Exceptions stop further cells, retain the audit trace and available ledger totals,
  and mark the report interrupted. Reconcile an interrupted cell before spending
  again; the completed-row sum excludes that cell. No side effects are replayed.

## Common acceptance and output

Host check code is kept out of agent context and source files. After the controller
settles, the runner executes the full producer unittest suite and separate host
checks in disposable offline Docker containers. A source hash binds the checks to
the final files. Required files must be nonempty. A random completion marker stops
an early successful process exit from looking like completed checks. This is not a
proof against intentionally adversarial code inspecting or manipulating the grader.

The checks exercise module contracts, boundary cases, CLI subprocess behavior and
storage preservation. They do not assess every behavior, documentation accuracy,
maintainability or broad task quality. A grading infrastructure error is unassessed,
not a program failure; it stops further cells. Program assertion failures, execution
timeouts and output limits are failures on this acceptance contract.

The comparison directory contains:

- `plan.json`: task/check fingerprints, execution order, limits and Docker image ID.
- `report.html` and `report.md`: readable results and interpretation limits.
- `results.json` and `results.csv`: framework status, host acceptance, cost, tokens,
  elapsed time, uncertain calls and worker activity. Grading time is separate.
- Each cell contains `files/` (usable program source), `provider.json` (allowlisted
  settings, never keys), `result.json`, `acceptance.json`, `trace.sqlite`, `trace.html`
  and the human-readable `trace-report.html` / `trace-report.md`.

`automated_success` requires both framework completion and host acceptance. A
host-pass on a blocked run remains blocked. `verified_but_checks_failed` identifies
an observed disagreement worth investigating; it is not a calibrated false-approval
rate. Worker file actions/artifacts indicate activity, not necessarily useful work.
Inspect the agent reports before drawing conclusions about delegation quality.
Producer-suite and host-behavior results are also reported separately, so incorrect
producer tests do not obscure a passing external behavior check.
