"""Host-recorded collaboration observations, not semantic or causal scores.

Pure projection of one task's saved records. Never executes checkers, changes an
acceptance contract, inspects private reasoning, or upgrades historical metrics.
"""
from .identity import agent_names
from .store import canonical


LIMITATIONS = (
    'Explicit artifact reads only: context snapshots, summaries and unrecorded historical reads are not covered. '
    'Read order does not establish why an agent read something. Citations do not establish agreement or confirmation. '
    'Changed candidate content does not establish a correct revision or peer-caused improvement. '
    'Checks, final retention and independent acceptance are reported separately; causal benefit is not established.'
)


def observations(data):
    events = data.get('events', [])
    agents = data.get('agents', [])
    workers = {a['id'] for a in agents if a.get('role') == 'worker'}
    names = agent_names(agents)
    # Publication events establish order; index entries alone do not prove a read.
    publications = {}
    messages, delivered, checks, reads = {}, {}, {}, []
    read_event_kinds = set()
    candidate_type = None
    for index, event in enumerate(events):
        kind, payload = event.get('event_type'), event.get('payload', {})
        record = payload.get('record', {})
        if kind in ('TASK_STARTED', 'TASK_RESUMED'):
            task = payload.get('task', payload)
            candidate_type = (task.get('context', {}).get('candidate_contract') or {}).get('deliverable_type') or candidate_type
        elif kind == 'ARTIFACT_CREATED' and record.get('id'):
            publications.setdefault(record['id'], (index, record, event.get('event_id')))
        elif kind == 'MESSAGE_SENT' and record.get('from') in workers and record.get('to') in workers:
            if record['from'] != record['to'] and record.get('id'):
                messages.setdefault(record['id'], (index, record))
        elif kind == 'MESSAGES_DELIVERED':
            for message_id in payload.get('ids', []):
                message = messages.get(message_id)
                if message and message[1]['to'] == event.get('agent_id'):
                    delivered.setdefault(message_id, (index, event.get('event_id')))
        elif kind == 'CANDIDATE_CHECK_COMPLETED' and record.get('artifact_id'):
            checks.setdefault(record['artifact_id'], []).append((index, record))
        elif kind in ('ARTIFACTS_READ', 'PEER_EVIDENCE_READ'):
            read_event_kinds.add(kind)
            if event.get('agent_id') in workers:
                reads.append((index, event.get('agent_id'), payload.get('artifact_ids', []), event.get('event_id')))

    result = (data.get('results') or [{}])[-1]
    completed = result.get('status') == 'completed'
    final_ids = result.get('evidence', []) if completed else []
    retained, pending = set(), list(final_ids)
    while pending:
        ref = pending.pop()
        if ref not in retained:
            retained.add(ref)
            if ref in publications: pending.extend(publications[ref][1].get('evidence', []))

    def check_status(ref, before=None):
        rows = [r for i, r in checks.get(ref, []) if (before is None or i < before)
                and ref in publications and r.get('author') == publications[ref][1].get('author')]
        if not rows: return 'not_recorded'
        return 'passed' if rows[-1].get('passed') is True else 'failed'

    rows, seen = [], set()
    for read_index, reader, refs, read_id in reads:
        for ref in refs:
            entry = publications.get(ref)
            if not entry or entry[0] >= read_index: continue
            author = entry[1].get('author')
            if author not in workers or author == reader or (reader, ref) in seen: continue
            seen.add((reader, ref))  # First recorded read per worker/artifact, not per duplicate event.
            relevant = [(mid, value) for mid, value in messages.items()
                        if value[1]['to'] == reader and ref in value[1].get('artifact_refs', [])
                        and value[0] > entry[0]]
            prior_delivery = [mid for mid, value in relevant if mid in delivered and delivered[mid][0] < read_index]
            prior_candidates = [(i, a) for i, a, _ in publications.values()
                                if a.get('author') == reader and a.get('type') == candidate_type and i < read_index]
            following = [(i, a) for i, a, _ in publications.values()
                         if a.get('author') == reader and i > read_index and ref in a.get('evidence', [])]
            reports = [a['id'] for _, a in following if a.get('type') == 'investigation_report']
            candidates = []
            for index, artifact in following:
                if not candidate_type or artifact.get('type') != candidate_type: continue
                before = max(prior_candidates, key=lambda row: row[0])[1] if prior_candidates else None
                relation = ('first_candidate_after_read' if before is None else
                            'unchanged_candidate_content' if canonical(before.get('content')) == canonical(artifact.get('content'))
                            else 'changed_candidate_content')
                candidates.append({'artifact_id': artifact['id'], 'prior_candidate_id': before['id'] if before else None,
                    'comparison': relation, 'check_status': check_status(artifact['id']),
                    'retained_in_completed_final': artifact['id'] in retained if completed else None})
            rows.append({'source_artifact_id': ref, 'source_author': author, 'reader': reader,
                'source_author_name': names.get(author, author), 'reader_name': names.get(reader, reader),
                'first_read_event_id': read_id,
                'read_sequence': 'after_peer_delivery' if prior_delivery else 'without_prior_peer_delivery',
                'prior_delivery_message_ids': prior_delivery,
                'related_peer_message_ids': [mid for mid, _ in relevant],
                'source_check_at_read': check_status(ref, read_index),
                'source_check_latest': check_status(ref),
                'report_citation_ids': reports, 'candidate_publications': candidates,
                'other_citation_ids': [a['id'] for _, a in following
                                       if a.get('type') not in ('investigation_report', candidate_type)],
                'report_only_citation': bool(reports) and not candidates,
                'source_retained_in_completed_final': ref in retained if completed else None,
                'report_citations_retained_in_completed_final': [ref for ref in reports if ref in retained] if completed else None})
    return {'schema_version': 1, 'scope': 'worker_peer_artifact_observations',
        'worker_count': len(workers), 'read_event_kinds': sorted(read_event_kinds),
        'peer_messages_sent': len(messages), 'peer_messages_delivered': len(delivered),
        'worker_artifact_read_pairs': len(rows),
        'reads_after_peer_delivery': sum(r['read_sequence'] == 'after_peer_delivery' for r in rows),
        'reads_without_prior_peer_delivery': sum(r['read_sequence'] == 'without_prior_peer_delivery' for r in rows),
        'report_only_citations': sum(r['report_only_citation'] for r in rows),
        'changed_candidates_after_read': len({c['artifact_id'] for r in rows for c in r['candidate_publications']
                                              if c['comparison'] == 'changed_candidate_content'}),
        'completed_final_recorded': completed, 'independent_review_passed': result.get('verified') is True,
        'causal_peer_benefit_established': False, 'observations': rows, 'limitations': LIMITATIONS}


