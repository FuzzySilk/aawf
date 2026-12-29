"""Readable, offline reports assembled from saved records; no model calls.

The deliberately small Markdown renderer never accepts raw HTML, images, or
active links. Model-authored text is evidence to display, never executable UI.
"""
from html import escape
import re
from .identity import agent_names


def readable(value):
    """Format structured artifacts as labeled prose instead of JSON."""
    if isinstance(value, dict):
        return "\n\n".join(f"**{str(k).replace('_', ' ').capitalize()}**\n\n{readable(v)}" for k, v in value.items())
    if isinstance(value, list):
        return "\n\n".join("- " + readable(v).replace("\n", "\n  ") for v in value)
    if value is None:
        return "Not recorded"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def report_markdown(data):
    results = data.get("results") or []
    result = results[-1] if results else {}
    agents = data.get("agents", [])
    artifacts = data.get("artifacts", [])
    names = agent_names(agents)
    answer = result.get("answer_or_artifact") or {}
    summary = answer.get("summary", "No final summary was recorded.") if isinstance(answer, dict) else readable(answer)
    final = answer.get("artifacts", []) if isinstance(answer, dict) else []
    # Some historical records keep final artifacts only in the artifact store.
    if not final:
        final = [a for a in artifacts if a.get("id") in result.get("evidence", [])]
    final_ids = {a.get("id") for a in final if isinstance(a, dict)}
    objective = next((e.get("payload", {}).get("objective") for e in data.get("events", [])
                      if e.get("event_type") == "TASK_STARTED"), None)
    objective = objective or data.get("objective") or "Goal not recorded."
    status = result.get("status", "No final result")
    cost = result.get("cost") or {}
    out = ["# AAWF — Run report", "## Final summary", readable(summary),
           f"**Run status:** {status}",
           "**Completed-run verification:** " + ("Reported as passed" if result.get("verified") else "Not recorded as passed")]
    accounting = next((e['payload'] for e in reversed(data.get('events', []))
                       if e.get('event_type') == 'SWARM_COMPLETION_ACCOUNTED'), None)
    if accounting and status == 'completed' and set(accounting['artifacts']) == final_ids:
        out.append('**Accounted completion.** Independent review passed for the final deliverable.')
        for worker, record in accounting['worker_exceptions'].items():
            out.append(f"- {names.get(worker, worker)} remained {record['status']}. "
                       f"The host recorded {len(record['contributions'])} prior contributions.")
    if status != "completed":
        out.append("**Partial results:** This run has not completed. The material below is saved work, not a finished deliverable.")
    recorded_reviews = data.get('verification') or result.get('verification_summary') or []
    if status == 'paused':
        for artifact in artifacts:
            verdicts = [review.get('verdict') for review in recorded_reviews
                        if review.get('artifact_id') == artifact.get('id')]
            if verdicts and all(v == 'passed' for v in verdicts):
                out.append(f"**Passing review on saved artifact** {artifact.get('title', 'Untitled')} "
                           f"({artifact['id']}). Run completion is pending.")
    if recorded_reviews:
        counts = {verdict: sum(r.get('verdict') == verdict for r in recorded_reviews) for verdict in ('passed', 'failed', 'unresolved')}
        out.append('**Candidate review history:** ' + ', '.join(f'{count} {verdict}' for verdict, count in counts.items())
                   + '. Each verdict applies only to its exact artifact ID; a passing candidate does not mean the run completed or a newer revision passed.')
    out += [f"**Agents:** {len(agents)} · **Accounted API / tool cost:** ${cost.get('external_cost', 0):.6f} · **Tokens:** {cost.get('total_tokens', 0):,}",
            f"**Active elapsed time:** {result.get('elapsed_time', 0):.1f} seconds · **Recorded tool calls:** {cost.get('tool_calls', 0)} · **Calls with uncertain usage:** {cost.get('uncertain_calls', 0)}",
            "**Audit chain:** " + ("Intact" if data.get("integrity") else "Not confirmed intact"),
            "This report presents the agents’ recorded conclusions. Verification is a review, not a guarantee. Recommendations and claimed tests are not proof that an action was executed; consult the trace and saved test evidence.",
            "## Final deliverable" if status == "completed" else "## Saved deliverable / work in progress"]
    deliverable_heading = out.pop()
    from .run_manifest import manifest_markdown
    out.extend(manifest_markdown(data.get('run_manifest')))
    if data.get('programming_scorecard'):
        from .programming_scorecard import detail_markdown
        out.extend(['## Programming scorecard', detail_markdown(data['programming_scorecard']).rstrip()])
    replacements = [e['payload'] for e in data.get('events', []) if e['event_type'] == 'BLOCKED_ASSIGNMENT_REPLACED' and 'files' in e['payload']]
    if replacements:
        out.append('## Reassigned programming work')
        for transfer in replacements:
            original = names.get(transfer['blocked_worker'], transfer['blocked_worker'])
            replacement = names.get(transfer['replacement'], transfer['replacement'])
            out.append(f"{replacement} took over from {original}. Assigned files: " + ', '.join(transfer['files']))
    from .research_report import recovery_markdown
    out.extend(recovery_markdown(data, names, final if status == "completed" else []))
    from .diagnostics import report_diagnostics
    out.extend(report_diagnostics(data.get('events', [])))
    from .work_ledger import report_rows
    out.extend(report_rows(data.get('events', [])))
    from .lead_recovery import report_rows as recovery_rows
    out.extend(recovery_rows(data.get('events', [])))
    from .collaboration_report import report_rows as collaboration_rows
    out.extend(collaboration_rows(data))
    candidate_checks = [e.get('payload', {}).get('record', {}) for e in data.get('events', [])
                        if e.get('event_type') == 'CANDIDATE_CHECK_COMPLETED']
    if candidate_checks:
        out += ['## Candidate self-checks',
                'Deterministic task checks only. A pass is not independent approval, semantic correctness or proof of peer benefit. Each result applies to its exact artifact and host contract.']
        for check in candidate_checks:
            out.append('**' + names.get(check.get('author'), check.get('author', 'Agent')) + '** — '
                       + ('Passed' if check.get('passed') else 'Needs correction') + ' — ' + str(check.get('artifact_id')))
            if check.get('violations'):
                out.append(readable(check['violations']))
    saved_task = next((e.get('payload', {}).get('task', {}) for e in reversed(data.get('events', []))
                       if e.get('event_type') == 'TASK_RESUMED'), None)
    if saved_task is None:
        saved_task = next((e.get('payload', {}) for e in data.get('events', [])
                           if e.get('event_type') == 'TASK_STARTED'), {})
    organization = saved_task.get('organization')
    preset = saved_task.get('context', {}).get('execution_preset')
    if preset:
        from .presets import LABELS
        out.append('**Selected preset:** ' + LABELS.get(preset.get('name'), 'Custom') + '.')
        if preset.get('name') == 'flexible':
            out.append(f"Delegation is {preset['delegation']}. Independent review is {preset['review']}.")
    if saved_task.get('context', {}).get('artifact_only'):
        out.append('**Capabilities:** artifacts only; no file, Python or web tools.')
    if organization:
        out += ['## Team configuration', readable(organization),
                'Host-owned versioned settings. Workers exclude lead/verifiers; null concurrency retains legacy scheduling within hard budgets. '
                'Legacy communication preserves existing channel rules and does not imply swarm topology enforcement.'
                if organization.get('communication') == 'legacy' else
                'Explicit communication policy applies to host-managed channels; restricted topologies currently require artifact-only execution.']
        if organization.get('version') in (2, 3, 4, 5, 6, 7, 8, 9):
            workers = [a for a in agents if a.get('role') in ('worker', 'synthesizer')]
            out += ['**Worker participation:** requested ' + (str(organization['workers']) if organization.get('workers') is not None else 'adaptive')
                    + '; created ' + str(len(workers)) + '; completed ' + str(sum(a.get('status') == 'completed' for a in workers)) + '.',
                    'Coordinator, worker and verifier slots are separate lifetime pools; unused slots cannot be borrowed or recycled.']
            if organization.get('max_active_solvers') is not None:
                peak = max((e.get('payload', {}).get('active', 0) for e in data.get('events', [])
                            if e.get('event_type') == 'SOLVER_SLOT_ACQUIRED'), default=0)
                out.append('**Recorded peak concurrent solver turns:** ' + str(peak)
                           + ' / ' + str(organization['max_active_solvers']) + '. Verifiers are excluded from this solver limit.')
        if organization.get('version') in (3, 4, 5, 6, 7, 8, 9):
            from .store import canonical
            messages = [e.get('payload', {}).get('record', {}) for e in data.get('events', []) if e.get('event_type') == 'MESSAGE_SENT']
            out += ['**Message deliveries:** ' + str(len(messages)) + ' / ' + str(organization['max_messages'])
                    + '; canonical UTF-8 bytes ' + str(sum(len(canonical(m).encode('utf-8')) for m in messages))
                    + ' / ' + str(organization['max_message_bytes']) + '.',
                    'Delivery limits are cumulative across continuation. A broadcast counts once per recipient; message arrival does not restart agents.']
        if organization.get('version') in (4, 5, 6, 7, 8, 9):
            out += ['### Same-problem exploration',
                    'Every worker receives the full objective. Declared approaches are instructions, not measured reasoning diversity.']
            for index, approach in enumerate(organization['approaches']):
                attempts = [e['payload'] for e in data.get('events', [])
                            if e.get('event_type') == 'EXPLORATION_ATTEMPT_COMPLETED'
                            and e['payload'].get('approach_index') == index]
                out.append(str(index + 1) + '. ' + readable(approach) + ' — ' +
                           ('submitted: ' + ', '.join(attempts[-1]['artifacts']) if attempts else 'no completed attempt recorded'))
                if attempts and organization.get('version') in (6, 7, 8, 9):
                    outcome = attempts[-1].get('outcome', 'not recorded')
                    out.append('   Investigation accounted for — outcome: **' + readable(outcome)
                               + '**. This is not solution acceptance or independent validation of its claims.')
            out.append('Final evidence must reference every submitted attempt. This records provenance, not proof that the lead compared them correctly.')
        if organization.get('version') in (5, 6, 7, 8, 9):
            used = sum(e.get('event_type') == 'VERIFICATION_STARTED' and e.get('payload', {}).get('final_review_reserved') is True
                       for e in data.get('events', []))
            out.append('**Final-review reserve:** ' + str(organization['final_review_slots']) + ' lifetime slots within the existing verifier pool; '
                       + str(used) + ' used. Reserved reviews require a lead-authored synthesis covering all completed worker attempts. '
                       'A reservation does not guarantee acceptance or sufficient API budget.')
    waits = [e for e in data.get('events', []) if e.get('event_type') in ('WAIT_STARTED', 'WAIT_RESUMED', 'WAIT_CYCLE_PREVENTED')]
    if waits:
        out += ['## Coordination waits', 'Recent wait transitions; full history remains in the trace.']
        for event in waits[-20:]:
            payload = event['payload']
            targets = ', '.join(names.get(id_, id_) for id_ in payload.get('agent_ids', []))
            state = {'WAIT_STARTED': 'waiting for', 'WAIT_RESUMED': 'resumed after waiting for', 'WAIT_CYCLE_PREVENTED': 'prevented from circular waiting for'}[event['event_type']]
            reason = payload.get('wake_reason') or payload.get('reason') or 'new information or completion'
            out.append('- ' + names.get(event['agent_id'], event['agent_id']) + ' ' + state + ' ' + targets + ': ' + reason.replace('_', ' ') + '.')
    runtime = saved_task.get('context', {}).get('execution_environment')
    if runtime:
        out += ['## Python execution environment',
                '**Packages:** ' + (', '.join(runtime.get('packages', [])) or 'Standard library only'),
                '**Immutable image:** ' + runtime.get('image_id', 'Not recorded'),
                'Program execution was offline. This environment is retained on continuation; exported source does not bundle the Docker image.']
    from .research_report import saved_sources
    regressions = [e.get('payload', {}).get('record', {}) for e in data.get('events', [])
                   if e.get('event_type') == 'WORKER_REGRESSION_CHECKED']
    decisions = [e.get('payload', {}).get('record', {}) for e in data.get('events', [])
                 if e.get('event_type') == 'WORKER_TEST_CHANGE_REVIEWED']
    if regressions:
        out += ['## Preserved worker regressions',
                'Original tested worker suites were rerun against integrated source in disposable sandboxes. '
                'Producer and verifier executions are separate; a pass is not proof of complete coverage.']
        for check in regressions:
            if check.get('status') != 'running':
                out.append('- **' + check['status'] + '** · `' + check['baseline_id'] + '` · agent `' + check['agent_id']
                           + '` · source `' + check['source_snapshot_sha256'] + '` · ' + check.get('diagnostic', ''))
        for decision in decisions:
            out += ['**Explicit independent test-change decision:** `' + decision['baseline_id'] + '`; not program approval.',
                    readable(decision['rationale'])]
    acceptance_contract = saved_task.get('context', {}).get('host_acceptance')
    if acceptance_contract:
        checks = [e.get('payload', {}).get('record', {}) for e in data.get('events', [])
                  if e.get('event_type') == 'HOST_ACCEPTANCE_RECORDED']
        out += ['## Host executable acceptance',
                'Profile: **' + acceptance_contract['profile'] + '**. These are host-run sandbox checks, separate from model approval.',
                'A pass applies only to its recorded source, check hash and Python environment.']
        if not checks:
            out.append('**Pending:** No host acceptance execution has been recorded; completion is gated.')
        for check in checks:
            if check.get('status') == 'running':
                continue
            out += ['- **' + check.get('status', 'unknown') + '** · source `' + check.get('source_snapshot_sha256', '') + '`',
                    '```text\n' + str(check.get('diagnostic', '')).replace('```', "'''") + '\n```']
    sources = saved_sources(data)
    if sources:
        out += ['## Retrieved web sources',
            'These are host-recorded snapshots, not proof of the agents\' conclusions. Use the saved source export for numbered page text.'] + [
            f"- {s['id']} — {s['url']} — retrieved {s['retrieved_at']} — {len(s['lines'])} lines — SHA-256 {s['content_sha256']}"
            for s in sources]
    out += ['## Acceptance checklist',
            'Each checklist belongs to its reviewed artifact. Inspection is reviewer judgment; execution references recorded sandbox checks. Neither guarantees complete correctness. Superseded reviews do not establish acceptance of the final deliverable.']
    reviews = data.get('verification') or result.get('verification_summary') or []
    if not reviews:
        out.append('**Unverified:** No independent requirement checklist has been recorded.')
        task = next((e.get('payload', {}) for e in data.get('events', []) if e.get('event_type') == 'TASK_STARTED'), {})
        pending = [('objective', objective)] + [(f'acceptance_{i+1}', value) for i, value in enumerate(task.get('acceptance_criteria', []))]
        pending += [(f'constraint_{i+1}', value) for i, value in enumerate(task.get('constraints', []))]
        for id_, criterion in pending:
            out += [f'**{id_} — UNVERIFIED**', str(criterion)]
    for review in reviews:
        target = review.get('artifact_id', 'Not recorded')
        out.append(f"### Checklist for {target}" + (' — final deliverable' if status == 'completed' and target in final_ids else ' — reviewed candidate'))
        target_artifact = next((a for a in artifacts if a.get('id') == target), {})
        out.append('**Candidate:** ' + str(target_artifact.get('title', target)) + ' · **Recorded verdict:** ' + str(review.get('verdict', 'unverified')).upper())
        checks = review.get('criterion_checks') or []
        if not checks:
            out.append('**Unverified:** No requirement checklist was recorded in this review. A historical passing verdict is not a criterion-by-criterion assessment.')
            continue
        for row in checks:
            out += [f"**{row.get('criterion_id', 'Unknown criterion')} — {row.get('status', 'unverified').upper()}**",
                    readable(row.get('criterion', 'Requirement text not recorded.')),
                    '**Method:** ' + {'inspection': 'Inspection (reviewer judgment)', 'execution': 'Execution (recorded sandbox check)', 'not_checked': 'Not checked'}.get(row.get('method'), 'Not recorded'),
                    '**Assessment:** ' + str(row.get('rationale', 'No rationale recorded.')),
                    '**Evidence artifacts:** ' + (', '.join(row.get('evidence', [])) or 'None'),
                    '**Execution events:** ' + (', '.join(row.get('tool_event_ids', [])) or 'None')]
            if row.get('target_quotes'):
                out.append('**Host-matched excerpts from the reviewed artifact**')
                out.extend('> ' + q.replace('\n', '\n> ') for q in row['target_quotes'])
    repairs = {}
    for event in data.get('events', []):
        if event.get('event_type') == 'REPAIR_RECORDED':
            note = event.get('payload', {}).get('record', {})
            if note.get('id'):
                repairs[note['id']] = note
    if repairs:
        out += ['## Repair history',
                'These are producer claims, not independent approvals. Notes apply only to the named '
                'candidate and source hash; later edits or review findings require new notes. '
                'Consult that candidate’s independent acceptance checklist for its verdict.']
        for note in repairs.values():
            out += [f"### {note['criterion_id']} — claimed addressed",
                    readable(note['criterion']), '**Change / check:** ' + note['change_summary'],
                    '**Candidate:** ' + note['artifact_id'], '**Responds to review:** ' + note['verification_id'],
                    '**Source hash:** ' + note['source_snapshot_sha256'],
                    '**Changed files:** ' + (', '.join(note['files']) or 'No file edits claimed'),
                    '**Producer evidence:** ' + ', '.join(note['evidence']),
                    '**Execution events:** ' + (', '.join(note['tool_event_ids']) or 'No execution claimed')]
    out.append(deliverable_heading)

    def artifact_text(artifact):
        from .research_report import answer_markdown
        content = artifact.get('content', 'No content recorded.')
        rendered = answer_markdown(content) if artifact.get('type')=='research_answer' and isinstance(content,dict) and content.get('version')==1 else readable(content)
        return ["### " + str(artifact.get("title", "Untitled artifact")),
                f"**Author:** {names.get(artifact.get('author'), artifact.get('author', 'Unknown'))}",
                f"**Artifact reference:** `{artifact.get('id', 'Not recorded')}`",
                rendered]

    for artifact in final:
        if isinstance(artifact, dict):
            out.extend(artifact_text(artifact))
    if not final:
        out.append("No final artifact was published. See the final summary and agent contributions below.")
    out += ["## Agent contributions", "Every recorded agent is included. Summaries are the agents’ own statements; full published work follows each contribution."]
    for agent in agents:
        out += ["### " + names[agent["id"]],
                f"**Status:** {agent.get('status', 'Unknown')} · **Actions:** {agent.get('steps', 0)}",
                f"**Agent reference:** `{agent['id']}`",
                "**Assignment**", readable(agent.get("objective", "Not recorded")),
                "**Reported outcome**", readable(agent.get("summary") or "No completion summary recorded.")]
        own = [a for a in artifacts if a.get("author") == agent["id"]]
        if not own:
            out.append("No published artifact recorded for this agent.")
        for artifact in own:
            if artifact.get("id") in final_ids:
                out.append("Published final deliverable shown above: " + str(artifact.get("title", artifact["id"])))
            else:
                out.extend(artifact_text(artifact))
    from .agent_timing import timing_markdown
    out.extend(timing_markdown(data.get('agent_timing')))
    out.append("## Independent verification findings")
    reviews = data.get("verification") or result.get("verification_summary") or []
    for review in reviews:
        out += [f"### {names.get(review.get('author'), 'Verifier')} — {review.get('verdict', 'Verdict not recorded')}",
                f"**Reviewed artifact:** `{review.get('artifact_id', 'Not recorded')}`",
                readable(review.get("findings", []))]
        if review.get('research_checks'):
            from .research_report import review_markdown
            out.append(review_markdown(review['research_checks']))
    if not reviews:
        out.append("No independent verification findings were recorded.")
    out += ["## Open questions and next steps", readable(result.get("open_questions")) if result.get("open_questions") else
            "No separate open questions were recorded in the result. The deliverables and reviews above may describe remaining assumptions, limitations, or manual checks.",
            "## Original goal", readable(objective), "## About this report", f"**Task reference:** `{data.get('task_id', 'Unknown')}`",
            "Assembled from saved results, agent summaries, published artifacts, and verification records without another model call. It does not add new analysis or change the audit log. The JSON result and full trace remain available. Program source files, when present, are separate deliverables available through the Files tab and project ZIP."]
    return "\n\n".join(out) + "\n"


