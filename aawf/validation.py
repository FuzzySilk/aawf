"""Host-owned requirement identity and evidence provenance; not an LLM truth oracle."""
import hashlib
import re
from .store import canonical
from .tools import PolicyDenied
from .dependencies import execution_matches


def requirements(task):
    if task.validation_version == 0:
        return []
    from .research import questions, question_requirements
    return ([{'id': 'objective', 'text': task.objective}]
            + [{'id': f'acceptance_{i+1}', 'text': value} for i, value in enumerate(task.acceptance_criteria)]
            + [{'id': f'constraint_{i+1}', 'text': value} for i, value in enumerate(task.constraints)]
            + questions(task) + question_requirements(task)
            + ([{'id': 'delivery_claims', 'text': 'Read the README and the proposed final program summary. '
                 'Identify their user-facing behavior claims and independently exercise the behavior on '
                 'this snapshot. Explain agreement or discrepancies and cite your own successful run_check '
                 'event for a passing verdict.'}] if task.context.get('reviewed_program_summary') else []))


def contract_hash(task):
    return hashlib.sha256(canonical(requirements(task)).encode('utf-8')).hexdigest()


def check_target_quotes(target, quotes, status, criterion_id):
    """Only the reviewed content is eligible, never titles, sources or reviewer notes."""
    if (not isinstance(quotes, list) or len(quotes) > 8 or
            any(not isinstance(q, str) or not q.strip() or len(q) > 1000 for q in quotes)
            or len(set(quotes)) != len(quotes) or (status == 'passed' and not quotes)):
        raise PolicyDenied(f'{criterion_id}: provide target_quotes as up to eight distinct exact excerpts '
                           'from the assigned content. A pass requires at least one. Mark missing support failed or unverified.')
    for index, quote in enumerate(quotes, 1):
        if quote not in target:
            raise PolicyDenied(f'{criterion_id}: target_quotes item {index} is absent from the reviewed content. '
                               'Correct the quote or withhold credit. Do not quote the source packet, '
                               'prior drafts or reviewer notes. Resubmit this report.')


def requires_quotes(task, target):
    return bool(task.evidence_packets) and isinstance(target, str) and task.validation_version != 0


def check_packet_references(controller, artifact):
    """Check full AAWF source IDs against the author's assigned and delivered packets."""
    if not requires_quotes(controller.task, artifact['content']):
        return
    refs = set(re.findall(r'(?<![\w-])source-[0-9]+-[A-Za-z0-9_-]+', artifact['content']))
    if not refs:
        return
    from .peer_messages import packet
    author = controller.agents[artifact['author']]
    own = packet(controller, author)
    allowed = {own['id']} if own else set()
    delivered = {m for e in controller.store.events(controller.id)
                 if e['agent_id'] == author.id and e['event_type'] == 'MESSAGES_DELIVERED'
                 for m in e['payload']['ids']}
    for message in controller.store.records(controller.id, 'message'):
        if message['to'] == author.id and message['id'] in delivered:
            allowed.update(s['id'] for s in message.get('host_evidence', []))
    seen = {ref for event in controller.store.events(controller.id)
            if event['agent_id'] == author.id and event['event_type'] in ('ARTIFACTS_READ', 'OVERVIEW_EVIDENCE_DELIVERED')
            for ref in event['payload']['artifact_ids']}
    for item in controller.store.records(controller.id, 'artifact'):
        if item['id'] in seen and item.get('host_evidence'):
            original = packet(controller, controller.agents[item['author']])
            if original and item['host_evidence'] == [original]:
                allowed.add(original['id'])
    if refs - allowed:
        raise PolicyDenied('Unrecognized or undelivered source reference. Correct the candidate using '
                           'only full IDs of assigned or delivered host evidence before requesting review.')


