"""V8 lead decisions and bounded local follow-ups, not worker restart authority."""
import hashlib

from .diagnostics import CompletionDenied
from .organization import OrganizationV8
from .store import canonical


DECISION = 'recovery_decision'
RESULT = 'recovery_result'
TYPES = {DECISION, RESULT}
STOPPED = {'blocked', 'failed', 'cancelled', 'paused', 'budget_exhausted'}
DECISION_FIELDS = {'worker_id', 'state_token', 'choice', 'reason', 'change', 'expected_result', 'max_actions'}
RESULT_FIELDS = {'decision_id', 'outcome', 'summary'}


class LeadRecovery:
    def __init__(self, controller):
        self.c = controller
        self.config = controller.task.organization if isinstance(controller.task.organization, OrganizationV8) else None

    def deny(self, message):
        raise CompletionDenied('lead_recovery_denied', message)

    def source(self, worker_id, events=None):
        events = self.c.store.events(self.c.id) if events is None else events
        states = [e for e in events if e['payload'].get('kind') == 'agent'
                  and e['payload']['record']['id'] == worker_id]
        if not states or states[-1]['payload']['record']['role'] != 'worker':
            self.deny('Recovery requires an existing worker, not a lead or verifier.')
        e = states[-1]; a = e['payload']['record']
        reports = [r['payload'] for r in events if r['event_type'] == 'EXPLORATION_ATTEMPT_COMPLETED'
                   and r['agent_id'] == worker_id]
        report = reports[-1] if reports and a['status'] == 'completed' else None
        if a['status'] not in STOPPED and not report:
            self.deny('Recovery is for stopped workers or accounted investigations. Let active workers finish their current assignment.')
        facts = {'worker_id': worker_id, 'status': a['status'], 'state_event_id': e['event_id'],
                 'report_id': report['report_id'] if report else None,
                 'report_sha256': report['report_sha256'] if report else None,
                 'outcome': report['outcome'] if report else None}
        return {**facts, 'state_token': hashlib.sha256(canonical(facts).encode()).hexdigest(),
                'choices': ['reuse_evidence', 'lead_followup', 'pause'] if report else ['lead_followup', 'pause']}

    def records(self):
        return [a for a in self.c.store.records(self.c.id, 'artifact') if a['type'] in TYPES]

    def active(self):
        rows = self.records()
        closed = {a['content']['decision_id'] for a in rows if a['type'] == RESULT}
        return next((a for a in rows if a['type'] == DECISION and a['content']['choice'] == 'lead_followup'
                     and a['id'] not in closed), None)

    def used(self, decision_id):
        return sum(e['event_type'] == 'RECOVERY_ACTION_STARTED' and e['payload']['decision_id'] == decision_id
                   for e in self.c.store.events(self.c.id))

    def shape(self, kind, content):
        fields = DECISION_FIELDS if kind == DECISION else RESULT_FIELDS
        if not isinstance(content, dict) or set(content) != fields:
            self.deny('Recovery content requires exactly: ' + ', '.join(sorted(fields)))
        for key in fields - {'max_actions'}:
            if not isinstance(content[key], str) or not content[key].strip() or len(content[key]) > 2000:
                self.deny('Recovery text fields must contain 1..2000 characters.')
        if kind == DECISION:
            if content['choice'] not in ('reuse_evidence', 'lead_followup', 'pause'):
                self.deny('Unknown lead recovery choice.')
            limit = content['max_actions']
            if (type(limit) is not int or (not 1 <= limit <= self.config.max_followup_actions
                    if content['choice'] == 'lead_followup' else limit != 0)):
                self.deny('A follow-up needs a positive bounded max_actions; other choices require zero.')
        elif content['outcome'] not in ('findings', 'inconclusive', 'blocked'):
            self.deny('A recovery result records findings, inconclusive or blocked work; it never approves a solution.')

    def prepare(self, agent, kind, content, evidence):
        if not self.config or kind not in TYPES:
            return None
        if agent.id != self.c.root_id or agent.role != 'lead':
            self.deny('Only the lead may publish recovery decisions or results.')
        self.shape(kind, content)
        if len(evidence) != len(set(evidence)):
            self.deny('Recovery evidence must use unique artifact IDs.')
        for a in self.records():
            if a['type'] == kind and a['content'] == content and a['evidence'] == evidence:
                return a  # Exact replay: no repeated step, pause or new artifact.
        if kind == DECISION:
            visible = {r['id'] for r in self.c._visible_agents(agent)} if self.c.task.features.agent_visibility else set()
            if content['worker_id'] not in visible:
                self.deny('Recovery source is outside the lead roster visibility.')
            if self.active():
                self.deny('Account for the open follow-up with recovery_result before choosing another recovery.')
            if sum(a['type'] == DECISION for a in self.records()) >= self.config.max_recovery_decisions:
                self.deny('Cumulative lead recovery decision limit reached. Preserve findings or report a blocker; continuation does not reset this limit.')
            source = self.source(content['worker_id'])
            if content['state_token'] != source['state_token']:
                self.deny('Worker state changed. Read current lead_recovery context before making a recovery decision.')
            if content['choice'] not in source['choices']:
                self.deny('An unaccounted stopped worker cannot be treated as a completed investigation.')
            if source['report_id'] and source['report_id'] not in evidence:
                self.deny('Cite the accounted investigation report, including when rejecting or following up its approach.')
        else:
            active = self.active()
            if not active or content['decision_id'] != active['id'] or active['id'] not in evidence:
                self.deny('The result must reference and cite the currently open follow-up decision.')
            if content['outcome'] == 'findings':
                rows = self.c.store.records(self.c.id, 'artifact')
                index = next(i for i, a in enumerate(rows) if a['id'] == active['id'])
                if not any(a['id'] in evidence and a['author'] == agent.id and a['type'] not in TYPES
                           for a in rows[index + 1:]):
                    self.deny('Findings require a new lead-authored evidence artifact published after the follow-up decision.')
        return None

    def after_publication(self, agent, artifact):
        if self.config and artifact['type'] == DECISION and artifact['content']['choice'] == 'pause':
            self.c._pause_requested = True
            self.c._block(agent, 'Lead requested host continuation: ' + artifact['content']['reason'])

    def before_action(self, agent, action, args):
        if not self.config or agent.id != self.c.root_id:
            return
        active = self.active()
        if not active or action in ('report_blocker', 'choose_recovery', 'finish_followup') or (action == 'publish_artifact' and args.get('type') in TYPES):
            return
        if action in ('complete_agent', 'request_verification'):
            self.deny('Close the follow-up with recovery_result before final submission or requesting review.')
        if self.source(active['content']['worker_id'])['state_token'] != active['content']['state_token']:
            self.deny('The follow-up source state changed. Close this historical follow-up honestly before spending further actions.')
        used = self.used(active['id'])
        if used >= active['content']['max_actions']:
            self.deny('Follow-up action allowance exhausted. Publish recovery_result or report a blocker; no further work actions are permitted in this follow-up.')
        self.c.emit('RECOVERY_ACTION_STARTED', {'decision_id': active['id'], 'action': action,
                    'step': used + 1, 'limit': active['content']['max_actions']}, agent)

    def require_deliverable(self, artifact_ids):
        if self.config and any(self.c._artifact(ref)['type'] in TYPES for ref in artifact_ids):
            self.deny('Recovery decisions and results are accounting records, not independently verifiable final deliverables.')

    def require_closed(self, agent):
        if self.config and agent.id == self.c.root_id and self.active():
            self.deny('Close the open follow-up before final submission or review.')

    def guidance(self, agent, active, remaining, sources):
        """Read-only protocol state, not a choice of investigation or a quality verdict."""
        rows = self.c.store.records(self.c.id, 'artifact')
        records = [a for a in rows if a['type'] in TYPES]
        contract = self.c.candidate_checks.contract
        result = {'stage': 'choose_recovery' if sources else 'no_recovery_source',
            'instruction': 'Follow your assignment. When recovery is useful, inspect a permitted worker report and '
                'choose reuse_evidence, lead_followup or pause. Only lead_followup opens bounded work; '
                'reuse_evidence needs no recovery_result and does not satisfy an assignment requiring a follow-up.',
            'final_submission': {'deliverable_type': contract.deliverable_type if contract else None,
                'instruction': 'Submit a separate task deliverable, never a recovery decision, result, status note or '
                    'correction plan. Preserve required evidence. Closure and deterministic checks are not independent '
                    'approval; follow the original review and acceptance requirements.'}}
        if not active:
            if records:
                latest = records[-1]
                result['latest_record_id'] = latest['id']
                if latest['type'] == RESULT:
                    result.update(stage='followup_closed', instruction='The follow-up is accounted for, not approved. '
                        'Inspect its findings and limitations, then prepare the separate task deliverable if justified. '
                        'Do not repeat the closed work or claim its accounting proves correctness.')
                else:
                    choice = latest['content']['choice']
                    result['latest_choice'] = choice
                    result.update(stage='after_' + choice, instruction=(
                        'Evidence reuse was recorded; no follow-up was opened and no recovery_result can close it. '
                        'If your assignment requires new bounded investigation, choose lead_followup with a current '
                        'source token and positive allowance. Otherwise proceed with justified synthesis or report a blocker.'
                        if choice == 'reuse_evidence' else
                        'The pause decision is recorded. Host continuation does not open a follow-up or reset any limits. '
                        'Reassess the current assignment and evidence before choosing further work.'))
            if remaining == 0:
                result['stage'] = 'decision_limit_reached'
                result['instruction'] = ('No new recovery decision is permitted. Preserve existing evidence; continue only '
                    'ordinary authorized work or report a blocker. Do not fabricate a follow-up result or reset limits.')
            return result

        used = self.used(active['id'])
        left = max(0, active['content']['max_actions'] - used)
        start = next(i for i, a in enumerate(rows) if a['id'] == active['id'])
        evidence = [a for a in rows[start + 1:] if a['author'] == agent.id and a['type'] not in TYPES]
        result.update(stage='followup_work', decision_id=active['id'], remaining_actions=left,
            evidence_ids=[a['id'] for a in evidence[-8:]], omitted_evidence=max(0, len(evidence)-8),
            instruction='Work on the chosen follow-up within remaining_actions, or close it honestly. '
                'Publish actual changed evidence; a plan or status narrative does not implement a change. '
                'Reads, checks and rejected work actions also spend this allowance.',
            closure={'action': 'publish_artifact', 'type': RESULT, 'decision_id': active['id'],
                'outcomes': ['findings', 'inconclusive', 'blocked'],
                'instruction': 'Use content with exactly decision_id, outcome and summary. Put evidence IDs in the '
                    'publication evidence field, including decision_id. findings also requires a new own evidence '
                    'artifact published after the decision. Describe actual results and limitations, not approval.'})
        candidates = [a for a in evidence if contract and a['type'] in contract.check_types]
        if candidates:
            candidate = candidates[-1]
            checks = [r for r in self.c.store.records(self.c.id, 'candidate_check')
                      if r['author'] == agent.id and r['artifact_id'] == candidate['id']]
            result['candidate'] = {'artifact_id': candidate['id'],
                'check_status': ('passed' if checks[-1]['passed'] else 'failed') if checks else 'unchecked',
                'check_id': checks[-1]['id'] if checks else None}
            result['instruction'] += ' Inspect actual structured content, not just its summary. '
            if not checks:
                result['instruction'] += 'Check this exact candidate before claiming it works.'
            elif checks[-1]['passed']:
                result['instruction'] += ('This candidate passed deterministic checks. If the follow-up has enough '
                    'evidence, close it with recovery_result; a repeated identical check adds no evidence. '
                    'Independent review of the final deliverable is still required when configured.')
            else:
                result['instruction'] += ('This candidate failed. Consult candidate_checks.correction_policy when '
                    'enabled for the next repair step, or close honestly with limitations. Rechecking the unchanged '
                    'failed artifact returns its cached failure; it does not apply a plan.')
        try:
            unchanged = self.source(active['content']['worker_id'])['state_token'] == active['content']['state_token']
        except CompletionDenied:
            unchanged = False
        if not unchanged or not left:
            result.update(stage='close_followup', closure_reason='source_changed' if not unchanged else 'allowance_exhausted',
                instruction='No further work actions are permitted in this follow-up. Publish recovery_result '
                    'with honest findings or limitations, or report_blocker. Do not request verification, complete '
                    'the task or start another recovery until this follow-up is closed.')
        return result

    def context(self, agent):
        if not self.config or agent.id != self.c.root_id:
            return None
        visible = {a['id'] for a in self.c._visible_agents(agent)} if self.c.task.features.agent_visibility else set()
        sources = []
        for a in self.c.agents.values():
            if a.role == 'worker' and a.id in visible:
                try:
                    sources.append(self.source(a.id))
                except CompletionDenied:
                    pass
        active = self.active()
        decisions = sum(a['type'] == DECISION for a in self.records())
        remaining = max(0, self.config.max_recovery_decisions - decisions)
        from .recovery_finalization import requirements
        return {'version': 1, 'guidance_version': 1, 'remaining_decisions': remaining,
            'finalization': requirements(self.c),
            'current_decision': self.guidance(agent, active, remaining, sources),
            'max_followup_actions': self.config.max_followup_actions, 'sources': sources[:8], 'omitted_sources': max(0, len(sources)-8),
            'open_followup': {'decision_id': active['id'], 'source_worker_id': active['content']['worker_id'],
                'used_actions': self.used(active['id']), 'max_actions': active['content']['max_actions']} if active else None,
            'decision_type': DECISION, 'decision_fields': sorted(DECISION_FIELDS),
            'result_type': RESULT, 'result_fields': sorted(RESULT_FIELDS),
            'instruction': 'Inspect the worker evidence permitted by your communication policy. Publish recovery_decision '
                'with worker_id and its exact state_token, your choice, reason, change, expected_result and max_actions. '
                'reuse_evidence records a selection or rejection of an accounted report, not approval. lead_followup '
                'opens your own bounded investigation, never a worker restart; choose 1..max_followup_actions. pause '
                'saves the decision and pauses the run for host continuation. Other choices use max_actions=0. '
                'Cite the worker report when present. Close a follow-up with recovery_result: decision_id, outcome '
                '(findings|inconclusive|blocked), summary, and evidence including the decision. Findings require a new '
                'own evidence artifact. Work actions including failed calls consume the follow-up allowance; reports '
                'and report_blocker do not. No replacement workers, budget increases or synthetic worker completions. '
                'Unaccounted stopped workers still prevent final synthesis until host continuation obtains their reports. '
                'Final deliverables remain separate and must pass all original checks and independent verification.'}

    def restore_check(self):
        """Read-only history validation, using worker state at each decision."""
        if not self.config:
            return
        events, previous, decisions, closed, steps = self.c.store.events(self.c.id), [], {}, set(), {}
        seen = set()
        try:
            for e in events:
                if e['event_type'] == 'ARTIFACT_CREATED' and e['payload']['record']['type'] in TYPES:
                    a = e['payload']['record']; content = a['content']
                    self.shape(a['type'], content)
                    if a['author'] != self.c.root_id or a['id'] in seen or len(a['evidence']) != len(set(a['evidence'])):
                        raise ValueError('Recovery author mismatch')
                    seen.add(a['id'])
                    if a['type'] == DECISION:
                        source = self.source(content['worker_id'], previous)
                        if (source['state_token'] != content['state_token'] or content['choice'] not in source['choices']
                                or source['report_id'] and source['report_id'] not in a['evidence']
                                or any(d['content']['choice'] == 'lead_followup' and ref not in closed for ref,d in decisions.items())):
                            raise ValueError('Recovery source or ordering mismatch')
                        decisions[a['id']] = a
                    else:
                        ref = content['decision_id']; d = decisions[ref]
                        if ref in closed or d['content']['choice'] != 'lead_followup' or ref not in a['evidence']:
                            raise ValueError('Recovery result mismatch')
                        since = next(i for i, entry in enumerate(previous) if entry['event_type'] == 'ARTIFACT_CREATED'
                                     and entry['payload']['record']['id'] == ref)
                        if content['outcome'] == 'findings' and not any(entry['event_type'] == 'ARTIFACT_CREATED'
                                and entry['payload']['record']['id'] in a['evidence']
                                and entry['payload']['record']['author'] == self.c.root_id
                                and entry['payload']['record']['type'] not in TYPES for entry in previous[since + 1:]):
                            raise ValueError('Recovery finding evidence mismatch')
                        closed.add(ref)
                if e['event_type'] == 'RECOVERY_ACTION_STARTED':
                    p = e['payload']; ref = p['decision_id']; d = decisions[ref]
                    steps[ref] = steps.get(ref, 0) + 1
                    if (e['agent_id'] != self.c.root_id or ref in closed or d['content']['choice'] != 'lead_followup'
                            or p['step'] != steps[ref] or p['limit'] != d['content']['max_actions'] or steps[ref] > p['limit']
                            or self.source(d['content']['worker_id'], previous)['state_token'] != d['content']['state_token']):
                        raise ValueError('Recovery allowance mismatch')
                previous.append(e)
            if len(decisions) > self.config.max_recovery_decisions:
                raise ValueError('Recovery decision cap exceeded')
        except (KeyError, TypeError, CompletionDenied, ValueError) as exc:
            raise ValueError('Saved lead recovery history is inconsistent') from exc


def report_rows(events):
    if not any(e['event_type'] == 'TASK_STARTED' and e['payload'].get('organization', {})
               and e['payload']['organization'].get('version') in (8, 9) for e in events):
        return []
    rows = []
    for e in events:
        if e['event_type'] == 'RECOVERY_REPEAT_PAUSE':
            rows += ['## Recovery pause', 'The host paused repeated identical reads or rejected actions without new evidence. '
                     'Saved work is retained; host reassessment is needed before continuing.']
        if e['event_type'] == 'ARTIFACT_CREATED' and e['payload']['record']['type'] in TYPES:
            a = e['payload']['record']; p = a['content']
            if not rows:
                rows = ['## Lead recovery decisions', 'Recorded choices and follow-up accounting, not approval or worker restart authority.']
            if a['type'] == DECISION:
                rows += [f"**{p['choice'].replace('_', ' ')}** — worker {p['worker_id']}",
                         p['reason'], 'Intended change: ' + p['change'], 'Expected result (unverified): ' + p['expected_result'],
                         f"Follow-up action allowance: {p['max_actions']}."]
            else:
                rows += [f"**Follow-up {p['outcome']}** — {p['decision_id']}", p['summary']]
    return rows
