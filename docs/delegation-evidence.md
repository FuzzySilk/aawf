# Where a worker's contribution helped

These cases answer a practical question for a lead deciding whether to delegate. What information or deliverable can a second worker supply, and what observation would show that it mattered?

| Task | What the second worker supplied | How the contribution was checked | What remains uncertain |
| --- | --- | --- | --- |
| Decode a two-byte instrument reading | An installation-specific observation recorded in a regression test. The common first reading fit both byte orders. | With the second reading changed, two live implementers made opposite first edits. Each edit passed its own held-out readings and failed the other installation's readings. | The investigator and retrieval step were scripted in the matched pair. A single solver given the same evidence might do as well. |
| Build a customer-specific CSV exporter | The investigator interpreted a private interface sheet, answered the implementer's direct question, and supplied a regression test. | The response was delivered before the implementation decision. The lead retained both workers' files. Independent review and the host check passed. The regression rejected generic headers, reversed columns and wrong field mappings. | This was one live team. The relative cost and quality of passing the sheet directly to one solver remain unmeasured. |
| Construct and audit a release schedule | A second worker audited the proposed schedule and supplied evidence the lead retained in the final synthesis. | Host checks independently recomputed the constraints. The proposer already had a valid schedule when it discovered the audit in the shared workspace. | This demonstrates confirmation and final evidence reuse. There was no observed correction of the schedule attributable to the audit message. |

### Reproduce the checks

With the standard Docker sandbox prepared, the following commands run the free controls. Choose a fresh output directory for the counter pair.

```powershell
python -m examples.counter_clarification_probe --paired --output runs/counter-evidence-replay
python -m examples.customer_csv_team
```

The counter report links each saved edit to its installation-specific checks. The CSV control tests whether the host distinguishes the customer contract from plausible generic implementations. Both commands use scripted inputs. The original live observations are documented in the [paired repair experiment](collaboration-reporting.md#paired-repairs-after-reading-peer-evidence), [programming scorecard findings](ROADMAP.md#2a-useful-small-swarms-and-controlled-experiments--early-parallel-track), and [schedule audit](complementary-evidence.md).

For a new task, give an investigator a question whose answer could change a decision. Give the implementer a way to obtain the finding and retain the first resulting edit. Independently test the alternative that would have been correct under different evidence. For confirmation work, record whether the original candidate was already correct before attributing an improvement to the reviewer.