def validate_checks(controller, agent, verdict, checks, report_evidence):
    expected = requirements(controller.task)
    if not expected:
        return []
    checks = [] if checks is None else checks
    if not isinstance(checks, list) or len(checks) > len(expected):
        raise ValueError('criterion_checks must be a list with one entry per host requirement')
    criteria = {row['id']: row for row in expected}
    artifacts = {a['id']: a for a in controller.store.records(controller.id, 'artifact')}
    events = {e['event_id']: e for e in controller.store.events(controller.id)}
    target = controller._artifact(agent.verification_target).get('content')
    digest = target.get('source_snapshot_sha256') if isinstance(target, dict) else None
    rows = {}
    keys = {'criterion_id', 'status', 'method', 'rationale', 'evidence', 'tool_event_ids'}
    strict = requires_quotes(controller.task, target)
    for row in checks:
        if not isinstance(row, dict) or set(row) not in (keys, keys | {'target_quotes'}):
            raise ValueError('Each criterion check needs criterion_id, status, method, rationale, evidence and tool_event_ids')
        id_ = row['criterion_id']
        if not isinstance(id_, str) or id_ not in criteria or id_ in rows:
            raise ValueError('Criterion IDs must match host requirements exactly, without duplicates')
        status, method = row['status'], row['method']
        if status not in ('passed', 'failed', 'unverified') or method not in ('inspection', 'execution', 'not_checked'):
            raise ValueError('Use passed/failed/unverified and inspection/execution/not_checked')
        if strict or 'target_quotes' in row:
            if not isinstance(target, str):
                raise PolicyDenied('Target quotes require a text artifact')
            check_target_quotes(target, row.get('target_quotes'), status, id_)
        if not isinstance(row['rationale'], str) or not row['rationale'].strip() or len(row['rationale']) > 4000:
            raise ValueError('Every criterion needs a specific rationale of 1 to 4000 characters')
        for key in ('evidence', 'tool_event_ids'):
            values = row[key]
            if (not isinstance(values, list) or len(values) > 100 or any(not isinstance(v, str) for v in values)
                    or len(values) != len(set(values))):
                raise ValueError(f'{key} must be a list of unique reference IDs')
        if status != 'unverified' and (not row['evidence'] or method == 'not_checked'):
            raise PolicyDenied('Passed/failed criteria need independent evidence and a checking method')
        if any(ref not in report_evidence or artifacts.get(ref, {}).get('author') != agent.id for ref in row['evidence']):
            raise PolicyDenied('Each criterion must cite this verifier\'s own published evidence included in the report')
        if method == 'execution':
            if not row['tool_event_ids']:
                raise PolicyDenied('Execution claims need recorded tool_event_ids from your own checks')
            for ref in row['tool_event_ids']:
                event = events.get(ref, {})
                payload = event.get('payload', {})
                result = payload.get('result')
                if (event.get('event_type') != 'TOOL_COMPLETED' or event.get('agent_id') != agent.id
                        or payload.get('tool') not in {'run_tests', 'run_check', 'run_python'}
                        or not isinstance(result, dict) or type(result.get('success')) is not bool):
                    raise PolicyDenied('Execution evidence must reference your recorded sandbox execution')
                if digest and result.get('snapshot_sha256') != digest:
                    raise PolicyDenied('Execution evidence belongs to a different source snapshot')
                if not execution_matches(controller.task, result):
                    raise PolicyDenied('Execution evidence belongs to a different Python environment')
                if status == 'passed' and result['success'] is not True:
                    raise PolicyDenied('A failed execution cannot support a passed criterion')
        elif row['tool_event_ids']:
            raise ValueError('Only execution checks may cite tool_event_ids')
        if id_ == 'delivery_claims' and status == 'passed' and not any(
                events[ref]['payload']['tool'] == 'run_check' for ref in row['tool_event_ids']):
            raise PolicyDenied('Delivery claims require your own current-source run_check evidence')
        rows[id_] = {**row, 'criterion': criteria[id_]['text']}
    missing = [r['id'] for r in expected if r['id'] not in rows]
    if verdict == 'passed' and (missing or any(r['status'] != 'passed' for r in rows.values())):
        raise PolicyDenied('Every required criterion must pass with evidence. Missing, failed or unverified: '
                           + ', '.join(missing + [k for k, r in rows.items() if r['status'] != 'passed']))
    # Failed/unresolved reviewers may stop early without hiding unchecked criteria.
    for id_ in missing:
        rows[id_] = {'criterion_id': id_, 'criterion': criteria[id_]['text'], 'status': 'unverified',
                     'method': 'not_checked', 'rationale': 'No criterion assessment was submitted.',
                     'evidence': [], 'tool_event_ids': []}
    if verdict == 'failed' and not any(row['status'] == 'failed' for row in rows.values()):
        raise PolicyDenied('A failed verdict needs at least one failed criterion with evidence. A rejected report payload is not a source defect: correct and resubmit it. Use unresolved with an unverified criterion if a required check cannot be completed.')
    if verdict == 'unresolved' and not any(row['status'] == 'unverified' for row in rows.values()):
        raise PolicyDenied('An unresolved verdict needs an unverified criterion. If all checks pass, finish any host-required executions and submit passed; if a criterion fails, report failed.')
    return [rows[r['id']] for r in expected]


def report_covers_contract(task, report, target=None):
    if task.validation_version == 0:
        return True
    expected = requirements(task)
    checks = report.get('criterion_checks', [])
    if requires_quotes(task, target) or any('target_quotes' in r for r in checks):
        if not isinstance(target, str):
            return False
        try:
            for row in checks:
                if not requires_quotes(task, target) and 'target_quotes' not in row:
                    continue
                check_target_quotes(target, row.get('target_quotes'), 'passed', row.get('criterion_id'))
        except PolicyDenied:
            return False
    return (report.get('validation_contract_sha256') == contract_hash(task)
            and len(checks) == len(expected)
            and [r.get('criterion_id') for r in checks] == [r['id'] for r in expected]
            and all(r.get('status') == 'passed' for r in checks))
