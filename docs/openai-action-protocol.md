# OpenAI action protocol

The Responses adapter uses strict native functions for one action per turn.
File writes, edits and independent Python checks carry direct typed string arguments;
other actions use the `aawf_action` envelope. Host validation and permission checks
remain authoritative. The latest executed action and actual result are provided
as context, never automatically replayed.

Malformed actions have bounded, budget-aware recovery. Every attempt is accounted
for; uncertain usage is conservatively charged. Diagnostics categorize response
status, incomplete output, parsing/schema failures and usage without logging raw
rejected responses or credentials. Reasoning effort is optional and model-dependent.

See [coding reliability](program-reliability-fix.md),
[acceptance validation](acceptance-validation.md), and [test commands](validation.md).

Transport failures now record safe categories, request phase and timing. Socket timeout is configurable; uncertain charges remain preserved. See [transport and saved continuation](transport-and-worker-continuation.md).
