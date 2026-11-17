"""Opt-in V9 lead interface. Existing checks and recovery records remain authoritative."""
import hashlib
import json

from .organization import OrganizationV9
from .diagnostics import CompletionDenied
from .lead_recovery import TYPES
from .review_protocol import obj
from .store import canonical

ACTIONS = ('choose_recovery', 'submit_candidate', 'finish_followup')
TEXT = {'type': 'string', 'minLength': 1, 'maxLength': 2000}
REFS = {'type': 'array', 'items': TEXT, 'maxItems': 100}


def schema(action):
    if action == 'choose_recovery':
        return obj({'worker_id': TEXT, 'state_token': TEXT,
            'choice': {'type': 'string', 'enum': ['reuse_evidence', 'lead_followup', 'pause']},
            'reason': TEXT, 'change': TEXT, 'expected_result': TEXT,
            'max_actions': {'type': 'integer', 'minimum': 0, 'maximum': 20}})
    if action == 'finish_followup':
        return obj({'decision_id': TEXT, 'outcome': {'type': 'string', 'enum': ['findings', 'inconclusive', 'blocked']},
                    'summary': TEXT, 'evidence': REFS})
    return obj({'title': TEXT, 'content_json': {'type': 'string', 'maxLength': 64000,
        'description': 'Actual NEW candidate content as JSON, matching the task contract. Not a repair plan or status report.'},
        'evidence': REFS, 'repair': {'anyOf': [{'type': 'null'}, obj({
            'check_id': TEXT, 'diagnosis': TEXT, 'change': TEXT, 'expected_result': TEXT})]}})


def validate(action, args):
    """Validate native and fallback calls identically before host side effects."""
    if action not in ACTIONS or not isinstance(args, dict) or set(args) != set(schema(action)['properties']):
        raise ValueError('recovery_action_fields')
    for key, value in args.items():
        if key == 'repair':
            if value is not None:
                if not isinstance(value, dict) or set(value) != {'check_id', 'diagnosis', 'change', 'expected_result'}:
                    raise ValueError('recovery_repair_fields')
                if any(not isinstance(v, str) or not v.strip() or len(v) > 2000 for v in value.values()):
                    raise ValueError('recovery_repair_text')
        elif key == 'evidence':
            if not isinstance(value, list) or len(value) > 100 or any(not isinstance(v, str) or not v.strip() or len(v) > 2000 for v in value):
                raise ValueError('recovery_evidence')
        elif key == 'max_actions':
            if type(value) is not int or not 0 <= value <= 20:
                raise ValueError('recovery_action_limit')
        elif not isinstance(value, str) or not value.strip() or len(value) > (64000 if key == 'content_json' else 2000):
            raise ValueError('recovery_action_text')
    if action == 'choose_recovery' and args['choice'] not in ('reuse_evidence', 'lead_followup', 'pause'):
        raise ValueError('recovery_choice')
    if action == 'finish_followup' and args['outcome'] not in ('findings', 'inconclusive', 'blocked'):
        raise ValueError('recovery_outcome')


def functions(context):
    state = context.get('lead_recovery', {}).get('actions')
    if not state or context.get('agent', {}).get('role') != 'lead':
        return []
    descriptions = {
        'choose_recovery': 'Choose reuse, bounded follow-up or pause. Host cites the worker account and records the decision. Reuse opens no follow-up.',
        'submit_candidate': 'Publish actual candidate content and check it in ONE action. For a failed own candidate include repair details; host records the correction plan. Does not approve or complete work.',
        'finish_followup': 'Close the open follow-up honestly. Host cites the decision. Findings require your new evidence; inconclusive/blocked need no invented success. Not final completion.'}
    return [{'type': 'function', 'name': 'aawf_' + a, 'strict': True,
             'description': descriptions[a], 'parameters': schema(a)} for a in state['available']]


