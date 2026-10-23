# Python build mode

Implemented October 15, 2026. Enable **Build & test a Python program** in the
dashboard, or pass `--python-sandbox` to `aawf run`. Leave this off for planning
and writing tasks. The host requires actual `.py` source, a README, successful
nonempty unittest discovery, and a final manifest identifying the source hash.
Adaptive mode retains independent review and requires the reviewer to run tests
itself. Single-agent mode has no independent verifier, as before.

In Advanced settings, **Required output files** accepts one relative filename per
line. CLI users can repeat `--required-file`, for example
`--required-file app.py --required-file test_app.py --required-file README.md`.
This optional, host-owned list is saved with the task and retained on continuation.
Every named file must actually exist before review or completion. Use it when
specific deliverables are essential; filenames mentioned only in prose are not
automatically converted into a deterministic contract.

Final manifests must list exactly the saved snapshot's files. Final test evidence
must come from discovery at `.` with `test*.py`, after the last source change;
focused worker tests do not satisfy this requirement. A passing independent
review also requires the verifier to read all current Python files and README
files and run that full suite itself. Republishing identical bytes after a failed
or unresolved review cannot bypass the rejection. These checks establish file
presence and evidence provenance, not complete behavioral correctness.

The dashboard's build checkbox changes the default 2,048-token response allowance
to 8,192 and shows that preset beside the control. Custom values are preserved;
Advanced settings can override it. Total token and dollar caps are unchanged.
CLI callers should explicitly use `--max-output-tokens 8192` for comparable coding
tasks. Exact edits and small modules help keep actions short, but a single new
source file can still exceed a small response allowance. Increasing this limit
does not bypass malformed-response handling, reservations or acceptance checks.

## Setup and deliverables

Run Docker Desktop with Linux containers. The one-time image preparation is
`docker pull python:3.12-slim`; `python -m aawf sandbox-check` checks the local
engine, resource-limit support and image. Missing prerequisites disable the UI
option and reject a requested build before spending model credits. No fallback
runs generated Python on the host. A separate Conda environment is unnecessary.

Start one dashboard with `python -m aawf gui`. Refresh its browser page after a
server restart. Windows now binds the listening port exclusively, preventing a
stale dashboard and a newer process from appearing to use the same port.

Agents save source through `write_file` under each run's `files/` directory.
`edit_file` applies a targeted exact-text replacement and rejects missing or
ambiguous matches, avoiding whole-file regeneration for small fixes. It has the
same confined write permissions; verifiers cannot edit the submitted source.
After the run stops, **Files** shows the manifest and **Download project ZIP**
exports those files. Failed/partial runs can also export their unfinished source.
ZIP export excludes environment files, repository internals and links; it does
not include the trace or API credentials. Keep secrets out of task source and
prompts: ordinary source/tool outputs may be sent to the configured model.

Copy or extract the project into your chosen directory and read its README for
usage. The sandbox's runtime writes do not persist: a test must create its own
temporary fixtures in the same invocation. Data created when you later run the
program locally follows that program's own storage behavior.

## Execution boundary

`run_python` accepts a saved relative `.py` path and string arguments. `run_tests`
uses unittest discovery and rejects zero discovered tests. Both copy a bounded
UTF-8 snapshot through stdin into a fresh container, using a locally inspected
immutable image ID. They return exit status, bounded stdout/stderr and source hash.

- Python 3.12 with the standard library or an explicitly selected
  [host-approved package profile](python-dependencies.md); no network, interactive
  input, package-install tool or shell tool during agent execution.
- No host mounts, Docker socket, inherited host environment or `.env` files.
- Non-root user, read-only root, dropped capabilities and no-new-privileges.
- One CPU, 256 MB memory with no extra swap, 64 PIDs, limited open files.
- `/work` and `/tmp` are disposable 32 MB tmpfs directories, each mounted noexec.
  Python can interpret saved source; noexec is not a prohibition on Python code.
- Up to 200 files / 4 MB total source; 24 KB combined output per execution.
- Each execution has a 1–60 second timeout; task-wide tool/time/agent/model
  budgets continue to apply. One execution runs at a time within a task.
- Normal success, failure, timeout and cancellation remove only that invocation's
  UUID-named container. Cleanup failure disables subsequent sandbox execution.

Docker is the OS isolation boundary, not a perfect VM or formal security proof.
Use a maintained local Docker engine. Remote engines are rejected. A hard host
crash can leave a container; inspect `docker ps -a --filter label=aawf.sandbox=true`
and remove only the identified stale AAWF container. There is no broad cleanup of
the user's other containers or images. Resource flags follow the official
[Docker run reference](https://docs.docker.com/engine/containers/run/).