def _inline(text):
    # Escape first; formatting generates only fixed tags. URLs remain plain text.
    parts = re.split(r"(`[^`\n]+`)", text)
    for i, part in enumerate(parts):
        if part.startswith("`") and part.endswith("`"):
            parts[i] = "<code>" + escape(part[1:-1]) + "</code>"
        else:
            parts[i] = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escape(part))
    return "".join(parts)


def markdown_html(markdown):
    """Render headings, paragraphs, lists, quotes, code, and pipe tables safely."""
    lines = markdown.splitlines()
    out, i = [], 0
    headings = set()
    def cells(line):
        return line.strip().strip("|").split("|")
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.startswith("```"):
            i += 1
            code = []
            while i < len(lines) and not lines[i].startswith("```"):
                code.append(lines[i]); i += 1
            out.append("<pre><code>" + escape("\n".join(code)) + "</code></pre>")
            i += 1
            continue
        if i + 1 < len(lines) and "|" in line and all(re.fullmatch(r"\s*:?-{3,}:?\s*", c) for c in cells(lines[i + 1])):
            out.append('<div class="table-wrap"><table><thead><tr>' + "".join("<th>" + _inline(c.strip()) + "</th>" for c in cells(line)) + "</tr></thead><tbody>")
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                out.append("<tr>" + "".join("<td>" + _inline(c.strip()) + "</td>" for c in cells(lines[i])) + "</tr>")
                i += 1
            out.append("</tbody></table></div>")
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", line)
        if heading:
            level = len(heading[1])
            anchor = re.sub(r"[^a-z0-9]+", "-", heading[2].lower()).strip("-") or "section"
            base, suffix = anchor, 1
            while anchor in headings:
                suffix += 1
                anchor = f"{base}-{suffix}"
            headings.add(anchor)
            out.append(f'<h{level} id="{anchor}">' + _inline(heading[2]) + f"</h{level}>")
        elif re.match(r"^\s*(?:[-*]|\d+\.)\s+", line):
            ordered = bool(re.match(r"^\s*\d+\.", line))
            tag = "ol" if ordered else "ul"
            pattern = r"^\s*\d+\.\s+" if ordered else r"^\s*[-*]\s+"
            out.append(f"<{tag}>")
            while i < len(lines) and re.match(pattern, lines[i]):
                item = re.sub(pattern, "", lines[i]); i += 1
                # Preserve wrapped text and subordinate bullets in the same item.
                while i < len(lines) and lines[i].startswith("  ") and lines[i].strip():
                    item += "\n" + lines[i].strip(); i += 1
                out.append("<li>" + _inline(item).replace("\n", "<br>") + "</li>")
            out.append(f"</{tag}>")
            continue
        elif line.startswith("> "):
            out.append("<blockquote>" + _inline(line[2:]) + "</blockquote>")
        else:
            out.append("<p>" + _inline(line) + "</p>")
        i += 1
    return "\n".join(out)


