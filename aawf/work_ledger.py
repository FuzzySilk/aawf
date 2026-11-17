"""V7 host-owned progress projection. Facts and guidance, never new authority.

Cards are rebuildable from canonical events and agent records. Each changed card
and its audit event commit together. No model-written state or periodic LLM polls.
"""
import copy
import hashlib

from .organization import OrganizationV7
from .store import canonical


STOPPED = {'blocked', 'failed', 'cancelled', 'paused', 'budget_exhausted'}
NOTICE = ('Host-observed accounting, not a quality verdict. Activity and new evidence do not prove useful '
          'reasoning. Suggested next steps grant no permissions and do not restart agents or extend budgets.')


def project(agents, events, expected_workers):
    """Pure projection, shared by live updates and read-only checkpoint validation."""
    activity, evidence_change, waits, artifacts, checks, attempts, denials = {}, {}, {}, {}, {}, {}, {}
    corrections = {}
    for e in events:
        kind, owner, p = e['event_type'], e.get('agent_id'), e['payload']
        if kind == 'WORK_ITEM_UPDATED':
            continue
        if kind == 'TASK_RESUMED':
            waits.clear()
        if not owner:
            continue
        activity[owner] = {'event_id': e['event_id'], 'kind': kind, 'timestamp': e['timestamp']}
        if kind in ('ARTIFACT_CREATED', 'CANDIDATE_CHECK_COMPLETED', 'EXPLORATION_ATTEMPT_COMPLETED'):
            evidence_change[owner] = activity[owner]
        if kind == 'WAIT_STARTED':
            waits[owner] = p.get('agent_ids', [])
        if kind in ('WAIT_RESUMED', 'WAIT_CYCLE_PREVENTED') or kind.startswith('AGENT_') or kind == 'BUDGET_EXHAUSTED':
            waits.pop(owner, None)
        if kind == 'ARTIFACT_CREATED':
            a = p['record']
            artifacts.setdefault(owner, []).append({'id': a['id'], 'type': a['type'],
                'sha256': hashlib.sha256(canonical(a).encode()).hexdigest()})
        if kind == 'CANDIDATE_CHECK_COMPLETED':
            r = p['record']
            checks.setdefault(owner, []).append({k: r[k] for k in
                ('id', 'artifact_id', 'artifact_sha256', 'passed')} | {'violation_count': len(r['violations'])})
        if kind == 'CANDIDATE_CHECK_STARTED' and 'correction' in p:
            r = p['correction']
            corrections[owner] = {'used': r['attempt'], 'limit': r['limit'],
                'remaining': max(0, r['limit'] - r['attempt']), 'last_source_check_id': r['source_check_id']}
        if kind == 'EXPLORATION_ATTEMPT_COMPLETED':
            attempts[owner] = {k: p[k] for k in ('outcome', 'report_id', 'report_sha256', 'investigation_accounted', 'solution_accepted')}
        if kind == 'POLICY_BLOCKED':
            category = p.get('diagnosis', {}).get('category')
            denials[owner] = {'event_id': e['event_id'], 'category': category or 'policy_or_readiness'}
    by_id = {a['id']: a for a in agents}
    workers = [a for a in agents if a['role'] == 'worker']
    missing_workers = max(0, expected_workers - len(workers))
    result = []
    for agent in agents:
        if agent['role'] not in ('lead', 'worker'):
            continue  # Reviewers retain isolated evidence and verdicts, not coordination cards.
        owner, status = agent['id'], agent['status']
        own_artifacts, own_checks = artifacts.get(owner, []), checks.get(owner, [])
        accounted = owner in attempts and status == 'completed'
        targets = waits.get(owner, []) if status in ('pending', 'running') else []
        required = [a['id'] for a in workers if a['id'] not in attempts or a['status'] != 'completed'] if agent['role'] == 'lead' else []
        dependencies = [{'agent_id': ref, 'display_name': by_id[ref].get('display_name', ref),
                         'status': by_id[ref]['status'], 'relation': 'required_investigation' if ref in required else 'active_wait'}
                        for ref in dict.fromkeys([*required, *targets]) if ref in by_id]
        unavailable = any(d['status'] in STOPPED for d in dependencies)
        state = ('accounted' if accounted else 'completed' if status == 'completed' and agent['role'] == 'lead' else
                 'paused' if status in ('paused', 'budget_exhausted') else
                 'needs_attention' if status in STOPPED or status == 'completed' or unavailable else
                 'waiting' if targets else 'pending' if status == 'pending' else 'working')
        if state == 'accounted':
            instruction = 'Investigation recorded. Its claims are not approved; the lead inspects and synthesizes it. This attempt will not automatically restart.'
        elif state == 'completed':
            instruction = 'Host completion recorded. Consult the final result and exact-artifact verification records.'
        elif state in ('paused', 'needs_attention'):
            instruction = 'Inspect the recorded stop or dependency status. Waiting alone cannot finish stopped work. Preserve evidence; host continuation is required to resume stopped agents. Do not spawn replacements or raise limits.'
        elif targets:
            instruction = 'An event-driven wait is registered. Message arrival or solver publication is not a final verdict; inspect the wake reason and exact review status.'
        elif agent['role'] == 'worker':
            instruction = 'Investigate your assigned approach, inspect your evidence and checks, and submit one investigation report. An honest non-candidate outcome can account for this attempt; it does not satisfy the final objective.'
        elif required or missing_workers:
            instruction = 'Required investigations are still outstanding. Continue useful work or wait for active workers; do not claim final completion yet.'
        else:
            instruction = 'Inspect all accounted reports and actual evidence. Publish a separate synthesis covering every report, pass its checks and obtain required independent verification.'
        result.append({'id': 'work_' + owner, 'schema_version': 1, 'owner_id': owner,
            'display_name': agent.get('display_name', owner), 'role': agent['role'],
            'assignment': copy.deepcopy(agent.get('snapshot', {}).get('exploration', {})) if agent['role'] == 'worker' else {'kind': 'final_synthesis'},
            'objective_ref': 'task.objective', 'agent_status': status, 'state': state,
            'dependencies': dependencies,
            'obligations': ([{'name': 'account_for_investigation', 'satisfied': accounted}]
                if agent['role'] == 'worker' else [{'name': 'collect_investigations', 'satisfied': not missing_workers and not required},
                                                 {'name': 'final_host_acceptance', 'satisfied': status == 'completed'}]),
            'submission': attempts.get(owner), 'recent_artifacts': own_artifacts[-5:],
            'artifact_count': len(own_artifacts), 'recent_checks': own_checks[-3:], 'check_count': len(own_checks),
            'last_activity': activity.get(owner), 'last_evidence_change': evidence_change.get(owner),
            'last_denial': denials.get(owner), 'next_step': instruction})
        if owner in corrections:
            result[-1]['correction'] = corrections[owner]
    return result


