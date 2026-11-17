# Artifact publication and author attribution

Implemented November 4, 2026.

Ordinary artifact publication now has a dedicated `aawf_publish_artifact` function
in the OpenAI adapter. Its strict envelope requires type, title, content format,
content, evidence, confidence and objective. Unspecified confidence/objective use
null; absent evidence uses an empty list. The host still assigns author and ID.

This follows the documented strict-function requirements: declare every field as
required, disallow extra fields and use nullable types for optional values.
[Official OpenAI function-calling documentation](https://developers.openai.com/api/docs/guides/function-calling).

Use `content_format: "text"` for ordinary prose. Use `"json"` when the task expects
structured content, with one JSON value in the content string. Explicit format
preserves JSON-looking prose as text and preserves objects, arrays and scalar
values as their actual types. Arbitrary task JSON still requires parsing; strict
outer fields do not guarantee correct JSON inside a string or a correct answer.
Duplicate keys, invalid encoding, nonfinite values and oversized content are
rejected with safe diagnostics and complete usage accounting.

The new function translates into the existing host `publish_artifact` action.
Evidence permissions, review requirements, budgets and all domain validation
remain authoritative. It cannot invent author fields or approve work. Existing
providers, saved history and legacy action envelopes remain compatible. Dedicated
program and research publication functions remain available for their contracts.
Historical calls are represented as already executed calls, never replayed.

Artifact indexes now show the host-derived author label beside the author ID.
Exploration assignments and submitted attempts also include stable agent labels.
These additions follow existing visibility filters and do not change stored
artifacts or historical audit records. Guidance distinguishes critiques from
requested complete candidates, asks agents to inspect cited evidence and explain
accepted/rejected feedback, and warns against attributing their own work to peers.
Labels and citations cannot prove actual understanding or semantic influence.

Regression tests cover required fields, exact text/JSON round trips, malformed
content, safe diagnostics, usage and recovery, one publication across retries,
history compatibility, hidden references and misleading artifact titles. A paid
schema probe can check API acceptance; a separately evaluated swarm trial is
still needed to measure useful collaboration and end-to-end improvement.
The 86 targeted publication, action, review, research, exploration and communication
checks pass. These are local controls, not claims about real-model task success.
The final full suite ran 492 tests: **476 passed and 16 skipped**. The separately
recorded intermittent Windows HTTP issue remains open despite this clean run.

## Local evidence

One authorized forced-function API probe on the configured gpt-5.4-mini returned a valid typed
publication in one request: 5,242 input tokens, 52 output tokens, [amount omitted];
zero reasoning tokens and zero uncertain calls. Approved ceiling [amount omitted], conservative
reservation [amount omitted]. No automatic retry and no swarm/task execution occurred.
This is schema acceptance, not proof of semantic correctness or improved swarms.
Local record: `runs/saved_trial`.