STYLE = """
:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;background:#eef2f5;color:#203040;font:16px/1.65 system-ui,sans-serif}
main{max-width:1050px;margin:32px auto;padding:48px;background:white;border:1px solid #d6dfe5;border-radius:12px}
h1{font-size:2rem;color:#123a46}h2{margin-top:2.5em;padding-top:1em;border-top:2px solid #cbdadf;color:#145565}h3{margin-top:2em;color:#285364}
p,li,td{overflow-wrap:anywhere}table{border-collapse:collapse;width:100%;font-size:.9em}th,td{border:1px solid #ccd8df;padding:10px;text-align:left;vertical-align:top}th{background:#edf4f6}.table-wrap{overflow:auto}
code{font-size:.9em;background:#f1f4f6;padding:2px 4px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f1f4f6;padding:16px}blockquote{border-left:4px solid #54a7a5;padding-left:20px;color:#456}
.report-tip{font-size:13px;color:#526776}@media(max-width:700px){main{margin:0;padding:22px;border:0;border-radius:0}}
nav{display:flex;flex-wrap:wrap;gap:8px 18px;margin-bottom:24px}nav a{color:#145565;font-size:14px}h2:first-of-type{margin-top:1.2em}
.timing{margin:1em 0}.timing .lane{display:grid;grid-template-columns:minmax(5em,18%) 1fr;gap:8px;align-items:center;font-size:.85em;margin:4px 0}.timing .track{position:relative;height:16px;background:#eee;overflow:hidden}.timing .bar{position:absolute;inset-block:1px;min-width:1px}.timing .legend{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:.8em;margin:.5em 0}.timing .legend i{display:inline-block;width:10px;height:10px;margin-right:5px}.timing .model{background:#2874a6}.timing .tool{background:#18785d}.timing .peer{background:#bd791e}.timing .slot{background:#8556a9}.timing .budget{background:#aa4b57}.timing .scheduled{background:#61717e}.timing .incomplete{background-image:repeating-linear-gradient(45deg,transparent 0 3px,#ffffff90 3px 5px)}
@media print{body{background:white;font-size:11pt}main{max-width:none;margin:0;padding:0;border:0}.report-tip,nav{display:none}h2,h3{break-after:avoid}tr,pre{break-inside:avoid}.table-wrap{overflow:visible}}
"""


