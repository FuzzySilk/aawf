# Where a worker's contribution helped

These cases answer a practical question for a lead deciding whether to delegate. What information or deliverable can a second worker supply, and what observation would show that it mattered?

| Task | What the second worker supplied | How the contribution was checked | What remains uncertain |
| --- | --- | --- | --- |
| Decode a two-byte instrument reading | An installation-specific observation recorded in a regression test. The common first reading fit both byte orders. | With the second reading changed, two live implementers made opposite first edits. Each edit passed its own held-out readings and failed the other installation's readings. | The investigator and retrieval step were scripted in the matched pair. A single solver given the same evidence might do as well. |
| Build a customer-specific CSV exporter | The investigator interpreted a private interface sheet, answered the implementer's direct question, and supplied a regression test. | The response was delivered before the implementation decision. The lead retained both workers' files. Independent review and the host check passed. The regression rejected generic headers, reversed columns and wrong field mappings. | This was one live team. The relative cost and quality of passing the sheet directly to one solver remain unmeasured. |
| Construct and audit a release schedule | A second worker audited the proposed schedule and supplied evidence the lead retained in the final synthesis. | Host checks independently recomputed the constraints. The proposer already had a valid schedule when it discovered the audit in the shared workspace. | This demonstrates confirmation and final evidence reuse. There was no observed correction of the schedule attributable to the audit message. |

### Warehouse reconciliation milestone (December 30, 2026)

**A worker used two peers' findings to correct a numerical error while keeping
the valid evidence.** In a fictional warehouse investigation, three workers
received separate inventory, shipping and IT records. The lead, workers and
independent verifier all used GPT-5.4 with medium reasoning. The swarm used
autonomous exchange and Accounted completion.

The systems worker correctly found a missed cancellation reversal and a
duplicate deduction. It incorrectly subtracted receipts from the shipping
manifest to infer 150 cancelled units, then added 25 for the duplicate.
The shipping worker had direct evidence that only 40 units were cancelled.
The inventory worker read both artifacts and explicitly rejected the 175-unit
estimate. It retained the systems diagnosis and reconciled the two ledgers.

| Check | Reconstruction | Units |
| --- | --- | ---: |
| Physical stock | 1,200 opening + 450 received − (600 manifested − 40 cancelled) − 25 damaged | 1,065 |
| ERP balance | 1,200 + 450 − 600 manifested − 25 duplicated − 25 damaged | 1,000 |
| ERP understatement | 40 unreversed + 25 duplicated | 65 |
| Unexplained physical loss | 1,065 expected − 1,065 counted | 0 |

Damage was a real loss correctly recorded on both sides. The records provided
no evidence of theft. The lead adopted the correction and the verifier passed
the objective and all eight acceptance criteria.

**Recovery and evidence limits.** The shared token limit paused work after
the peer reads. The same task resumed with larger cumulative limits and no
new guidance. Neither completed worker ran again. Four peer messages were
delivered, but neither read followed a recorded relevant peer delivery.
The evidence supports cross-worker use of published findings. It cannot
establish that direct messaging caused the correction, or that a single
agent given all records would have done worse. A useful comparison would
keep the records and budget fixed while varying access to peer findings.

### Reproduce the checks

With the standard Docker sandbox prepared, the following commands run the free controls. Choose a fresh output directory for the counter pair.

```powershell
python -m examples.counter_clarification_probe --paired --output runs/counter-evidence-replay
python -m examples.customer_csv_team
```

The counter report links each saved edit to its installation-specific checks. The CSV control tests whether the host distinguishes the customer contract from plausible generic implementations. Both commands use scripted inputs. The original live observations are documented in the [paired repair experiment](collaboration-reporting.md#paired-repairs-after-reading-peer-evidence), [programming scorecard findings](ROADMAP.md#2a-useful-small-swarms-and-controlled-experiments--early-parallel-track), and [schedule audit](complementary-evidence.md).

For a new task, give an investigator a question whose answer could change a decision. Give the implementer a way to obtain the finding and retain the first resulting edit. Independently test the alternative that would have been correct under different evidence. For confirmation work, record whether the original candidate was already correct before attributing an improvement to the reviewer.
