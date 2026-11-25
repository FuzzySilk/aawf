"""Deterministic worker context projection; never a permission boundary."""
import copy

from .store import canonical


CONTEXT_SECTIONS = ('task', 'agents', 'artifact_index', 'verification_status',
                    'validation_requirements', 'host_workflow', 'research_workflow', 'recovery_state', 'work_progress', 'lead_recovery')


def artifact_transport_context(context):
    """Lossless references for repeated contract text in the OpenAI user message.

    Do not change provider-neutral context, native outputs, evidence or task data.
    References target exact text that remains in this same request, not a summary.
    """
    if not context.get('task', {}).get('context', {}).get('artifact_only'):
        return context
    result = copy.deepcopy(context)
    task = result['task']
    objective = task.get('objective')
    refs = {}
    if isinstance(objective, str) and len(objective.encode()) > 200:
        refs[objective] = 'task.objective'
    for field in ('acceptance_criteria', 'constraints'):
        for index, value in enumerate(task.get(field, [])):
            if isinstance(value, str) and len(value.encode()) > 200:
                refs.setdefault(value, f'task.{field}[{index}]')

    def refer(row, field):
        value = row.get(field)
        if isinstance(value, str) and value in refs and field + '_reference' not in row:
            row.pop(field)
            row[field + '_reference'] = refs[value]
            return 1
        return 0

    count = refer(result.get('agent', {}), 'objective')
    count += refer(result.get('snapshot', {}), 'task')
    # Resumed artifact-only runs have no native call/output replay. Their
    # historical publications repeat host metadata alongside immutable evidence.
    last = result.get('last_result')
    if isinstance(last, dict) and last.get('continuation') is True:
        # A caller may share dictionaries between review status and saved action
        # results. Editing status metadata must never rewrite those action results.
        last = result['last_result'] = copy.deepcopy(last)
        history = copy.deepcopy(result.get('recent_history', []))
        if 'recent_history' in result:
            result['recent_history'] = history
        if history and history[-1].get('action') == 'wait' and 'previous_result' in last:
            previous = canonical(last['previous_result'])
            if (len(previous.encode()) > 500 and 'previous_result_reference' not in last
                    and previous == canonical(history[-1].get('result'))):
                del last['previous_result']
                last['previous_result_reference'] = f'recent_history[{len(history)-1}].result'
                count += 1
        for entry in history:
            action, output = entry.get('action'), entry.get('result')
            if not isinstance(output, dict):
                continue
            artifact = output.get('artifact') if action == 'submit_candidate' else output
            if action in ('publish_artifact', 'submit_candidate', 'finish_followup', 'choose_recovery') and isinstance(artifact, dict) and 'id' in artifact and 'evidence' in artifact:
                artifact = dict(artifact)
                count += refer(artifact, 'objective')
                entry['result'] = {**output, 'artifact': artifact} if action == 'submit_candidate' else artifact
    for row in result.get('validation_requirements', []):
        count += refer(row, 'text')
    # Review verdicts, rationales, findings, evidence and check IDs remain intact.
    for status in result.get('verification_status', []):
        for report in status.get('reports', []):
            for check in report.get('criterion_checks', []):
                count += refer(check, 'criterion')
    trimmed = 0
    for status in result.get('verification_status', []):
        if status.get('status') != 'unreviewed':
            continue
        for field in ('active_verifier_ids', 'paused_verifier_ids', 'reports'):
            if status.get(field) == []:
                status.pop(field)
                trimmed += 1
        if status.get('review_evidence_for', False) is None:
            status.pop('review_evidence_for')
            trimmed += 1
    if count or trimmed:
        result['transport_references'] = {
            'count': count, 'empty_review_fields_removed': trimmed,
            'instruction': '*_reference fields point to byte-identical text retained at the named path in this request. '
            'Resolve them as the original field text; no requirement or evidence is waived. '
            'Unreviewed entries omit only empty reviewer/report lists and null review_evidence_for. '
            'Full metadata remains available through read_context.'}
    # Small requests should not grow just to carry the reference instructions.
    if len(canonical(result).encode()) >= len(canonical(context).encode()):
        return context
    return result