def report_html(data):
    completed = bool(data.get("results") and data["results"][-1].get("status") == "completed")
    deliverable = "final-deliverable" if completed else "saved-deliverable-work-in-progress"
    scorecard_link = '<a href="#programming-scorecard">Programming scorecard</a>' if data.get('programming_scorecard') else ''
    timing_link = '<a href="#agent-timing">Agent timing</a>' if (data.get('agent_timing') or {}).get('rows') else ''
    body = markdown_html(report_markdown(data))
    settings_link = '<a href="#run-settings">Run settings</a>' if (data.get('run_manifest') or {}).get('sessions') else ''
    if timing_link:
        from .agent_timing import timing_chart
        heading = '<h2 id="agent-timing">Agent timing</h2>'
        body = body.replace(heading, heading + timing_chart(data['agent_timing']), 1)
    navigation = ('<nav aria-label="Report sections"><a href="#final-summary">Summary</a>'
                  f'{settings_link}{scorecard_link}{timing_link}<a href="#acceptance-checklist">Acceptance checklist</a>'
                  f'<a href="#{deliverable}">Deliverable</a><a href="#agent-contributions">All agents</a>'
                  '<a href="#independent-verification-findings">Verification</a>'
                  '<a href="#open-questions-and-next-steps">Open questions</a><a href="#original-goal">Original goal</a></nav>')
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
            '<title>AAWF — Run report</title><style>' + STYLE + '</style></head><body><main>'
            '<p class="report-tip">AAWF / Saved run report · Use your browser’s Print command to print or save as PDF.</p>'
            + navigation + body + '</main></body></html>')
