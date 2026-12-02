"""Producer repair claims, persisted separately from independent review evidence.

The first supported scope is the single shared Python program workspace. A note
proves coverage/provenance, never that the proposed repair is correct.
"""
import hashlib

from .store import canonical
from .tools import PolicyDenied
from .dependencies import execution_matches


class RepairWorkflow:
    def __init__(self, program):
        self.program = program
        self.c = program.controller

    def latest_review(self):
        artifacts = {a['id']: a for a in self.c.store.records(self.c.id, 'artifact')}
        for report in reversed(self.c.store.records(self.c.id, 'verification')):
            content = artifacts[report['artifact_id']]['content']
            if isinstance(content, dict) and 'source_snapshot_sha256' in content:
                return report
        return None

    def obligations(self):
        report = self.latest_review()
        if not report or report['verdict'] == 'passed':
            return report, []
        return report, [r for r in report.get('criterion_checks', []) if r['status'] != 'passed']

    def snapshot_record(self, artifact):
        """Host file hashes at review admission, with no source text in the record."""
        from .sandbox import source_snapshot
        _, manifest, digest = source_snapshot(self.program.workspace.root)
        records = self.c.store.records(self.c.id, 'review_source')
        if any(r['id'] == artifact['id'] for r in records):
            return
        self.c.store.put(self.c.id, 'review_source', {
            'id': artifact['id'], 'source_snapshot_sha256': digest,
            'files': {f['path']: f['sha256'] for f in manifest}}, 'REVIEW_SOURCE_CAPTURED')

    def changed_files(self, report):
        from .sandbox import source_snapshot
        baseline = next((r for r in self.c.store.records(self.c.id, 'review_source')
                         if r['id'] == report['artifact_id']), None) if report else None
        if baseline is None:
            return None  # Historical reviews have no trustworthy per-file baseline.
        _, manifest, _ = source_snapshot(self.program.workspace.root)
        current = {f['path']: f['sha256'] for f in manifest}
        return sorted(p for p in current.keys() | baseline['files'].keys()
                      if current.get(p) != baseline['files'].get(p))

    def context(self):
        report, rows = self.obligations()
        files, digest, _ = self.program.state()
        notes = self.c.store.records(self.c.id, 'repair')
        candidates = [a['id'] for a in self.c.store.records(self.c.id, 'artifact')
                      if a['author'] == self.c.root_id and isinstance(a['content'], dict)
                      and a['content'].get('source_snapshot_sha256') == digest
                      and isinstance(a['content'].get('filenames'), list)
                      and all(isinstance(p, str) for p in a['content']['filenames'])
                      and sorted(a['content']['filenames']) == sorted(files)]
        eligible, executions = self.references(report, digest) if rows else ([], [])
        covered = {n['criterion_id'] for n in notes if candidates and n['artifact_id'] == candidates[-1]
                   and report and n['verification_id'] == report['id'] and n['source_snapshot_sha256'] == digest}
        if not candidates:
            next_step = 'Publish the current manifest using host_workflow.manifest_template. Keep its returned ID.'
        elif not eligible:
            next_step = ('Publish a NEW artifact with type=repair_evidence, evidence=[], and content describing '
                         'the actual changes/checks for EVERY outstanding criterion. This is producer evidence, '
                         'not another program manifest. Artifact evidence takes artifact IDs, NEVER event IDs.')
        elif any(row['criterion_id'] not in covered for row in rows):
            next_step = ('Call record_repairs now using record_repairs_template. Fill change_summary/files '
                         'with actual changes, evidence with relevant producer_evidence IDs, and tool_event_ids '
                         'with relevant successful_producer_checks IDs (or [] for inspection-only claims). '
                         'Do not republish the manifest, rerun unchanged tests, or request review before recording notes.')
        else:
            next_step = 'Request verification of current_candidate_id. Repair claims still require fresh independent review.'
        return {
            'verification_id': report['id'] if rows else None,
            'rejected_artifact_id': report['artifact_id'] if rows else None,
            'changed_files': self.changed_files(report) if rows else [],
            'current_candidate_id': candidates[-1] if candidates else None,
            'producer_evidence': eligible, 'successful_producer_checks': executions,
            'next_step': next_step if rows else None,
            'items': [{**row, 'repair_notes': [n for n in notes if n['verification_id'] == report['id']
                       and n['criterion_id'] == row['criterion_id'] and n['source_snapshot_sha256'] == digest
                       and candidates and n['artifact_id'] == candidates[-1]]}
                      for row in rows],
            'record_repairs_template': {'artifact_id': candidates[-1] if candidates else 'Publish a current manifest first',
                'verification_id': report['id'], 'repairs': [
                    {'criterion_id': row['criterion_id'], 'change_summary': '', 'files': [],
                     'evidence': [], 'tool_event_ids': []} for row in rows if row['criterion_id'] not in covered]} if rows else None,
            'instruction': 'Address EVERY failed/unverified item, including tests and documentation. '
                           'Publish the current manifest and producer evidence, then record_repairs for its ID. '
                           'Fill the template with concrete changes and actual returned evidence/event IDs. '
                           'files means changes SINCE this rejected candidate, not earlier repairs. '
                           'Choose from changed_files; use [] for checks/explanations with no file changes. '
                           'Notes are claims awaiting fresh independent review, never a passing verdict.'}

    def references(self, report, digest):
        """Supply the exact eligible IDs instead of making the model infer their type."""
        events = self.c.store.events(self.c.id)
        cutoff = next(i for i, e in enumerate(events) if e['payload'].get('kind') == 'verification'
                      and e['payload']['record']['id'] == report['id'])
        evidence, checks = [], []
        for event in events[cutoff + 1:]:
            author = self.c.agents.get(event.get('agent_id'))
            if not author or author.role == 'verifier':
                continue
            payload = event['payload']
            if event['event_type'] == 'ARTIFACT_CREATED':
                artifact = payload['record']
                content = artifact['content']
                if not (isinstance(content, dict) and 'source_snapshot_sha256' in content and 'filenames' in content):
                    evidence.append({'id': artifact['id'], 'title': artifact['title']})
            elif event['event_type'] == 'TOOL_COMPLETED':
                result = payload.get('result')
                if (payload.get('tool') in {'run_tests', 'run_check', 'run_python'}
                        and isinstance(result, dict) and result.get('success') is True
                        and execution_matches(self.c.task, result)
                        and result.get('snapshot_sha256') == digest):
                    checks.append({'event_id': event['event_id'], 'tool': payload['tool']})
        return evidence, checks

    def planning(self, agent):
        slots = max(0, self.c.task.budget.max_agents - len(self.c.agents))
        tokens, cost = self.c.ledger.remaining(agent.id)
        reviews = [self.c.ledger.totals(a.id) for a in self.c.agents.values()
                   if a.role == 'verifier' and a.status == 'completed']
        observed_tokens = max((r['total_tokens'] for r in reviews), default=None)
        observed_cost = max((r['external_cost'] for r in reviews), default=None)
        required = self.c.task.require_verification
        reserve = min(slots, 2) if required else 0
        plan = {'remaining_lifetime_slots': slots, 'suggested_review_slots': reserve,
                'suggested_new_worker_slots': max(0, slots - reserve),
                'observed_review_tokens': observed_tokens, 'observed_review_cost': observed_cost,
                'tokens_after_one_observed_review': None if observed_tokens is None else tokens - observed_tokens,
                'cost_after_one_observed_review': None if observed_cost is None else cost - observed_cost,
                'guidance': 'Keep room for a review and a possible revision/re-review. The last free slot is '
                            'protected from worker spawns when verification is required. Work directly or use '
                            'active workers when slots are tight. Observed review costs are planning hints, '
                            'not guarantees or reserved funds. No history means review cost is unknown. '
                            'Stop or pause for increased limits if remaining resources cannot finish the work.'}
        if self.c.admission.config:
            used = self.c.admission.counts()
            remaining = {role: max(0, cap - used[role]) for role, cap in self.c.admission.caps().items()}
            plan.update(remaining_role_slots=remaining,
                        suggested_review_slots=min(slots, remaining['verifier'], 2) if required else 0,
                        suggested_new_worker_slots=min(slots, remaining['worker']) if self.c.task.features.mode == 'adaptive' else 0,
                        guidance='Version 2 role pools reserve lifetime capacity separately; they cannot be borrowed or recycled. '
                                 'Use existing workers or work directly when worker capacity is exhausted. '
                                 'Review cost estimates do not reserve money or guarantee completion. '
                                 'Budget continuation preserves these role limits; changing the organization requires a new run.')
        return plan

    def record(self, agent, artifact_id, verification_id, repairs):
        if agent.id != self.c.root_id or agent.role == 'verifier':
            raise PolicyDenied('Only the lead can record the integrated program repair checklist')
        report, obligations = self.obligations()
        if not obligations or report['id'] != verification_id:
            raise PolicyDenied('Use the current repair_checklist.verification_id; this review is stale or has no open items')
        artifact = self.c._artifact(artifact_id)
        if artifact['author'] != agent.id:
            raise PolicyDenied('Record repairs against your own final program manifest')
        check = self.program.prerequisites([artifact])
        if check is not True:
            raise PolicyDenied(check)
        expected = {r['criterion_id']: r for r in obligations}
        if not isinstance(repairs, list) or not repairs or len(repairs) > len(expected):
            raise ValueError('repairs must be a nonempty list of outstanding criterion notes')
        digest = artifact['content']['source_snapshot_sha256']
        evidence, executions = self.references(report, digest)
        evidence_ids = {r['id'] for r in evidence}
        execution_ids = {r['event_id'] for r in executions}
        changed = self.changed_files(report)
        seen, pending = set(), []
        for row in repairs:
            if not isinstance(row, dict) or set(row) != {'criterion_id', 'change_summary', 'files', 'evidence', 'tool_event_ids'}:
                raise ValueError('Each repair needs criterion_id, change_summary, files, evidence and tool_event_ids')
            criterion = row['criterion_id']
            if not isinstance(criterion, str) or criterion not in expected or criterion in seen:
                raise ValueError('Repair criterion IDs must be outstanding host IDs without duplicates')
            seen.add(criterion)
            if not isinstance(row['change_summary'], str) or not 1 <= len(row['change_summary'].strip()) <= 4000:
                raise ValueError('Describe the actual change or newly performed check in 1 to 4000 characters')
            for key in ('files', 'evidence', 'tool_event_ids'):
                values = row[key]
                if (not isinstance(values, list) or len(values) > 200
                        or any(not isinstance(v, str) for v in values) or len(set(values)) != len(values)):
                    raise ValueError(f'{key} must be a list of unique strings')
            if changed is not None and not set(row['files']).issubset(changed):
                raise PolicyDenied('Claimed changed files must actually differ from the rejected source. '
                                   'Choose relevant repair_checklist.changed_files entries, measured since the latest '
                                   'rejected candidate, not earlier repairs. Use files=[] for new checks or explanations '
                                   'without file changes; describe them honestly and supply producer evidence.')
            if not row['evidence']:
                raise PolicyDenied('Every repair needs producer evidence published after the rejected review')
            for ref in row['evidence']:
                item = self.c._artifact(ref)
                author = self.c.agents[item['author']]
                if ref not in evidence_ids or ref == artifact_id or author.role == 'verifier':
                    raise PolicyDenied('Use new producer evidence, not the manifest or reviewer conclusions. '
                                       'Choose relevant repair_checklist.producer_evidence IDs; if empty, publish '
                                       'repair_evidence with your changes/checks as content and evidence=[] first.')
            for ref in row['tool_event_ids']:
                if ref not in execution_ids:
                    raise PolicyDenied('Repair execution references need successful producer checks on current source after the review. '
                                       'Use relevant repair_checklist.successful_producer_checks event_id values, '
                                       'not artifact IDs. Inspection-only notes may use [].')
            key = hashlib.sha256(canonical([artifact_id, verification_id, criterion]).encode()).hexdigest()[:24]
            pending.append({'id': 'repair_' + key, 'author': agent.id, 'artifact_id': artifact_id,
                            'verification_id': verification_id, 'source_snapshot_sha256': digest,
                            'criterion': expected[criterion]['criterion'], **row,
                            'status': 'claimed_addressed_not_verified'})
        # Validate the whole submission before writing any notes.
        existing = {n['id']:n for n in self.c.store.records(self.c.id, 'repair')}
        changed_notes = [note for note in pending if existing.get(note['id']) != note]
        if changed_notes:
            self.c.store.put_many(self.c.id, 'repair', changed_notes, 'REPAIR_RECORDED', agent.id)
        return {'recorded': [n['criterion_id'] for n in pending],
                'next_step': self.gate(artifact), 'status': 'claims_only_pending_independent_review'}

    def gate(self, artifact):
        report, rows = self.obligations()
        if not rows:
            return True
        notes = {n['criterion_id'] for n in self.c.store.records(self.c.id, 'repair')
                 if n['artifact_id'] == artifact['id'] and n['verification_id'] == report['id']
                 and n['source_snapshot_sha256'] == artifact['content']['source_snapshot_sha256']}
        missing = [r['criterion_id'] for r in rows if r['criterion_id'] not in notes]
        if missing:
            return ('Before spending another verifier slot, address all failed/unverified requirements and '
                    'record_repairs for this manifest. Missing repair notes: ' + ', '.join(missing))
        return True
