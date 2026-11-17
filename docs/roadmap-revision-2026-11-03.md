# Roadmap priority revision — November 3, 2026

## Decision and purpose

The owner approved updating AAWF's priorities while preserving all previous
commitments, completed work and existing functionality. AAWF is a practical
agent harness for programming, research and other work, and a platform for
controlled swarm experiments. Direct peer collaboration and same-problem
exploration move earlier; they do not wait for every language, provider or GUI
enhancement to be finished.

The [current roadmap](ROADMAP.md) contains the updated sequence and full backlog.
The [previous roadmap](ROADMAP-before-swarm-priorities-2026-11-03.md) is an
exact snapshot made before this revision. Its SHA-256 is
`9b9ed6bb466a54147735fbd17c62daefc6a8976a070759abf76e1d8805b2cdf4`.

## Preservation and old-to-new mapping

Every original checklist item remains verbatim, with its original checked/open
status, in its original numbered work area. No original item moved across those
areas. The table maps all 65 items; the early priority sequence references these
areas rather than deleting or duplicating their commitments. Original sections
7 and 8 have new headings to reflect the clarified project purpose.

| Previous work area | Completed retained | Open retained | Current location and priority change |
| --- | ---: | ---: | --- |
| Already working | 7 | 0 | Same section; existing capabilities explicitly protected |
| 1. Reliable coordination and completion | 1 | 8 | Section 1; finite baseline first, remaining improvements continue |
| 2. Better verification and acceptance | 14 | 9 | Section 2; targeted completion prerequisites first, broader quality work retained |
| 3. Broader useful tools and task types | 0 | 7 | Section 3; practical workloads continue alongside small-swarm work |
| 4. Model and provider flexibility | 0 | 2 | Section 4; per-role choices and broader adapters retained |
| 5. Recovery, GUI and day-to-day use | 0 | 6 | Section 5; recovery, usability, installation and optional remote-hosting scope retained |
| 6. Architecture cleanup | 0 | 3 | Section 6; targeted interface extraction can precede the broader refactor |
| 7. Evaluation and original research goals | 0 | 6 | Section 7, renamed Evaluation and advanced swarm research; early work begins in 2A, learned scheduling and large studies stay later |
| 8. Later flexible general-purpose harness | 0 | 2 | Section 8, renamed Flexible general-purpose profile; staged additions preserve the existing strict profile |
| **Total preserved** | **22** | **43** | **No removed items, status changes or retroactive success claims** |

Preservation was checked by comparing every complete original Markdown checklist
block, including continuation lines and evidence links, against the revised file.
All 65 blocks remain unchanged. The snapshot hash was also checked. Current totals
are **84 items: 22 completed and 62 open**, reflecting 19 additional planned items.

## Added work and earlier priorities

| New location | Items | Scope |
| --- | ---: | --- |
| 1A. Configurable teams and swarm foundations | C1–C5 (5) | Independent strategy/population/concurrency/topology/review settings; fixed peer teams; intentional exploration; communication isolation and stopping; compatible CLI/GUI presets |
| 2A. Useful small swarms and controlled experiments | S1–S8 (8) | Useful peer exchanges, reproducible manifests, actual concurrency, controlled comparisons, representative tasks, outcome/message measurements, progressive populations and adaptive recruitment comparisons |
| 6A. Stable integration interface | I1–I4 (4) | Versioned task/result contract, lifecycle controls, authority/isolation and a validated local caller |
| 7. Advanced research additions | 2 | Evidence-led 16/32-agent scale and selective/group communication policies |

The first research step is small: one-agent and two-agent cases, followed by
3, 5 and 8 reasoning agents when justified. Reasoning populations are counted
separately from coordinators, synthesizers and verifiers. Fixed experimental
populations must not be silently changed by the adaptive benefit heuristic,
while host budgets and permissions remain authoritative.

A collaborative swarm supports direct solver-to-solver communication. A
coordinator is available where useful; it is not a mandatory AI relay for every
message. Isolated and coordinator-mediated conditions remain comparison options.
Visibility rules must cover shared artifacts and inherited context as well as
direct messages. Same-problem exploration and decomposition are different work
strategies. Useful messaging is measured through subsequent work, not chat volume.

The new integration boundary is designed early and implemented once task/result
semantics settle. It can support future external projects without absorbing
their internal designs. MOSAIC, MOSAIC DevSecOps and GBCL stay separate and deferred.

## Existing behavior and historical evidence

This revision changes documentation only. It does not change code, defaults,
permissions, tools, verification, model settings, budgets or saved runs. Existing
single/fixed/adaptive workflows, GUI, research/programming tools, downloads,
reports and continuation remain supported. Future implementation must preserve
legacy semantics and test saved-run compatibility; unavoidable breaking changes
require discussion with the owner.

The original five-agent lifetime default and fixed-mode peer restriction remain
current implementation facts, not the target limits of the new experimental
configuration. The new presets and integration interface are not shipped features.

All dated milestones remain records of their original assessment. In particular,
the latest repair remains paused at **[amount omitted]** under its approved **[amount omitted]** cap,
with tests and external behavior checks passing but no final verdict/completion.
The previous read-loop failures and partial research outcomes are not erased or
reclassified as successes. The existing 355-test offline suite record is historical;
no new software test run is claimed for this documentation revision.

## Execution boundary

Next implementation work remains reducing avoidable completion/repair overhead
locally and finishing the finite reliable baseline. Configurable teams and small
swarms follow before completion of every broader backlog item. Learned scheduling,
larger swarm populations and generalized flexible policies develop in stages.

This roadmap approval authorizes the planning update. It does not authorize a
new paid experiment matrix, an increased API cap, unrestricted tools, remote
hosting, or implementation of the separate research portfolio. API spend for
this revision: **[amount omitted]**.