def focus_artifact_context(context):
    """Reduce repeat metadata/history, never the current evidence or permissions."""
    if not context.get('task', {}).get('context', {}).get('artifact_only'):
        return context
    result = copy.deepcopy(context)
    task_objective = result['task']['objective']
    own_objective = result['agent']['objective']
    for row in result.get('artifact_index', []) + result.get('agents', []):
        objective = row.get('objective')
        if objective == task_objective:
            row.pop('objective')
            row['objective_reference'] = 'task.objective'
        elif objective == own_objective:
            row.pop('objective')
            row['objective_reference'] = 'agent.objective'

    def artifact_reference(value):
        return {k: value[k] for k in ('id', 'type', 'title', 'author', 'evidence') if k in value}

    compacted = 0
    for entry in result.get('recent_history', [])[:-1]:
        value = entry.get('result')
        if not isinstance(value, dict) or 'error' in value or len(canonical(value).encode()) <= 2000:
            continue
        action = entry.get('action')
        if action == 'publish_artifact' and isinstance(value.get('id'), str):
            reduced = artifact_reference(value)
            reduced['retrieve'] = {'action': 'read_workspace', 'arguments': {'query': value['id']}}
        elif action in ('read_workspace', 'read_artifacts') and isinstance(value.get('artifacts'), list):
            reduced = {**value, 'artifacts': [artifact_reference(a) for a in value['artifacts']],
                       'verification': [{k: r[k] for k in ('id', 'artifact_id', 'author', 'verdict', 'findings') if k in r}
                                        for r in value.get('verification', [])],
                       'retrieve': 'read_artifacts(artifact_ids=[...]) for complete saved artifacts; read_workspace for review metadata.'}
        elif action == 'read_context':
            sections = [k for k in value if k in CONTEXT_SECTIONS]
            if not sections:
                continue
            reduced = {'sections': sections, 'retrieve': {'action': 'read_context', 'arguments': {'sections': sections}}}
        else:
            continue
        reduced.update(context_omitted=True, note='Older result abbreviated. This action already executed; recall returns current authorized records.')
        entry['result'] = reduced
        entry.pop('arguments', None)
        compacted += 1
    result['context_profile'] = {
        'name': 'artifact_focused_v1', 'original_bytes': len(canonical(context).encode()),
        'projected_bytes': len(canonical(result).encode()), 'compacted_history_results': compacted,
        'note': 'Metadata references point to exact objectives already in this context. Task, assignment, messages, '
                'snapshot, latest result, latest history entry and errors are retained. Full records remain '
                'available through authorized read_workspace/read_context/query_agents. Byte counts are not billed tokens.'}
    return result


def focus_research_context(context):
    """Remove redundant saved bodies; retain canonical evidence and recall.

    Retain the latest result, errors, task, messages and verifier snapshot intact.
    Full artifact content remains available through the existing authorized read.
    Continuation's previous_result duplicates history and can recursively grow;
    omit it from this projection only, preserving the checkpoint and audit trail.
    """
    if not context.get('research_workflow'):
        return context
    result = copy.deepcopy(context)
    last = result.get('last_result')
    if isinstance(last,dict) and last.get('continuation') is True:
        last.pop('previous_result',None)
        last['history_note'] = 'Previous actions already executed. Latest action result is in recent_history; saved artifacts remain readable.'
    compacted = 0
    for entry in result.get('recent_history',[])[:-1]:
        value = entry.get('result')
        if (result['agent']['role']=='lead' and entry.get('action')=='read_workspace'
                and isinstance(value,dict) and 'error' not in value and isinstance(value.get('artifacts'),list)
                and len(canonical(value).encode())>2000):
            # These are immutable saved artifacts, not source reads. Keep IDs and
            # verdicts; complete bodies are available through authorized recall.
            value = entry['result'] = copy.deepcopy(value)
            value['artifacts'] = [{k:a[k] for k in ('id','type','title','author') if k in a}
                                  for a in value['artifacts']]
            value['verification'] = [{k:r[k] for k in ('id','artifact_id','verdict','author') if k in r}
                                     for r in value.get('verification',[])]
            value['context_omitted'] = True
            value['retrieve'] = 'read_workspace(query=artifact ID) for full content; read_context(sections=["verification_status"]) for current review details.'
            entry.pop('arguments',None)
            compacted += 1
        if entry.get('action') != 'publish_artifact' or not isinstance(value,dict) or 'error' in value:
            continue
        if value.get('type') not in ('research_answer','research_review') or not isinstance(value.get('id'),str):
            continue
        entry['result'] = {key:value[key] for key in ('id','type','title','author') if key in value}
        entry['result'].update(context_omitted=True,
            retrieve={'action':'read_workspace','arguments':{'query':value['id']}},
            note='Already published; immutable content is saved and can be read by ID.')
        # The adapter already omits historical arguments; other providers should
        # not receive an extra full copy of this same published content either.
        entry.pop('arguments',None)
        compacted += 1
    result['context_profile'] = {'name':'research_focused_v1',
        'original_bytes':len(canonical(context).encode()), 'projected_bytes':len(canonical(result).encode()),
        'compacted_history_results':compacted,
        'note':'Projection only: source reads, task, snapshot, messages and latest history result are retained. '
               'Byte counts are not billed tokens. Use read_workspace for full saved artifacts.'}
    return result


