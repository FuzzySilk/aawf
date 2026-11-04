"""Host scoring and real-controller plumbing, with zero external API calls."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aawf import Decision, Usage
from examples import swarm_schedule as trial
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks


FINDING = {'rule': 'dependency', 'job': 'schema', 'related_job': 'backup',
           'explanation': 'Backup finishes at minute 3, so schema cannot start at minute 2.'}
SUMMARY = 'The peer found schema before backup completion; move schema to 3 and shift its critical-path successors. All jobs finish by 15.'


def plan(**extra):
    return {'type': 'deployment_plan', 'content': {'starts': dict(trial.REFERENCE), 'summary': SUMMARY}, **extra}


def chain_fixture():
    finding = {'id': 'finding', 'author': 'auditor', 'type': 'schedule_finding', 'content': dict(FINDING), 'evidence': []}
    candidate = plan(id='candidate', author='builder', evidence=['finding'])
    final = plan(id='final', author='lead', evidence=['candidate'])
    artifacts = [finding, candidate, final]
    agents = [{'id': role, 'role': 'worker' if role != 'lead' else 'lead'} for role in ('auditor', 'builder', 'lead')]
    rows = [
        ('ARTIFACT_CREATED', 'auditor', {'record': finding}),
        ('MESSAGE_SENT', 'auditor', {'record': {'id': 'message', 'from': 'auditor', 'to': 'builder', 'artifact_refs': ['finding']}}),
        ('MESSAGES_DELIVERED', 'builder', {'ids': ['message']}),
        ('SWARM_WORKSPACE_READ', 'builder', {'artifact_ids': ['finding']}),
        ('ARTIFACT_CREATED', 'builder', {'record': candidate}),
        ('ARTIFACT_CREATED', 'lead', {'record': final}),
    ]
    events = [{'event_id': str(i), 'event_type': kind, 'agent_id': agent, 'payload': payload}
              for i, (kind, agent, payload) in enumerate(rows)]
    return events, agents, artifacts, ['final']


class ScoringTests(unittest.TestCase):
    def test_constraint_checks_and_strict_output_shape(self):
        self.assertTrue(trial.preflight()['passed'])
        self.assertTrue(trial.valid_plan(plan()))
        for starts in (None, [], {**trial.REFERENCE, 'extra': 0}, {**trial.REFERENCE, 'backup': -1},
                       {**trial.REFERENCE, 'backup': 0.0}, {**trial.REFERENCE, 'warm': 10}):
            with self.subTest(starts=starts):
                self.assertFalse(trial.valid_plan({'type': 'deployment_plan', 'content': {'starts': starts, 'summary': SUMMARY}}))
        self.assertFalse(trial.valid_plan({'type': 'deployment_plan', 'content': {**plan()['content'], 'extra': True}}))
        self.assertIs(trial.host_acceptance(None, [plan()]), True)
        self.assertIsNot(trial.host_acceptance(None, [plan(), plan()]), True)

    def test_witness_checks_actual_baseline_not_explanation_claim(self):
        for content in (FINDING, {'rule': 'resource', 'job': 'smoke', 'related_job': 'warm', 'explanation': 'They overlap.'}):
            self.assertTrue(trial.finding_witness({'type': 'schedule_finding', 'content': content}))
        for content in ({**FINDING, 'job': 'backup'}, {**FINDING, 'explanation': ''}, {**FINDING, 'extra': 1}):
            self.assertIsNone(trial.finding_witness({'type': 'schedule_finding', 'content': content}))

    def test_observed_chain_requires_host_evidence(self):
        self.assertEqual(len(trial.peer_chains(*chain_fixture())), 1)
        for kind in ('MESSAGE_SENT', 'MESSAGES_DELIVERED', 'SWARM_WORKSPACE_READ', 'ARTIFACT_CREATED'):
            events, agents, artifacts, final = chain_fixture()
            events = [e for e in events if e['event_type'] != kind]
            with self.subTest(missing=kind):
                self.assertEqual(trial.peer_chains(events, agents, artifacts, final), [])

    def test_false_peer_use_claims_are_rejected(self):
        mutations = {
            'greeting': lambda e, a, r, f: e[1]['payload']['record'].update(artifact_refs=[]),
            'no_final_lineage': lambda e, a, r, f: r[2].update(evidence=[]),
            'no_candidate_citation': lambda e, a, r, f: r[1].update(evidence=[]),
            'false_finding': lambda e, a, r, f: r[0]['content'].update(job='backup'),
            'other_author': lambda e, a, r, f: r[0].update(author='lead'),
            'invalid_correction': lambda e, a, r, f: r[1]['content'].update(starts=dict(trial.BASELINE)),
            'self_message': lambda e, a, r, f: e[1]['payload']['record'].update(to='auditor'),
            'lead_relay': lambda e, a, r, f: a[0].update(role='lead'),
            'verifier_message': lambda e, a, r, f: a[0].update(role='verifier'),
            'wrong_delivery': lambda e, a, r, f: e[2]['payload'].update(ids=['other']),
            'wrong_read': lambda e, a, r, f: e[3]['payload'].update(artifact_ids=['other']),
            'no_completed_final': lambda e, a, r, f: f.clear(),
        }
        for name, mutate in mutations.items():
            data = chain_fixture()
            mutate(*data)
            with self.subTest(name=name): self.assertEqual(trial.peer_chains(*data), [])
        for order in ([0, 3, 1, 2, 4, 5], [0, 1, 2, 4, 3, 5], [1, 0, 2, 3, 4, 5]):
            events, agents, artifacts, final = chain_fixture()
            with self.subTest(order=order):
                self.assertEqual(trial.peer_chains([events[i] for i in order], agents, artifacts, final), [])


class PeerProvider(IdleProvider):
    """Scripted control, not evidence of real-model collaboration."""
    def __init__(self):
        self.states = {}
        self.finding = self.candidate = self.final = None

    async def next(self, context, limit):
        agent = context['agent']
        key, role = agent['id'], agent['role']
        state = self.states.get(key, 0)
        last = context['last_result']
        if isinstance(last, dict) and 'error' in last:
            raise AssertionError(last)
        action, args = 'wait', {}
        if role == 'worker':
            index = context['exploration']['assignment']['approach_index']
            if index == 1:
                if state == 0:
                    action, args = 'publish_artifact', {'type': 'schedule_finding', 'title': 'Baseline dependency defect', 'content': FINDING}
                elif state == 1:
                    self.finding = last['id']
                    peer = next(a['id'] for a in context['agents'] if a['role'] == 'worker' and a['id'] != key)
                    action, args = 'message_agent', {'agent_id': peer, 'message': FINDING['explanation'], 'artifact_refs': [self.finding]}
                elif state == 2:
                    action, args = 'publish_artifact', {**plan(), 'title': 'Auditor candidate', 'evidence': [self.finding]}
                else:
                    action, args = 'complete_agent', {'summary': 'Audited and corrected baseline.', 'artifacts': [last['id']]}
            else:
                if state == 0:
                    if context['messages']:
                        action, args = 'read_workspace', {'artifact_types': ['schedule_finding']}
                elif state == 1:
                    self.assert_read = last['artifacts'][0]['id']
                    action, args = 'publish_artifact', {**plan(), 'title': 'Builder candidate', 'evidence': [self.assert_read]}
                else:
                    action, args = 'complete_agent', {'summary': SUMMARY, 'artifacts': [last['id']]}
        elif role == 'verifier':
            if state == 0:
                if trial.violations(context['snapshot']['artifact']['content']['starts']):
                    raise AssertionError('Invalid assigned final')
                action, args = 'publish_artifact', {'type': 'review', 'title': 'Independent schedule inspection',
                    'content': 'All seven jobs, dependencies and resource intervals checked. Finish 15. Peer-use lineage is observation, not causal proof.'}
            else:
                refs = [last['id']]
                action, args = 'verification_report', {'verdict': 'passed', 'findings': ['All constraints hold'],
                    'evidence': refs, 'criterion_checks': inspection_checks(context['validation_requirements'], refs)}
        elif any(a['role'] == 'worker' and a['status'] != 'completed' for a in context['agents']):
            pass
        elif state == 0:
            action, args = 'read_workspace', {'artifact_types': ['deployment_plan']}
        elif state == 1:
            action, args = 'publish_artifact', {**plan(), 'title': 'Final deployment plan', 'evidence': [a['id'] for a in last['artifacts']]}
        elif state == 2:
            self.final = last['id']
            action, args = 'request_verification', {'artifact_id': self.final}
        elif any(r['artifact_id'] == self.final and r['status'] == 'passed' for r in context['verification_status']):
            action, args = 'complete_agent', {'summary': SUMMARY, 'artifacts': [self.final]}
        if action != 'wait': self.states[key] = state + 1
        return Decision(action, args, Usage(1, 1, .001))


class RunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_network_denial_stops_before_provider_and_run_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / 'never_started'
            args = SimpleNamespace(live=True, max_cost=1, output=directory)
            with patch.object(trial, 'openai_settings', return_value={}), \
                    patch.object(trial.socket, 'create_connection', side_effect=PermissionError('blocked')), \
                    patch.object(trial, 'OpenAIProvider') as provider:
                with self.assertRaisesRegex(ValueError, 'no model requests'):
                    await trial.run(args)
                provider.assert_not_called()
                self.assertFalse(directory.exists())

    async def test_real_controller_records_peer_chain_and_reconciles_synthetic_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = SimpleNamespace(live=True, max_cost=1, output=Path(tmp))
            result = await asyncio.wait_for(trial.run(args, PeerProvider()), 10)
            for key in ('task_acceptance_passed', 'peer_use_observed', 'audit_intact', 'cost_reconciled'):
                self.assertTrue(result[key], result)
            self.assertEqual(result['created_roles'], {'lead': 1, 'worker': 2, 'verifier': 1})
            self.assertEqual(result['manual_semantic_assessment'], 'pending')
            manifest = json.loads((Path(tmp) / 'experiment.json').read_text())
            self.assertEqual(manifest['provider_kind'], 'scripted_control')
            self.assertFalse(manifest['automatic_rerun'])
            self.assertNotIn('api_key', manifest['model'])
            self.assertTrue((Path(tmp) / 'trace-report.html').is_file())
            with self.assertRaisesRegex(ValueError, 'fresh output'):
                await trial.run(args, PeerProvider())

    async def test_paid_execution_requires_explicit_cap(self):
        with self.assertRaisesRegex(ValueError, 'authorized'):
            await trial.run(SimpleNamespace(live=True, max_cost=None), PeerProvider())
        result = await trial.run(SimpleNamespace(live=False), PeerProvider())
        self.assertEqual(result['api_calls'], 0)


if __name__ == '__main__':
    unittest.main()
