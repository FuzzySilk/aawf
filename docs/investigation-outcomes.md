# Accounted investigation outcomes (organization V6)

Implemented November 16, 2026, completing work started November 5. This is the first implementation from the [November 4 design discussion](swarm-purpose-and-recovery-direction-2026-11-04.md).

**Every worker accounts for its investigation; every worker need not solve the problem. Final verification remains separate.**

## Scope and compatibility

V6 is an explicit opt-in for fixed, artifacts-only exploration. It inherits V5's final-review reserve, role pools, topology controls, message limits, and budget limits. Existing presets still select their previous versions unless the new option is enabled. Existing V1–V5 runs do not acquire the new outcome rules, and continuation cannot change an organization's version.

This first version does not change Python source handoffs, worker regression-test preservation, web-research contracts, or file ownership. Those require separate extensions before partial investigation reports can substitute for their existing worker handoffs. V6 rejects shared tools and custom context providers through the artifacts-only boundary.

## Selecting the contract

In the GUI, choose **Collaborative Swarm** (or an exploratory **Controlled Experiment**), enable **Allow partial and unsuccessful investigation reports**, and select **Artifacts only**. Clear incompatible programming, file-import, and web settings. The new option reserves one final-review slot by default, even if the older reserve checkbox is off; it does not add agents or raise the budget. Reload the GUI after restarting the server to load the new code and form.

Preview the CLI configuration without model calls:

```powershell
python -m aawf run "Investigate two approaches to the same problem" --preset collaborative_swarm --artifact-only --investigation-outcomes --preview
```

The equivalent preset request adds `"investigation_outcomes": true` to `team`. Custom host applications may use `OrganizationV6`; the task must set `context={"artifact_only": True}`. The new configuration is serialized and checked on continuation.

## Worker reports

A worker publishes `investigation_report` using the existing artifact action. Its content must contain exactly these fields:

```json
{
  "outcome": "negative",
  "work_performed": "Evaluated the proposed schedule against the dependency constraints.",
  "findings": ["This candidate starts smoke before index finishes."],
  "limitations": ["This rejects the candidate; it does not prove no valid schedule exists."],
  "next_steps": ["Try another ordering and recheck the deadline."]
}
```

Actual evidence IDs go in the artifact's existing `evidence` list, outside `content`. The worker completes with exactly one of its reports and optionally additional own result artifacts. Reference IDs must be unique. The report is immutable; a correction is a new artifact.

| Outcome | Host requirement | What it does not mean |
|---|---|---|
| `candidate` | Own evidence; own deliverable cited directly by the report; configured candidate checks must pass at completion | Independent approval or final task completion |
| `partial` | At least one own evidence artifact; explicit limitations and next steps | Every cited component is correct or compatible |
| `negative` | At least one own evidence artifact; explicit limitations and next steps | A proof that all solutions are impossible |
| `inconclusive` | Findings, limitations and next steps; evidence may be empty | The objective is satisfied |
| `blocked` | Findings identifying the obstacle, limitations and next steps; evidence may be empty | Permission to bypass the obstacle or restart agents |

All reports require a nonempty `work_performed` string (at most 4,000 characters) and 1–20 findings. Findings, limitations, and next steps are lists of at most 20 nonempty strings, each at most 2,000 characters. The existing 64 KB artifact limit still applies.

Schema and evidence-ownership checks establish accounting and provenance, not semantic truth. The host cannot infer that an arbitrary evidence artifact proves a negative result. Models and independent reviewers must still inspect the evidence. If no candidate checker is configured, a `candidate` label is a worker's proposal, not a deterministic validation claim.

`unresolved` on `complete_agent` describes unfulfilled completion obligations and still prevents completion. V6 research uncertainties belong in report `limitations`; they must remain visible. A worker that wants to leave its investigation unfinished and resumable uses the existing `report_blocker` action. A worker that submits a `blocked` investigation report closes that bounded attempt and exposes the obstacle to the lead. Completed attempts are not automatically reopened on continuation.

## Lead and verification behavior

The existing completed-attempt event gains versioned outcome metadata, report ID, report hash, `investigation_accounted: true`, and `solution_accepted: false`. The lead receives this accounting through the exploration context; human-readable reports display the outcome beside each approach.

The lead must include every completed submission in the final evidence graph, including rejected approaches. It must publish a separate lead-authored deliverable. Investigation reports cannot themselves be submitted for review as solutions or used as the final deliverable. Checked candidates, review capacity, disputed claims, host acceptance, and independent final verification continue to use the existing gates.

Verifier visibility retains its existing boundary: include contributed artifacts needed for inspection directly in the final deliverable's evidence, as well as investigation reports. Transitive provenance coverage does not grant a verifier access to every artifact in the run.

A failed candidate can be retained as evidence in a negative or partial investigation report. That does not change its failed check, buy review permission for that candidate, or make it an accepted solution. A new final candidate must still meet its own requirements. Required objective features are not removed when a worker closes an unsuccessful investigation.

Repeated completion of the exact same V6 submission returns its recorded accounting without another completion event or check execution. A completed attempt cannot replace its submission. Restoration validates report identity and hashes against saved accounting; incomplete or inconsistent records fail closed.

## Completion diagnostics

The host now distinguishes missing artifacts, unavailable artifact references, wrong ownership, unresolved obligations, missing/ambiguous investigation reports, invalid report structure, missing/wrong candidate type, and failed deterministic checks.

The existing wire error type remains `PolicyDenied`. A structured `diagnosis.category` supplies the specific cause. Diagnostics record bounded IDs, counts, and check references rather than copying private completion summaries or unresolved prose. Candidate failures retain their existing actionable checker output; the structured diagnosis links the check and artifact hash. Reports aggregate these categories for human inspection.

V4/V5 submission decisions remain unchanged; their completion errors are now more specific. These diagnostics do not invoke another model, automatically retry, grant permissions, or raise budgets.

## Validation and limits

Local scripted controls cover all five outcomes, malformed reports, ownership and visibility, invalid candidate rejection, preservation of a failed draft, strict final acceptance and provenance, fixed-population limits, duplicate completion, report rendering, and continuation without rerunning accounted workers. An end-to-end control combines partial and negative investigation reports into a separately reviewed correct answer. These are deterministic plumbing controls, not evidence of improved live model reasoning.

No paid API test was run at the original implementation milestone. Subsequent
[host progress cards](work-ledger.md) and [bounded lead recovery](lead-recovery.md)
are implemented. A [live complementary trial](complementary-evidence.md) has now
completed with a candidate worker and a partial audit worker, preserving both
through final acceptance. Broad reporting/reasoning reliability, automatic worker
replacement, selective model escalation and the incident/discovery library remain
open; the original free controls do not establish those capabilities.

Validation on November 16: 535 full-suite tests exercised, 519 passed and 16 optional tests skipped. The suite includes 14 new investigation tests; the focused exploration/candidate/readiness/preset run passed 62 tests. The skipped optional integrations are not claimed as tested.