class WorkLedger:
    def __init__(self, controller):
        self.c = controller
        self.enabled = isinstance(controller.task.organization, OrganizationV7)

    def sync(self):
        if not self.enabled:
            return
        from dataclasses import asdict
        old = {r['id']: r for r in self.c.store.records(self.c.id, 'work_item')}
        for card in project([asdict(a) for a in self.c.agents.values()], self.c.store.events(self.c.id), self.c.task.organization.workers):
            previous = old.get(card['id'], {})
            if card == {k: v for k, v in previous.items() if k != 'revision'}:
                continue
            self.c.store.put(self.c.id, 'work_item', {**card, 'revision': previous.get('revision', 0) + 1},
                             'WORK_ITEM_UPDATED', card['owner_id'])

    def context(self, agent):
        if not self.enabled or agent.role == 'verifier' or not self.c.task.features.agent_visibility:
            return {}
        rows = self.c.store.records(self.c.id, 'work_item')
        visible = {r['id'] for r in self.c._visible_agents(agent)}
        selected = []
        for row in rows:
            if row['owner_id'] != agent.id and (agent.role != 'lead' or row['owner_id'] not in visible):
                continue
            # Isolated leads may collect finished outputs, never draft counts,
            # failed-check details, wait targets or partial report metadata.
            if (self.c.communication.config.communication == 'isolated' and row['owner_id'] != agent.id
                    and row['agent_status'] != 'completed'):
                row = {k: row[k] for k in ('id', 'owner_id', 'display_name', 'agent_status')}
            else:
                row = copy.deepcopy(row)
                row['dependencies'] = [d for d in row['dependencies'] if d['agent_id'] in visible]
            selected.append(row)
        return {'version': 1, 'notice': NOTICE, 'items': selected[:8], 'omitted_items': max(0, len(selected) - 8)}

    def restore_check(self):
        if not self.enabled:
            return
        # Compare with persisted pre-resume agents, not pending statuses prepared
        # by restore_controller. Never mutate records during dashboard preflight.
        expected = {r['id']: r for r in project(self.c.store.records(self.c.id, 'agent'), self.c.store.events(self.c.id), self.c.task.organization.workers)}
        actual = self.c.store.records(self.c.id, 'work_item')
        if (len(actual) != len(expected) or any(type(r.get('revision')) is not int or r['revision'] < 1
                or {k: v for k, v in r.items() if k != 'revision'} != expected.get(r['id']) for r in actual)):
            raise ValueError('Saved work ledger is inconsistent with canonical events; continuation cannot silently repair it')


def report_rows(events):
    cards = {}
    for e in events:
        if e['event_type'] == 'WORK_ITEM_UPDATED':
            row = e['payload']['record']; cards[row['id']] = row
    if not cards:
        return []
    rows = ['## Host work ledger', NOTICE]
    for card in cards.values():
        rows += [f"**{card['display_name']}** — {card['state'].replace('_', ' ')} (revision {card['revision']})",
                 card['next_step'], f"Saved artifacts: {card['artifact_count']}; recorded checks: {card['check_count']}."]
        if card['submission']:
            rows.append('Accounted outcome: ' + card['submission']['outcome'] + '; not solution approval.')
        if card.get('correction'):
            r = card['correction']
            rows.append(f"Correction checks used: {r['used']} of {r['limit']}; {r['remaining']} remaining. This is an allowance, not a success count.")
        for dependency in card['dependencies']:
            rows.append('- ' + dependency['display_name'] + ': ' + dependency['status'] + ' (' + dependency['relation'].replace('_', ' ') + ')')
    return rows
