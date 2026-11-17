# Validation index and historical results

## Current summary — November 17, 2026

The latest full suite ran **632 tests: 616 passed, 16 optional skips**, after the
transport diagnostics and saved-worker continuation changes. The default suite
does not run every optional integration or establish general model reliability.
The README/documentation refresh did not change runtime code or rerun paid tests.

| Capability | Evidence and scope |
| --- | --- |
| Python programming, imports and review | [Worker regression preservation](worker-regressions.md), [host acceptance](host-acceptance.md), [import review](import-review.md) and completed repair |
| Read-only research and line-cited answers | [Web research](web-research.md), [research evidence](research-evidence.md), SQLite research trial and [reviewer controls](research-review-evaluation.md) |
| Controlled recovery from negative/partial worker evidence | [Live V9 finalization](simple-recovery.md#live-finalization--november-17-2026) passed with scripted workers, a live lead and independent reviewer |
| Actual live worker synthesis | [Two-worker trial](live-worker-recovery.md) passed; both workers produced candidates; no peer exchange or recovery follow-up |
| Candidate plus partial-audit synthesis | [Complementary trial](complementary-evidence.md#saved-continuation--november-17-2026) completed with retained evidence and independent review; shared-workspace confirmation was observed, not message-caused correction |
| Saved review after a transport interruption | [Same-worker/same-reviewer continuation](transport-and-worker-continuation.md) passed with all prior charges retained; original transport subtype remains unknown |

These are separate small controls and trials, not a combined benchmark proving
swarm superiority, automatic recovery from arbitrary failures or verifier accuracy.
For remaining work use the [roadmap](ROADMAP.md). The dated records below retain
their original counts and claims; a statement about what was untested then does
not override a later result.

## Run the checks

```text
python -m unittest discover -v
python -m aawf demo
```

Docker integrations are opt-in: prepare the sandbox, then set `AAWF_DOCKER_TESTS=1`.
YAML integration also needs `python -m aawf sandbox-prepare --profile yaml` and
`AAWF_DEPENDENCY_TESTS=1`. Live API probes are separate paid runs using your key.
Local trace files, task data and account spending records are not published.