def report_rows(data):
    value = observations(data)
    if value['worker_count'] < 2: return []
    out = ['## Collaboration observations',
        'Observed sequence, not a collaboration score. The existing experiment-specific strict metrics are unchanged.',
        f"**Peer messages:** {value['peer_messages_sent']} sent; {value['peer_messages_delivered']} recorded as delivered.",
        f"**Distinct worker/artifact reads:** {value['worker_artifact_read_pairs']}; "
        f"{value['reads_after_peer_delivery']} after a relevant peer delivery; "
        f"{value['reads_without_prior_peer_delivery']} without a preceding relevant peer delivery.",
        '**Interpretation limits:** ' + LIMITATIONS]
    if not value['observations']:
        out.append('No explicit peer-artifact reads were recorded. This is not proof of no collaboration; older runs may lack read events.')
    for row in value['observations'][:50]:
        route = ('Read after relevant peer message delivery; the triggering cause is unknown.'
                 if row['read_sequence'] == 'after_peer_delivery' else
                 'Read without prior relevant peer delivery; consistent with shared-workspace discovery. Other context exposure is not measured.')
        out += [f"### {row['reader_name']} read {row['source_author_name']}'s artifact",
                f"**Artifact:** {row['source_artifact_id']} · **First recorded read event:** {row['first_read_event_id']}", route,
                '**Source self-check at read:** ' + row['source_check_at_read'].replace('_', ' ') +
                '; latest recorded self-check: ' + row['source_check_latest'].replace('_', ' ') + '.']
        if row['report_citation_ids']:
            out.append('**Report-level citation after read:** ' + ', '.join(row['report_citation_ids']) +
                       '. Confirmation, disagreement and usefulness require inspection of those reports.')
        if row['report_only_citation']:
            out.append('**Report-only acknowledgment:** no later candidate citing this artifact was recorded. A useful confirmation need not republish an unchanged plan.')
        if row['other_citation_ids']:
            out.append('**Other publications citing this artifact after read:** ' + ', '.join(row['other_citation_ids']) + '.')
        for candidate in row['candidate_publications']:
            out.append('**Candidate after read:** ' + candidate['artifact_id'] + ' — ' + candidate['comparison'].replace('_', ' ') +
                       '; self-check: ' + candidate['check_status'].replace('_', ' ') +
                       (f"; compared with pre-read candidate {candidate['prior_candidate_id']}" if candidate['prior_candidate_id'] else '') + '.')
        retained = row['source_retained_in_completed_final']
        out.append('**Source retained in completed final:** ' + ('not applicable; no completed final' if retained is None else 'yes' if retained else 'no') + '.')
    if len(value['observations']) > 50:
        out.append(f"Showing 50 of {len(value['observations'])} observations; the collaboration JSON export retains all rows.")
    return out