def focus_verifier_context(context):
    """Do not prime a program review with its producer's claimed conclusion.

    Canonical artifacts/audit records are unchanged and remain explicitly readable.
    Non-program artifacts can themselves be the deliverable, so retain them intact.
    """
    if context['agent']['role'] != 'verifier':
        return context
    artifact = context.get('snapshot', {}).get('artifact', {})
    content = artifact.get('content')
    if artifact.get('type') != 'program' or not isinstance(content, dict) or not content.get('host_assembled'):
        return context
    result = copy.deepcopy(context)
    projected = result['snapshot']['artifact']
    projected['content'].pop('summary', None)
    projected.pop('confidence', None)
    result['snapshot']['producer_claim_note'] = (
        'The producer completion summary is omitted from this initial view. Review actual saved files '
        'against the task contract. Source hashes, filenames and recorded execution metadata are retained. '
        'The canonical artifact is available through read_workspace if needed; its summary is only a claim.')
    if context.get('task', {}).get('context', {}).get('reviewed_program_summary'):
        result['snapshot']['producer_claim_note'] = (
            'Your review includes the exact proposed public summary. After independently checking the behavior, '
            'use the action below and read content.summary. Compare each user-facing claim with what your '
            'own checks actually exercised. If reading the summary reveals an untested claim, run a focused '
            'check for that claim while the tools and budget permit. Then publish the evidence and report '
            'agreement, contradiction or remaining uncertainty.')
        result['snapshot']['read_proposed_summary'] = {
            'action': 'read_artifacts', 'arguments': {'artifact_ids': [context['agent']['verification_target']]}}
    return result


def focus_worker_context(context):
    """Keep the public contract and current result intact; reduce repeated context.

    Input has already been filtered for the agent's permissions. Full authorized
    metadata remains available through read_context, and source/artifacts through
    their existing read actions. No model-generated summaries or extra API calls.
    """
    agent = context['agent']
    workflow = context.get('host_workflow')
    if (not isinstance(workflow, dict) or workflow.get('completion_scope') != 'assigned_subtask_handoff'
            or agent.get('role') == 'verifier'):
        return context
    result = copy.deepcopy(context)
    own, parent = agent['id'], agent['parent_id']
    refs = {ref for m in context.get('messages', []) + context.get('recent_messages', [])
            for ref in m.get('artifact_refs', [])}
    refs.update(ref for ref in context.get('snapshot', {}).get('relevant_artifacts', []) if isinstance(ref, str))
    result['artifact_index'] = [a for a in result['artifact_index']
                                if a['author'] in {own, parent} or a['id'] in refs]
    selected = {a['id'] for a in result['artifact_index']}
    result['verification_status'] = [r for r in result['verification_status'] if r['artifact_id'] in selected]
    for other in result['agents']:
        if other['id'] != own and other['parent_id'] != own:
            other.pop('summary', None)
            other.pop('tools', None)
    # Preserve the complete objective, acceptance criteria, constraints and custom
    # task context. Only redundant host-owned final-project fields are deferred.
    for name in ('required_files', 'fixed_file_assignments'):
        result['task']['context'].pop(name, None)
    result['validation_requirements'] = []  # Same contract is in task; workers do not submit final reviews.
    workflow = result['host_workflow']
    for name in ('project_missing_deliverables', 'manifest_template', 'repair_checklist',
                 'review_planning', 'own_review_evidence_ids', 'latest_test_execution', 'worker_contributions'):
        workflow.pop(name, None)
    compacted = 0
    for entry in result['recent_history'][:-1]:
        value = entry.get('result')
        if len(canonical(value).encode('utf-8')) <= 2000 or (isinstance(value, dict) and 'error' in value):
            continue
        summary = {'context_omitted': True, 'note': 'Older bulky result omitted; this action already executed.'}
        if entry.get('tool') == 'read_file':
            summary['retrieve'] = {'action': 'call_tool', 'arguments': {'name': 'read_file', 'arguments': {'path': entry.get('path')}}}
            summary['note'] += ' A new read returns CURRENT bytes, not this historical version.'
        elif isinstance(value, dict):
            for key in ('id', 'success', 'exit_code', 'stopped_reason', 'snapshot_sha256', 'test_selection'):
                if key in value: summary[key] = value[key]
            if 'id' in value and entry.get('action') == 'publish_artifact':
                summary['retrieve'] = {'action': 'read_workspace', 'arguments': {'query': value['id']}}
            for key in ('stderr', 'stdout'):
                if isinstance(value.get(key), str): summary[key + '_tail'] = value[key][-1000:]
        entry['result'] = summary
        compacted += 1
    profile = {'name': 'worker_focused_v1', 'original_bytes': len(canonical(context).encode('utf-8')),
               'projected_bytes': len(canonical(result).encode('utf-8')),
               'omitted_artifacts': len(context['artifact_index']) - len(result['artifact_index']),
               'compacted_history_results': compacted,
               'read_context_sections': list(CONTEXT_SECTIONS),
               'note': 'Byte counts exclude this profile and provider instructions; not billed tokens. '
                       'Use read_context(sections=[...]) for broader authorized metadata; query_agents for full agent summaries. '
                       'Task requirements, assignment, messages, snapshot and latest result are unchanged.'}
    result['context_profile'] = profile
    return result
