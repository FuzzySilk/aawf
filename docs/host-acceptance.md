# Host executable acceptance checks

Implemented October 28, 2026. Programming runs can opt into a host-owned
behavioral check before final completion. Model approval, generated tests and
host acceptance are separate pieces of evidence. A configured failure blocks
completion through both `complete_program` and legacy `complete_agent`.

## Configure a new run

In the GUI, enable **Build & test a Python program**, then choose **Log report CLI
contract** under **Independent acceptance checks**. The default is **None configured**.
The dashboard JSON field is `"acceptance_profile": "log_report_v1"`.

For CLI runs, add `--python-sandbox --acceptance-profile log_report_v1` to the
ordinary `python -m aawf run` command. The [team example](../examples/log_report_team.json)
now selects this profile. Its original validation trial predates the completion gate.

The first available profile is specifically for `log_reader.parse_logs`,
`log_summary.summarize` and `log_report.py`, as defined in that example. It checks
record validation, physical-line diagnostics, normalization, exact counts/order,
non-mutation, CLI filtering, empty input, missing files, malformed input, invalid
UTF-8, error output and preservation of input bytes. Do not select it for an
unrelated program. More profiles can be added to the trusted registry; arbitrary
uploaded check scripts and a general-purpose check editor are not implemented.

## Execution and repair

The existing source, full-suite, independent-review and permission gates still run
first. Once the lead attempts final completion, the host runs the selected checks
in a fresh offline Docker sandbox using the saved immutable Python image. No API
call is made for that execution. It counts against the run's tool-call allowance
and active wall time and has a 30-second execution limit.

The trusted check source lives in the framework, outside agent-editable project
files. The task receives its profile/version/hash and public contract, not the
executable check body. Agents cannot modify or disable it through actions.

Results bind to the exact project snapshot, check hash and Python environment.
A pass also requires a host-generated end marker; exiting successfully before
the assertions finish is insufficient. Changed source/environment or unavailable
execution cannot produce a usable pass. Running, passed, failed, unavailable and
interrupted outcomes are recorded in the audit chain. The readable report shows
these separately from model verification; agent context contains status and bounded
failure diagnostics for repair.

A failed result stops completion. The lead can fix the files, add regression tests,
rerun its suite and obtain review of the new manifest, then attempt completion
again. Host acceptance does not silently finish a run or override the lead's choice
of deliverable. In single mode it remains enforced even though model review is off.

Finished results for identical source, checks and environment are reused, including
failures and across pause/continue, without another execution or tool charge.
Changing source invalidates the result. Interrupted/unavailable executions record
no pass and may be retried by a later completion attempt within the existing limits.
Checks do not create an automatic retry loop or increase any budget.

## Continuation and limits

The profile and check hash cannot be changed or removed on continuation. If trusted
profile code changes, resumption fails rather than silently applying a different
contract; retain versioned profiles for existing runs. Older runs without a profile
retain their original behavior and cannot acquire this requirement by resuming.

Executable checks cover only their stated contract. They do not prove arbitrary
correctness, README accuracy, security, or good design. This first profile does not
verify every documentation or test-quality requirement. Host assertions run alongside
the generated program inside the sandbox: they are a correctness check, not a secure
grader against deliberately adversarial code that manipulates the Python process.
Docker remains the boundary protecting the host.

## Validation

Offline regressions cover a passing model review followed by failed host acceptance,
both completion routes, repair requiring a fresh source/review/check, cache reuse,
continuation immutability, single mode, tool budgets, premature successful exit,
wrong snapshot, infrastructure failure, cancellation and GUI continuation.

The opt-in Docker regression creates a known invalid-UTF-8 defect, records a
deliberately inadequate passing review, and proves final completion is blocked.
The corresponding corrected program completes through the same path. Run it with
`AAWF_DOCKER_TESTS=1 python -m unittest tests.test_host_acceptance_docker` (set the
environment variable separately in PowerShell). No model/API requests are used.
Successful live model-driven completion following a host-check failure is still unvalidated.

October 28 verification: the full offline suite ran 353 tests successfully with
15 opt-in skips. The new Docker test was also enabled and passed separately,
covering defective and corrected programs. GUI continuation, CLI option parsing
and JavaScript syntax were checked without API calls.

## Controlled live repair — October 30, 2026

A free scripted setup deliberately approved a fixture with an invalid-UTF-8
traceback; ordinary host completion checks rejected it. This is a seeded recovery
control, not a new measured model false approval or a fresh multi-worker build.

The first live lead spent [amount omitted] rereading unchanged files without editing.
The loop guard paused the run. After adding retained source reads to failed-check
context, one explicit continuation fixed the CLI but stalled again before adding
regression tests, updating the README or obtaining fresh independent verification.
The two live segments used 27 API calls and [amount omitted] cumulatively under a [amount omitted]
cap, with no uncertain charges or overrun. The run remains paused, not completed.

Separate API-free Docker assessment confirms the changed CLI passes the behavior
profile and the original single smoke test. Missing tests/docs/review still prevent
calling this successful recovery. Source, failure history and usage are retained.

