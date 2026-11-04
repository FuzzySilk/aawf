import asyncio
import contextlib
import copy
import io
import json
import tempfile
import time
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aawf import Controller, Features, Organization, OrganizationV4, OrganizationV5, Task
from aawf.cli import main
from aawf.context import focus_artifact_context
from aawf.continuation import restore_controller, save_checkpoint, task_from_dict
from aawf.gui import validate_request
from aawf.providers import OpenAIProvider
from aawf.report import report_markdown
from aawf.store import Store, canonical
from aawf.tools import PolicyDenied
from tests.test_runtime import IdleProvider


def fixture_context():
    objective = 'Long exact contract. ' * 200
    artifact = {'id': 'artifact_a', 'type': 'finding', 'title': 'Finding', 'author': 'worker',
                'objective': objective, 'content': {'evidence': 'Exact evidence. ' * 400}, 'evidence': []}
    latest = {'artifacts': [artifact], 'verification': []}
    return {'task': {'objective': objective, 'context': {'artifact_only': True}, 'acceptance_criteria': ['Exact criterion']},
            'agent': {'id': 'worker', 'role': 'worker', 'objective': objective},
            'artifact_index': [{k: v for k, v in artifact.items() if k != 'content'}],
            'agents': [{'id': 'worker', 'objective': objective}],
            'snapshot': {'artifact': artifact}, 'messages': [{'message': 'Preserve disagreement'}], 'recent_messages': [],
            'validation_requirements': [{'criterion': objective}],
            'last_result': latest, 'recent_history': [
                {'action': 'publish_artifact', 'arguments': {'content': artifact['content']}, 'result': artifact},
                {'action': 'read_context', 'result': {'artifact_index': [artifact], 'task': {'objective': objective}}},
                {'action': 'read_workspace', 'result': latest},
                {'action': 'read_workspace', 'result': {'error': 'Never omit this error. ' * 200}},
                {'action': 'read_workspace', 'arguments': {'query': 'artifact_a'}, 'result': latest}]}


class ArtifactProjectionTests(unittest.TestCase):
    def test_preserves_current_evidence_and_contract_without_mutating_source(self):
        full = fixture_context()
        original = copy.deepcopy(full)
        focused = focus_artifact_context(full)
        self.assertEqual(full, original)
        for key in ('task', 'agent', 'snapshot', 'messages', 'recent_messages', 'validation_requirements', 'last_result'):
            self.assertEqual(focused[key], full[key], key)
        self.assertEqual(focused['recent_history'][-1], full['recent_history'][-1])
        self.assertEqual(focused['recent_history'][-2], full['recent_history'][-2])
        self.assertEqual(focused['artifact_index'][0]['author'], 'worker')
        self.assertEqual(focused['artifact_index'][0]['objective_reference'], 'task.objective')
        self.assertEqual(focused['recent_history'][0]['result']['retrieve']['arguments'], {'query': 'artifact_a'})
        self.assertEqual(focused['recent_history'][1]['result']['sections'], ['artifact_index', 'task'])
        self.assertTrue(focused['recent_history'][2]['result']['context_omitted'])
        self.assertLess(len(canonical(focused)), len(canonical(full)))

    def test_distinct_objectives_and_non_artifact_workflows_unchanged(self):
        full = fixture_context()
        full['artifact_index'][0]['objective'] = 'Separate subtask'
        self.assertEqual(focus_artifact_context(full)['artifact_index'][0]['objective'], 'Separate subtask')
        full['task']['context']['artifact_only'] = False
        self.assertIs(focus_artifact_context(full), full)

    def test_native_output_is_exact_once_and_no_false_reference_on_resume(self):
        provider = OpenAIProvider(api_key='unused', model='fixture', input_price=1, output_price=1)
        full = focus_artifact_context(fixture_context())
        original = copy.deepcopy(full)
        payload = provider._payload(full, 2048)
        user = json.loads(payload['input'][0]['content'])
        output = payload['input'][2]
        self.assertEqual(json.loads(output['output']), full['last_result'])
        self.assertEqual(user['last_result']['call_id'], output['call_id'])
        self.assertEqual(user['recent_history'][-1]['result']['result_reference'], 'function_call_output')
        self.assertEqual(full, original)
        full['last_result'] = {'continuation': True, 'previous_result': full['last_result']}
        resumed = provider._payload(full, 2048)
        self.assertIsInstance(resumed['input'], str)
        self.assertNotIn('result_reference', resumed['input'])


class ReviewReserveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.controllers = []

    async def asyncTearDown(self):
        for c in self.controllers:
            for runner in c.runners.values(): runner.cancel()
            await asyncio.gather(*c.runners.values(), return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    async def actors(self, organization=None):
        t = Task('Compare both answers', features=Features(mode='fixed'), context={'artifact_only': True},
                 organization=organization or OrganizationV5())
        c = Controller(t, IdleProvider(), self.store)
        self.controllers.append(c)
        c.started = time.monotonic()
        lead = c._new_agent(t.objective, role='lead'); c.root_id = lead.id
        workers = [c._new_agent(t.objective, lead, snapshot={'exploration': c.exploration.assignment(i)}) for i in range(2)]
        for a in (lead, *workers): a.status = 'running'; a.turns_used = 1
        return c, lead, workers

    async def finish_workers(self, c, workers):
        refs = []
        for i, w in enumerate(workers):
            a = c._publish(w, 'candidate', 'Attempt', {'answer': i})
            await c._complete(w, 'Submitted for comparison', [a['id']])
            refs.append(a['id'])
        return refs

    async def test_early_reviews_cannot_use_final_slot_or_mutate_capacity(self):
        c, lead, workers = await self.actors()
        first = c._publish(workers[0], 'candidate', 'Early', 'Unreviewed')
        reviewer = c._verify(workers[0], first['id'])['agent_id']
        self.assertNotIn('final_review_reserved', c.agents[reviewer].snapshot)
        c.agents[reviewer].status = 'completed'
        premature = c._publish(lead, 'candidate', 'Premature synthesis', 'Not ready')
        other = c._publish(workers[1], 'candidate', 'Other unreviewed attempt', {})
        for requester, artifact in ((lead, premature), (workers[1], premature), (lead, other)):
            with self.subTest(requester=requester.role), self.assertRaisesRegex(PolicyDenied, 'reserved'):
                c._verify(requester, artifact['id'])
        self.assertEqual(len(c.agents), 4)
        self.assertEqual(c.admission.review_capacity()['remaining_final_review_slots'], 1)
        refs = await self.finish_workers(c, workers)
        missing = c._publish(lead, 'candidate', 'Missing one attempt', {}, evidence=refs[:1])
        with self.assertRaisesRegex(PolicyDenied, 'reserved'): c._verify(lead, missing['id'])
        final = c._publish(lead, 'candidate', 'Synthesis', {'answer': 1}, evidence=refs)
        assigned = c._verify(lead, final['id'])
        self.assertTrue(c.agents[assigned['agent_id']].snapshot['final_review_reserved'])
        self.assertTrue(c._verify(lead, final['id'])['reused'])
        self.assertEqual(len(c.agents), 5)
        c.agents[assigned['agent_id']].status = 'failed'
        revised = c._publish(lead, 'candidate', 'Revision', {'answer': 2}, evidence=refs)
        with self.assertRaisesRegex(PolicyDenied, 'lifetime'): c._verify(lead, revised['id'])
        self.assertEqual(c.admission.review_capacity()['remaining_final_review_slots'], 0)
        self.assertTrue(self.store.verify_integrity())

    async def test_all_slots_reserved_and_failed_spawn_does_not_consume_reserve(self):
        c, lead, workers = await self.actors(OrganizationV5(final_review_slots=2))
        first = c._publish(workers[0], 'candidate', 'Early', {})
        with self.assertRaisesRegex(PolicyDenied, 'reserved'): c._verify(workers[0], first['id'])
        refs = await self.finish_workers(c, workers)
        final = c._publish(lead, 'candidate', 'Final', {}, evidence=refs)
        with patch.object(c, '_new_agent', side_effect=PolicyDenied('Host refused spawn')):
            with self.assertRaisesRegex(PolicyDenied, 'Host refused'): c._verify(lead, final['id'])
        self.assertEqual(c.admission.review_capacity()['remaining_final_review_slots'], 2)
        c._verify(lead, final['id'])
        self.assertEqual(c.admission.review_capacity()['remaining_final_review_slots'], 1)

    async def test_v4_keeps_legacy_capacity_behavior(self):
        c, lead, workers = await self.actors(OrganizationV4())
        for worker in workers:
            artifact = c._publish(worker, 'candidate', 'Early', {})
            c._verify(worker, artifact['id'])
        self.assertIsNone(c.admission.review_capacity())
        self.assertEqual(len(c.agents), 5)

    async def test_recall_and_verifier_isolation_survive_projection(self):
        c, lead, workers = await self.actors()
        own = c._publish(workers[0], 'candidate', 'Candidate', {'full': 'x' * 4000})
        other = c._publish(workers[1], 'candidate', 'Unrelated', 'Private reasoning')
        reviewer = c.agents[c._verify(workers[0], own['id'])['agent_id']]
        focused = c._context(reviewer, deliver_messages=False)
        self.assertEqual(focused['snapshot']['artifact'], own)
        self.assertNotIn(other['id'], canonical(focused))
        payload = OpenAIProvider(api_key='unused', model='fixture', input_price=1, output_price=1)._payload(focused, 1024)
        self.assertNotIn(other['id'], canonical(payload))
        self.assertNotIn('Private reasoning', canonical(payload))
        self.assertEqual(json.loads(payload['input'])['snapshot']['artifact'], own)
        self.assertEqual(c._read(reviewer, query=own['id'])['artifacts'][0], own)
        context = c._read_context(lead, ['artifact_index'])
        self.assertEqual(context['artifact_index'][0]['objective'], c.task.objective)

    async def test_resume_preserves_consumed_reserve_and_rejects_policy_change(self):
        c, lead, workers = await self.actors(OrganizationV5(final_review_slots=2))
        refs = await self.finish_workers(c, workers)
        final = c._publish(lead, 'candidate', 'Final', {}, evidence=refs)
        reviewer = c.agents[c._verify(lead, final['id'])['agent_id']]
        reviewer.status = 'paused'
        lead.status = 'paused'
        save_checkpoint(c, SimpleNamespace(status='paused', elapsed_time=1))
        state = self.store.records(c.id, 'checkpoint')[-1]
        restored = Controller(task_from_dict(state['task']), IdleProvider(), self.store)
        restore_controller(restored, state, c.task.budget)
        self.assertEqual(restored.admission.review_capacity()['remaining_final_review_slots'], 1)
        self.assertTrue(restored.agents[reviewer.id].snapshot['final_review_reserved'])
        self.assertTrue(restored._verify(restored.agents[lead.id], final['id'])['reused'])
        changed = replace(c.task, organization=replace(c.task.organization, final_review_slots=1))
        with self.assertRaisesRegex(ValueError, 'same saved organization'):
            restore_controller(Controller(changed, IdleProvider(), self.store), state, c.task.budget)
        md = report_markdown({'events': [{'event_type': 'TASK_STARTED', 'payload': asdict(c.task)},
                                        *self.store.events(c.id)], 'agents': [], 'artifacts': []})
        self.assertIn('Final-review reserve', md)
        self.assertIn('1 used', md)


class ReserveConfigurationTests(unittest.TestCase):
    def test_v5_strict_shape_and_old_version_roundtrip(self):
        for org in (OrganizationV4(), OrganizationV5()):
            self.assertEqual(Organization.from_dict(json.loads(json.dumps(asdict(org)))), org)
        for value in (0, -1, True, 3, '1'):
            with self.subTest(value=value), self.assertRaises(ValueError): OrganizationV5(final_review_slots=value)
        missing = asdict(OrganizationV5()); missing.pop('final_review_slots')
        with self.assertRaises(ValueError): Organization.from_dict(missing)
        with self.assertRaises(ValueError): Organization.from_dict({**asdict(OrganizationV4()), 'final_review_slots': 1})

    def test_cli_and_dashboard_opt_in_without_increasing_budgets(self):
        raw = {'request_id': 'reserve-control', 'objective': 'Compare two answers', 'preset': 'collaborative_swarm',
               'artifact_only': True, 'team': {'final_review_slots': 1}}
        task = validate_request(raw)[2]
        self.assertEqual(task.organization.version, 5)
        self.assertEqual(task.budget, validate_request({**raw, 'team': {}})[2].budget)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch('aawf.cli.provider_factory', side_effect=AssertionError('No API')):
            self.assertEqual(main(['run', raw['objective'], '--preset', 'collaborative_swarm', '--artifact-only',
                                  '--final-review-slots', '1', '--preview']), 0)
        self.assertEqual(json.loads(output.getvalue())['task']['organization'], json.loads(json.dumps(asdict(task.organization))))
        for preset, extras in [('solo', {}), ('coordinated_team', {'fixed_subtasks': ['A', 'B']}),
                               ('controlled_experiment', {'fixed_subtasks': ['A', 'B'], 'team': {'strategy': 'decomposition', 'final_review_slots': 1}})]:
            with self.subTest(preset=preset), self.assertRaises(ValueError):
                validate_request({**raw, 'preset': preset, **extras})