class RecoveryActions:
    def __init__(self, controller):
        self.c = controller
        self.config = controller.task.organization if isinstance(controller.task.organization, OrganizationV9) else None

    def enabled(self, agent):
        return self.config is not None and agent.id == self.c.root_id and agent.role == 'lead'

    def deny(self, agent, message):
        raise CompletionDenied('lead_recovery_denied', message, recovery_state=self.context(agent))

    def context(self, agent):
        if not self.enabled(agent):
            return None
        recovery = self.c.lead_recovery
        active = recovery.active()
        available = []
        if active:
            available.append('finish_followup')
            state = recovery.guidance(agent, active, 0, [])
            if state['stage'] != 'close_followup' and self.c.candidate_checks.contract:
                available.append('submit_candidate')
        else:
            if sum(a['type'] == 'recovery_decision' for a in recovery.records()) < self.config.max_recovery_decisions:
                visible = {a['id'] for a in self.c._visible_agents(agent)} if self.c.task.features.agent_visibility else set()
                for w in self.c.agents.values():
                    if w.role == 'worker' and w.id in visible:
                        try:
                            recovery.source(w.id)
                            available.append('choose_recovery'); break
                        except CompletionDenied:
                            pass
            if self.c.candidate_checks.contract:
                available.append('submit_candidate')
        forbidden = ['check_candidate']
        if active:
            forbidden += ['request_verification', 'complete_agent']
        return {'version': 1, 'available': available, 'unavailable_general_actions': forbidden,
            'repeat_limit': self.config.max_repeated_actions,
            'instruction': 'Use these dedicated actions instead of manually publishing recovery records, correction plans or '
                'checker-supported candidates. submit_candidate saves the actual new content and returns its check. '
                'Use repair=null until your own candidate fails; afterward supply its check_id and your repair reasoning. '
                'Do not separately check plans. Notes and peer communication remain available. '
                'After closing follow-up, choose your final candidate and request independent review. '
                'Repeated identical reads or rejected actions without new evidence trigger a host pause, not more API polling.'}

    def before(self, agent, action, args):
        if action in ACTIONS:
            if not self.enabled(agent):
                raise CompletionDenied('lead_recovery_denied', 'Typed recovery actions require the V9 root lead.')
            validate(action, args)
            if action not in self.context(agent)['available']:
                # Exact closure/decision replay remains idempotent via the underlying V8 records.
                if action not in ('choose_recovery', 'finish_followup'):
                    self.deny(agent, 'Action unavailable in the current recovery state.')
        if not self.enabled(agent):
            return
        reserved = TYPES | {'correction_plan'}
        if self.c.candidate_checks.contract:
            reserved |= set(self.c.candidate_checks.contract.check_types)
        if action == 'publish_artifact' and args.get('type') in reserved:
            self.deny(agent, 'Use the dedicated recovery or candidate-submission action for this artifact type.')
        if action in self.context(agent)['unavailable_general_actions']:
            self.deny(agent, 'Action unavailable here. Candidate submission includes its check; close any open follow-up before review/completion.')

    def choose_recovery(self, agent, **args):
        source = self.c.lead_recovery.source(args['worker_id'])
        return self.c._publish(agent, 'recovery_decision', 'Lead recovery choice', args,
                               evidence=[source['report_id']] if source['report_id'] else [])

    def finish_followup(self, agent, decision_id, outcome, summary, evidence):
        return self.c._publish(agent, 'recovery_result', 'Lead follow-up account',
            {'decision_id': decision_id, 'outcome': outcome, 'summary': summary},
            evidence=list(dict.fromkeys([decision_id, *evidence])))

    def submit_candidate(self, agent, title, content_json, evidence, repair):
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result: raise ValueError('Duplicate candidate key')
                result[key] = value
            return result
        def constant(value):
            raise ValueError('Nonfinite candidate number')
        content = json.loads(content_json, object_pairs_hook=pairs, parse_constant=constant)
        canonical(content).encode('utf-8')
        if len(canonical(content).encode('utf-8')) > 64000:
            raise ValueError('Candidate content exceeds 64 KB')
        contract = self.c.candidate_checks.contract
        if not contract:
            self.deny(agent, 'Candidate submission requires a host candidate contract.')
        evidence = self.c._evidence(evidence, agent)
        active = self.c.lead_recovery.active()
        scope = active['id'] if active else None
        digest = hashlib.sha256(canonical([scope, title, content, evidence, repair]).encode()).hexdigest()
        submissions = [e['payload'] for e in self.c.store.events(self.c.id)
                       if e['event_type'] == 'RECOVERY_CANDIDATE_SUBMITTED' and e['agent_id'] == agent.id]
        previous = next((s for s in submissions if s['digest'] == digest), None)
        if previous:
            artifact = self.c._artifact(previous['artifact_id'])
        else:
            correction = self.c.candidate_checks.corrections
            failed = correction.failed(agent, contract.deliverable_type)
            if repair is not None:
                if not correction.enabled_for(agent) or not failed or repair['check_id'] != failed['id']:
                    self.deny(agent, 'Repair details must reference your latest failed candidate under the enabled correction policy.')
                if any(not r['passed'] and r['author'] == agent.id
                       and (a := self.c._artifact(r['artifact_id']))['type'] == contract.deliverable_type
                       and canonical(a['content']) == canonical(content)
                       for r in self.c.store.records(self.c.id, 'candidate_check')):
                    self.deny(agent, 'The submitted content repeats a failed candidate. Apply your proposed repair to the actual content.')
                # Validate references, ownership and allowance before creating records.
                correction.validate_plan(agent, repair, [failed['artifact_id']])
                plan = self.c._publish(agent, 'correction_plan', 'Candidate repair reasoning', repair, [failed['artifact_id']])
                evidence = list(dict.fromkeys([*evidence, plan['id']]))
            elif failed and correction.enabled_for(agent):
                self.deny(agent, 'Include repair details for your current failed candidate; a new title does not repair it.')
            artifact = self.c._publish(agent, contract.deliverable_type, title, content, evidence=evidence)
            self.c.emit('RECOVERY_CANDIDATE_SUBMITTED', {'artifact_id': artifact['id'], 'digest': digest,
                'artifact_sha256': hashlib.sha256(canonical(artifact).encode()).hexdigest(), 'followup_id': scope}, agent)
        check = self.c.candidate_checks.check(agent, artifact['id'])
        return {'artifact_id': artifact['id'], 'artifact': artifact, 'check': check,
                'replayed': previous is not None, 'independent_verification': False}

    def after(self, agent, action, args, before, succeeded):
        if not self.enabled(agent) or action in ('wait', 'report_blocker'):
            return
        events = self.c.store.events(self.c.id)
        changes = {'ARTIFACT_CREATED', 'CANDIDATE_CHECK_COMPLETED', 'MESSAGE_SENT', 'VERIFICATION_REQUESTED'}
        progressed = succeeded and any(e['agent_id'] == agent.id and e['event_type'] in changes for e in events[before:])
        watched = not succeeded or action in ('read_context', 'read_workspace', 'read_artifacts', 'query_agents', *ACTIONS)
        if not progressed and not watched:
            return
        # A repeated read after a peer publishes or changes status is new information,
        # not idle polling. Exclude turn/usage counters, which change on every call.
        visible = [a['id'] for a in self.c.store.records(self.c.id, 'artifact')
                   if a['author'] != agent.id and self.c.communication.record_visible(agent, a, artifact=True)]
        roster = [(a['id'], a['status']) for a in self.c._visible_agents(agent) if a['id'] != agent.id]
        incoming = [e['payload']['record']['id'] for e in events if e['event_type'] == 'MESSAGE_SENT'
                    and e['payload']['record']['to'] == agent.id]
        digest = hashlib.sha256(canonical([action, args, visible, roster, incoming]).encode()).hexdigest()
        prior = []
        for e in reversed(events):
            if e['event_type'] == 'RECOVERY_ACTION_OBSERVED' and e['agent_id'] == agent.id:
                if e['payload']['progressed']: break
                prior.append(e['payload'])
        repeats = 0 if progressed else 1 + sum(e['digest'] == digest for e in prior)
        self.c.emit('RECOVERY_ACTION_OBSERVED', {'digest': digest, 'action': action,
            'progressed': progressed, 'repeats': repeats}, agent)
        if repeats >= self.config.max_repeated_actions:
            self.c.emit('RECOVERY_REPEAT_PAUSE', {'action': action, 'repeats': repeats,
                'limit': self.config.max_repeated_actions}, agent)
            self.c._pause_requested = True
            self.c._block(agent, 'Repeated identical reads or rejected actions without new evidence; saved for host reassessment.')

    def restore_check(self):
        if not self.config: return
        for e in self.c.store.events(self.c.id):
            if e['event_type'] == 'RECOVERY_CANDIDATE_SUBMITTED':
                a = self.c._artifact(e['payload']['artifact_id'])
                if (a['author'] != self.c.root_id or e['agent_id'] != self.c.root_id
                        or hashlib.sha256(canonical(a).encode()).hexdigest() != e['payload']['artifact_sha256']):
                    raise ValueError('Saved recovery submission is inconsistent')