Inspection exposed a lifecycle gap in the first context change: retained source
disappeared when an edit invalidated the failed host result. The final implementation
retains up to 8,000 UTF-8 bytes of complete, already-read source for the lead throughout
program work. It uses actual read events, omits stale or oversized file content,
and never imports another agent's reads. Fresh reviewers still see only their own
reads. This is advisory memory; permissions, checks and the loop stop remain intact.
The final lifecycle change has local regression coverage but no further live trial.
It may reduce rereading; the evidence does not establish it solves looping generally.
Final offline validation ran 355 tests successfully with 15 opt-in skips. The
post-run Docker assessment executed separately without API calls.

### Reproduce the control

From a source checkout with Docker ready, prepare the free scripted failure:

```text
python examples/host_acceptance_repair.py --output runs/my-repair-control
```

Inspect its report before explicitly starting paid repair:

```text
python examples/host_acceptance_repair.py --output runs/my-repair-control --live
```

The trial uses your configured model/prices, low reasoning effort, and a [amount omitted]
cumulative API cap. No automatic paid rerun occurs. If it stops cleanly, inspect
the reason before choosing one explicit `--live --continue-live` continuation;
that retains the same cap, task, source and accounting. The runner refuses repeated
paid invocations and refuses to overwrite an existing setup directory. This
example imports the repository's trusted test fixture; run it from the full checkout.

## Saved repair continuation — November 2, 2026

The saved run was resumed using the final source-read memory implementation,
without resetting its task, source or accounting. The lead added subprocess tests
and revised error handling. A fresh live reviewer rejected the candidate because
the README still contained the old bug note; the lead then corrected it, reran
the suite and published a new manifest. The next request could not fit remaining
token/cost headroom, and the controller paused cleanly.

This segment cost [amount omitted] across 20 calls. Cumulative usage is [amount omitted] across
47 live calls, below the [amount omitted] cap, with no uncertain charges or overrun. Separate
Docker assessment passes all five saved tests and the behavior profile. Restoring
the original Unicode defect in a disposable copy makes the new regression fail.
The corrected README is saved, but fresh review of that final candidate and
completion-time host acceptance remain pending. A [amount omitted] total cap was proposed
for owner approval before further execution.

This establishes useful progress through an actual failed review with retained
reads in one control. It does not yet establish successful end-to-end recovery
or prove that retained reads prevent loops generally.

## Approved continuation — November 3, 2026

The owner approved a [amount omitted] cumulative cap. The saved run continued, preserving
earlier charges, files and review obligations. Four rejected review/repair-note
actions exposed avoidable overhead: the lead requested review before recording
notes and claimed changes to files unchanged since the rejected snapshot.
The host enforced the actual file baseline; the lead eventually recorded accepted
notes and obtained a fresh verifier.

That verifier read the source, ran tests and independent checks, and published
favorable evidence. It could not reserve its next request to submit a formal
verdict, and the lead also paused. Total usage is [amount omitted] across 68 live calls,
including [amount omitted] for this segment; there were no uncertain charges or overrun.
The unused balance under the cap was insufficient for the next conservative
reservation. No further paid continuation was started.

Separate Docker assessment passes all five saved tests, the complete behavior
profile and a mutation check proving the regression catches the original bug.
The README is corrected. These checks and favorable reviewer evidence do not
replace the missing formal verdict and completion-time host gate. The run remains
paused with work and usage preserved; end-to-end recovery is still unfinished.
Next, reduce repair-note errors and improve reservation/context efficiency locally
before spending on another continuation. This trial does not establish general
autonomous reliability.

## Completed repair — November 3, 2026

After local repair-protocol and admission-diagnostic improvements, the owner
approved raising the saved run's cumulative cap to [amount omitted]. The next continuation
made only three live calls: the lead waited, the existing independent reviewer
submitted its formal passing report, and the lead called `complete_program`.
The configured host-owned Log report checks then passed on the reviewed source.
The framework recorded verified completion. No actions were rejected in this segment.

This segment cost **[amount omitted]**; total live usage was **[amount omitted] across 71 calls
and 914,229 tokens**, with no uncertain usage or overrun. The initial scripted
fixture calls are not counted as live calls. The [amount omitted] cap provided reservation
headroom; the total actual charge finished below [amount omitted]. Reservations are not bills.

Separate API-free Docker assessment passed all five generated tests and the
host behavior profile. Reintroducing the original Unicode error in a disposable
copy made the regression suite fail. The README reflects the repaired behavior.
The final source hash is unchanged from the previously assessed candidate;
this continuation submitted the missing decisions rather than rewriting code.
Prior failures, reviews, source history and charges remain in the audit chain.

This completes **one controlled model-driven repair after host rejection**, across
multiple explicitly authorized continuations and framework improvements. The host
did not edit the submitted program. It is not proof of efficient unattended
recovery or arbitrary-task correctness, and it does not retroactively pass the
earlier separate two-worker trial. Accepted repair notes already existed, so this
segment did **not** exercise the new typed `aawf_record_repairs` function or prove
that it reduces live errors. Next is accepted two-worker integration on the
current path; new paid trials require their own bounded budget.
