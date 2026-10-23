# Running checks

From the repository root, run the offline regression suite:

```text
python -m unittest discover -s tests -v
python -m aawf demo
```

Docker integration cases are opt-in. Prepare the Python sandbox image first,
then set `AAWF_DOCKER_TESTS=1` and run the suite again. For example in PowerShell:

```powershell
$env:AAWF_DOCKER_TESTS='1'
python -m unittest discover -s tests -v
```

On macOS/Linux: `AAWF_DOCKER_TESTS=1 python -m unittest discover -s tests -v`.

To include YAML integration tests, first run `python -m aawf sandbox-prepare --profile yaml`
and set `AAWF_DEPENDENCY_TESTS=1` in addition to `AAWF_DOCKER_TESTS=1`.

For a paid live API check, configure your own `.env` and run `python -m aawf smoke`.
Review its limits first. Live tests consume provider credit; offline tests do not.

The suite covers action parsing, accounting, permissions, audit integrity,
continuation, independent review, acceptance checklists, reports and sandbox limits.
Passing framework tests does not prove that an arbitrary agent-generated program
is correct or that multiple agents outperform a single agent.

Local development traces, task content, API spending records and screenshots are
intentionally not included in this source-only repository.
