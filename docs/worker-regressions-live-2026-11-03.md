# Worker regression guard: live team validation

November 3, 2026. **The fresh two-worker programming trial passed.** The team
built a standard-library Python CLI that reads JSON-lines logs, validates records,
filters by service and produces a deterministic summary. This establishes the
finite team-integration baseline needed before configurable organization work.

## What the agents delivered

- Parser worker: `log_reader.py` and focused validation/line-number tests.
- Summary worker: `log_summary.py` and focused aggregation/ordering tests.
- Lead: CLI, subprocess integration tests, README, integrated delivery and review.
- Independent verifier: source inspection, its own tests/assertions and formal review.

Both workers executed their focused suites and handed off actual files. All four
worker files survived unchanged in the final program. The strict contribution
assessment passed, unlike the earlier trial where the lead rewrote worker tests.
No host edits to generated source or paid retries were needed.

## Independent results

- Framework completion, independent model review and host completion checks passed.
- Separate Docker assessment passed all **11 generated tests** and the host's
  behavior checks, including malformed records, physical-line diagnostics,
  filtering, missing input, invalid UTF-8 and input preservation.
- The host captured both original worker suites. The lead and independent
  verifier each passed both preserved suites on the exact final source.
- The README's documented example produced its expected JSON. Its full-suite
  command and all three focused test commands passed in Docker.
- Audit integrity and usage reconciliation passed, with no uncertain charges or
  budget overrun. All checks refer to source SHA-256
  `d213a670444d99df7b20348ae207ca1b79d98516bd4ca23cbbb15c251a295c30`.

Four actions were rejected and recovered: three ambiguous path requests and an
early passed-review attempt before the verifier had read `test_log_summary.py`.
The read gate enforced the missing inspection. These remain recorded as
inefficiencies; they are not silently removed from the cost or trace.

## Cost and scope

One explicitly approved run with a **[amount omitted] total cap** used **[amount omitted]**, 46 model
calls, 651,981 tokens and 38 budgeted tool calls. Preflight and separate Docker
assessments made no API calls. No automatic rerun or cap increase occurred.

This is one successful fixed team with lead-mediated communication, not a swarm
or evidence that multiple agents outperform one. The trial preserved all tests;
it therefore did not exercise live recovery from a failing preserved suite or
the explicit test-expectation exception. Those paths retain local test coverage,
not direct live-model validation. No typed repair submission was needed.

The earlier trials remain unchanged, including their failed acceptance or
retention results. This success does not establish broad reliability or prove
that the guard caused the improvement: model behavior varies between runs.

## Next implementation

Move to roadmap **C1: independent configuration dimensions**. Define versioned
work strategy, population, concurrency, communication topology and verification
settings while preserving legacy behavior and saved runs. Direct-peer swarm
execution follows the configuration and policy work; it is not already enabled
by this trial. Broader reliability and additional live repair coverage remain
on the roadmap without blocking the finite baseline milestone.

## Local evidence

These local files are excluded from source-only publication:

- Readable per-agent report
- Automated team assessment
- Preserved-suite evidence
- README execution evidence
- Reconciled usage and rejections
- Verified program ZIP

Run: `runs/saved_trial`, task `task_example`.
The local spending ledger estimates **[amount omitted] remaining** after this run;
this is an estimate from the last user-reported balance, not a live account query.
