# AAWF roadmap

Implemented: bounded lead/worker collaboration, peer messages, shared artifacts,
permissions, accounting, audit trails, OpenAI action protocol, CLI, local dashboard,
pause/continuation, source export, Python Docker execution, independent reviewers,
requirement checklists and human-readable reports.

Next priorities:

1. Improve repair coordination: address every rejected criterion before another
   review, manage worker budgets and reserve enough lifetime slots for revisions.
2. Add host-authored acceptance cases and measure false approvals across varied tasks.
3. Compare single, fixed-team and adaptive modes under matched budgets and repeated trials.
4. Add controlled repository/file inputs, dependencies, additional languages and research tools.
5. Improve input management, approval UI, history navigation, packaging and crash reconciliation.
6. Collect reliable scheduling data, then implement and evaluate an optional learned scheduler.
7. Explore a flexible harness profile with configurable review and host-granted tools.

The learned scheduler is not implemented. Source inspection, file presence and
passing tests are not proofs of complete correctness. Local development runs and
personal task data are excluded from this repository.
