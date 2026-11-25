# Validation index and historical results

## Current summary — November 17, 2026

The latest full suite ran **651 tests: 635 passed, 16 optional skips**, after the
host recovery-finalization guard and saved-continuation changes. Seven new free
controls cover final evidence and separate reviews; the actual saved run passes
read-only preflight. No API credit was used for this implementation. The preceding
restricted-investigation live trial remains paused before formal review and final
acceptance, as recorded below. The default suite
does not run every optional integration or establish general model reliability.
The preceding collaboration-reporting suite passed 643 tests including 16 skips.
The earlier documentation-only refresh used the preceding 632-test result. The
new reporting work adds 11 controls and uses no paid API calls. Its first full
run found an older test expecting reads to emit no audit event; that test now
asserts the exact new event and unchanged artifacts. The complete rerun passed.

| Capability | Evidence and scope |
| --- | --- |
| Python programming, imports and review | [Worker regression preservation](worker-regressions.md), [host acceptance](host-acceptance.md), [import review](import-review.md) and completed repair |
| Read-only research and line-cited answers | [Web research](web-research.md), [research evidence](research-evidence.md), SQLite research trial and [reviewer controls](research-review-evaluation.md) |
| Controlled recovery from negative/partial worker evidence | [Live V9 finalization](simple-recovery.md#live-finalization--november-17-2026) passed with scripted workers, a live lead and independent reviewer |
| Actual live worker synthesis | [Two-worker trial](live-worker-recovery.md) passed; both workers produced candidates; no peer exchange or recovery follow-up |
| Candidate plus partial-audit synthesis | [Complementary trial](complementary-evidence.md#saved-continuation--november-17-2026) completed with retained evidence and independent review; shared-workspace confirmation was observed, not message-caused correction |
| Saved review after a transport interruption | [Same-worker/same-reviewer continuation](transport-and-worker-continuation.md) passed with all prior charges retained; original transport subtype remains unknown |
| Collaboration observation reporting | [Read/citation/candidate/retention controls](collaboration-reporting.md) and a read-only re-export of the completed complementary trial; no inferred confirmation or causal benefit |
| Restricted-investigation recovery | [First live trial](failed-approach-recovery.md#first-live-trial--november-17-2026) produced correct negative/partial evidence and a checked lead plan, but paused before verdict; separate-final requirement was missed and the original strict recovery metric remains false |
| Recovery finalization enforcement | [Live continuation](recovery-finalization.md#live-continuation--november-17-2026) rejected old-draft completion and obtained a distinct passing review of the new final; budget admission still paused the last lead completion call |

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
