# Read-only web research

AAWF can read approved public websites, save source snapshots, and optionally use
Brave Search for discovery. These are host-owned tools shared by the lead, workers
and independent reviewers. They do not grant the Python sandbox network access.
Web access is off by default.

## Dashboard

Run `python -m aawf gui`, open **Read-only web research**, and enter starting HTTPS
URLs. Their exact hosts become approved for that run. Additional approved hosts
can be listed separately. For example, `docs.python.org` does not also approve
`www.python.org` or arbitrary subdomains.

Give the agents a goal and acceptance criteria describing the questions to answer
and the required evidence. Ask for URL, saved source ID and line citations. Choose
an ordinary API budget; web tools do not increase it. The Report tab lists retrieved
sources and offers **Save source snapshots**. CLI traces also produce
`trace-sources.html` and `trace-sources.md` when pages were saved. These exports
contain extracted text with the same line numbers used by agents.

Web capability is intentionally not remembered as a form preference: approve
hosts for each new run. Continuing an existing run retains its original policy.

## Optional Brave Search

URL reading needs no Brave account. To add search, put your own key in the local
`.env` file, never in a goal, browser form or repository:

```dotenv
BRAVE_SEARCH_API_KEY=your-key
AAWF_BRAVE_COST_PER_SEARCH=0.005
```

Refresh the dashboard configuration, then enable **Brave Search** for the run.
With search enabled you may supply approved hosts without starting URLs. Each
search selects one approved exact host; returned links outside that host are
discarded. Search snippets are discovery hints; agents must fetch pages before
citing page contents. Queries are sent to Brave and recorded in the private run
trace, so use public research terms rather than confidential task data.

The configured cost is a conservative allowance charged to the shared dollar
budget for every search tool invocation, including failed or locally rejected
calls. The default is [amount omitted], based on the Search price shown on the
[Brave API page](https://brave.com/search/api/) when implemented. Check your own
plan and update this value when prices change; free credits are not assumed and
the harness does not fetch your invoice. Search also consumes the shared HTTP
request/byte allowance. There are no automatic search retries.

The key is sent only in a header to the fixed Brave API endpoint. It is not placed
in model context, task metadata, browser configuration, saved results or ordinary
logs. API redirects are rejected without forwarding the key.

## CLI

```text
python -m aawf run "Explain json.loads input types and errors with source citations; obtain independent review" --web-url https://docs.python.org/3/library/json.html --max-cost 0.50 --max-tokens 300000 --timeout 240 --output runs/json-research
```

Optional discovery example (requires the separate Brave key):

```text
python -m aawf run "Find official guidance on JSON decoding and produce a cited note with independent review" --web-search --web-host docs.python.org --web-searches 3 --web-requests 12 --max-cost 0.50 --max-tokens 300000 --timeout 240 --output runs/json-search
```

Repeat `--web-url` and `--web-host` to approve more starting points. These are paid
agent runs; the stated cost cap includes model and search allowances. Conservative
per-call token reservations can pause a run before all nominal tokens are spent.
The saved run can be continued from the dashboard without restarting its work.

## Tools and evidence

| Tool | Purpose |
| --- | --- |
| `web_fetch` | Fetch an approved page, save its snapshot, return an initial excerpt. Repeated URLs use the saved snapshot. |
| `web_read` | Read more numbered lines of an existing snapshot without network access. |
| `web_find` | Find literal text and matching line numbers in a saved snapshot. |
| `web_sources` | List saved source metadata and request/byte usage. |
| `web_search` | Optional Brave discovery within one approved host. |

Snapshots record requested/final URLs, retrieval time, extracted text, links,
and SHA-256 hashes of the response body and extracted text. Raw HTML is not kept;
hashes identify what was fetched but are not a proof of factual correctness.
Search records remain separate from fetched source records.

A passing review of an artifact that cites saved source IDs or their URLs must
include the assigned verifier's own successful `web_read` for each such source.
This also checks citations in supporting artifacts referenced by `evidence`.
Producer reads, search snippets, and empty excerpts do not satisfy the check.
Unknown correctly shaped source IDs are rejected. Failed/unresolved reviews can
still be submitted without reading an unavailable source.

This gate establishes inspection provenance only: it does not prove every cited
line was read, that the lines support the conclusion, or that a website is correct.
It detects supported source identifiers/URLs, not arbitrary natural-language
citations. Optional [structured research questions](research-evidence.md) add
claim-to-line references, reviewer judgments and exact read-coverage checks.
Broader semantic quality tests remain future work. All existing program and
independent-review gates still apply.

## Network and continuation boundaries

- Public HTTPS on port 443 only, with exact approved DNS hosts. No embedded URL
  credentials, IP literals, wildcards, private/local addresses or mixed
  public/private DNS answers. Each connection uses the validated IP while TLS
  validates the original hostname; redirects are checked again.
- GET only; no cookies, sign-ins, browser automation, forms, JavaScript execution,
  proxy environment settings, PDF parsing, downloaded code execution or media.
  Supported response types are HTML, XHTML and plain text.
- `robots.txt` permission is checked and cached for an hour. A 404 allows reading;
  unavailable/redirected robots files fail closed. Minimum request spacing is
  one second per site, with supported crawl delays up to ten seconds.
- Defaults: 16 HTTP requests and five searches per run; configured maxima are
  100 requests and 20 searches. Robots requests, redirects and failures count.
  Responses are capped below 512,000 bytes; total accounted bodies are capped at
  2,000,000 bytes. Socket timeouts and read deadlines bound individual operations.
- Requests interrupted or failed without a complete response retain their full
  byte reservation. Search costs are settled even on cancellation. Saved reads
  remain available when network limits are exhausted.
- Continuation preserves sources, request/search counts, costs and approved hosts.
  It cannot silently reset network limits, change search pricing or add hosts.
  Start a new run to change that policy. Existing dollar/turn limits can still be
  increased using the normal continuation controls.

Page text and snippets are untrusted data. They cannot grant tools or override
host policy. Prompt injection, unreliable sources, weak review and misleading
claims remain quality risks; use independent checks for consequential conclusions.
Keep traces and exports private when task data or URL query strings are sensitive.

The transport uses the standard library's
[HTTPS client](https://docs.python.org/3/library/http.client.html),
[IP address checks](https://docs.python.org/3/library/ipaddress.html), and
[robots parser](https://docs.python.org/3/library/urllib.robotparser.html), with
explicit address exclusions for older supported Python versions.
