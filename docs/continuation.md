# Pausing and continuing AAWF runs

Use **Pause run** to stop a GUI task. After calls settle, its files, artifacts,
agent identities, recent histories, mailboxes, pending messages, usage and limits
are saved in an audited checkpoint. Token, dollar, turn or time exhaustion also
pauses the task. Select it in Recent runs and choose **Continue run**.

The form uses **total limits**, not additional credits. A task that has spent
$0.30 and is continued with a $2 limit has $1.70 remaining. Token, tool-call,
per-agent turn and lifetime agent counts are retained. Active time accumulates
across segments; paused time does not count. Increasing the global token/dollar
allowance adds that increase to existing child allowances, still bounded by the
shared ancestor ledger. No cumulative limit can decrease during continuation.
Output size and malformed-response retry settings can be adjusted separately.

Continuation preserves the task ID and original run directory. Completed agents
and completed reviews are retained. Unfinished agents make new decisions using
saved context; the controller does not replay their last tool invocation. A
blocked verifier can continue its assigned review; a completed failed review is
not erased. Revised candidates still need fresh independent verification.

Enable **Build & test a Python program** if the task requires Python execution.
The host only adds the fixed Docker execution tools, retaining all other permissions.
Source-bound review/test gates apply after this upgrade. A prior passing review
does not bypass current final-source checks. Once enabled, the Python verification
requirement cannot be removed during continuation. The GUI rejects the explicit
test-execution wording for sandbox tests in file-only mode before API spending.
This is a narrow configuration hint, not a general natural-language classifier.

Browser preferences remember the goal, criteria and selected settings locally.
Run state lives in SQLite, not browser storage. Closing the tab does not pause an
active run. Gracefully shutting down the server pauses it. Restarting the server
does not automatically resume or spend API credits. Current .env provider/model
settings are used on continuation; previously recorded charges remain unchanged.
Dollar amounts are accounted estimates, not a reconciliation with provider invoices.

## Recovery limits

- Checkpoints are written after orderly stop and settled accounting, not after
  every instruction. Unclean process crashes with an unknown action outcome are
  refused. Files and traces remain available for investigation.
- Interrupted API calls with unknown usage retain their full conservative charge.
  An accounting overrun or unsettled reservation blocks continuation.
- A failed external tool whose effects may have happened blocks continuation.
  Confined file operations and disposable sandbox runs can be inspected again;
  they are never automatically replayed. This is not an exactly-once guarantee
  for decisions an LLM independently chooses later.
- Pre-checkpoint runs can be imported only when they stopped cleanly and their
  usage can be reconstructed exactly. Older lead-plus-verifier runs qualify;
  older worker runs with unrecorded custom child budgets are refused.
- Scripted demo continuation is not exposed in the dashboard. The resume UI is
  for live file/Python tasks. There is currently no CLI resume command.
- Use one dashboard writer per run directory. Multi-process and remote hosting
  require additional locking and authentication work.

Regression coverage includes preserved IDs/history/accounting across restart,
no automatic duplicate tool calls, inherited review results, uncertain API usage,
legacy ledger reconstruction, audit failures, incomplete checkpoints, ambiguous
external actions, cumulative limits and role-specific verifier feedback.
