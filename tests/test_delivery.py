import asyncio
import json
import unittest
from dataclasses import replace
from types import SimpleNamespace

from aawf import Controller
from aawf.continuation import save_checkpoint, load_checkpoint, restore_controller
from aawf.providers import OpenAIProvider, ProviderError
from aawf.sandbox import enable_program_workflow, source_snapshot
from aawf.tools import PolicyDenied, Registry
from tests import test_program_gates as gates
from tests.test_action_protocol import response
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = gates.ProgramGateTests.asyncSetUp
    asyncTearDown = gates.ProgramGateTests.asyncTearDown
    passed_tests = gates.ProgramGateTests.passed_tests
    candidate = gates.ProgramGateTests.candidate
    reviewer = gates.ProgramGateTests.reviewer
    evidence = gates.ProgramGateTests.evidence

    async def publish(self, title='Finished program'):
        return await self.c.dispatch(self.root, 'publish_program', {'title': title, 'summary': 'Implementation, tests and usage instructions.'})

    async def approve(self, artifact):
        reviewer = self.reviewer(artifact)
        self.passed_tests(reviewer)
        for path in source_snapshot(self.files.root)[0]:
            await self.c._tool(reviewer, 'read_file', {'path': path})
        evidence = self.evidence(reviewer)
        self.c._report(reviewer, 'passed', ['Independent inspection and execution'], [evidence],
                       criterion_checks=inspection_checks(self.c.task, [evidence]))
        return reviewer

    def delivery(self):
        return self.c.context_provider(self.root)['delivery']

    async def test_accounted_program_requires_current_tests_and_review(self):
        import time
        from tests.test_communication import team
        task = replace(team(), context={'swarm_exchange': 'autonomous', 'swarm_completion': 'accounted',
                                        'python_sandbox': True, 'required_files': ['app.py']})
        for runner in self.c.runners.values():
            runner.cancel()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        self.c = c = Controller(task, IdleProvider(), self.store, tools=Registry(self.files.tools()))
        c.started = time.monotonic()
        self.root = c._new_agent('Build', role='lead')
        c.root_id = self.root.id
        enable_program_workflow(c, self.files)
        a, b = [c._new_agent('Inspect', self.root, fixed_worker_number=n) for n in (1, 2)]
        for runner in c.runners.values():
            runner.cancel()
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        a.turns_used = b.turns_used = 1
        await c._tool(a, 'write_file', {'path': 'app.py', 'content': 'print(0)'})
        with self.assertRaises(PolicyDenied):
            await c._tool(self.root, 'write_file', {'path': 'app.py', 'content': 'overwrite'})
        c._send(a, self.root.id, 'The observed failure affects retries.')
        c._block(a, 'Cannot implement this branch')
        with self.assertRaises(PolicyDenied):
            await c._tool(b, 'write_file', {'path': 'app.py', 'content': 'overwrite'})
        with self.assertRaisesRegex(PolicyDenied, 'KEEP'):
            await c._tool(self.root, 'write_file', {'path': 'app.py', 'content': ' KEEP\n'})
        self.assertEqual(self.files.read('app.py'), 'print(0)')
        self.assertEqual(c.file_ownership.state()['owners']['app.py'], a.id)
        await c._tool(self.root, 'edit_file', {'path': 'app.py', 'old_text': '0', 'new_text': '1'})
        self.assertEqual(c.file_ownership.state()['owners']['app.py'], self.root.id)
        self.assertEqual(sum(e['event_type'] == 'STOPPED_FILE_RECLAIMED' for e in self.store.events(c.id)), 1)
        finding = c._publish(b, 'finding', 'Evidence', 'Inspected source')
        await c._complete(b, 'done', [finding['id']])
        self.assertIn(a.id, c.exchange.exceptions())
        with self.assertRaises(PolicyDenied):
            await self.publish()
        self.passed_tests(self.root)
        candidate = await self.publish()
        args = {'artifact_id': candidate['id'], 'summary': 'Done'}
        with self.assertRaises(PolicyDenied):
            await c.dispatch(self.root, 'complete_program', args)
        await self.approve(candidate)
        self.files.write('app.py', 'print(2)')
        with self.assertRaises(PolicyDenied):
            await c.dispatch(self.root, 'complete_program', args)
        self.files.write('app.py', 'print(1)')
        await c.dispatch(self.root, 'complete_program', args)
        self.assertEqual(c.final['artifacts'], [candidate['id']])
        self.assertEqual(a.status, 'blocked')

    async def test_reviewed_summary_requires_independent_program_review(self):
        from aawf.gui import validate_request
        from examples.import_handoff_repair import request
        config = request(1.25)
        task = validate_request(config)[2]
        self.assertTrue(task.context['reviewed_program_summary'])
        self.assertEqual(task.organization.worker_slots, 0)
        for fields in ({'reviewed_program_summary': 'yes'}, {'python_sandbox': False},
                       {'mode': 'single', 'organization': None}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                validate_request({**config, **fields})

    async def test_reviewed_summary_requires_execution_and_cannot_drift_after_review(self):
        from dataclasses import replace
        from aawf.delivery import program_schema
        self.c.task = replace(self.c.task, context={'python_sandbox': True, 'reviewed_program_summary': True})
        self.passed_tests(self.root)
        artifact = await self.publish()
        reviewer = self.reviewer(artifact)
        snapshot = self.c._context(reviewer, deliver_messages=False)['snapshot']
        self.assertNotIn('summary', snapshot['artifact']['content'])
        lookup = snapshot['read_proposed_summary']
        self.assertEqual(lookup['arguments'], {'artifact_ids': [artifact['id']]})
        self.passed_tests(reviewer)
        for path in source_snapshot(self.files.root)[0]:
            await self.c._tool(reviewer, 'read_file', {'path': path})
        evidence = self.evidence(reviewer)
        checks = inspection_checks(self.c.task, [evidence])
        with self.assertRaisesRegex(PolicyDenied, 'Read the assigned program artifact'):
            self.c._report(reviewer, 'passed', ['Reviewed'], [evidence], criterion_checks=checks)
        returned = await self.c.dispatch(reviewer, lookup['action'], lookup['arguments'])
        self.assertEqual(returned['artifacts'][0]['content']['summary'], artifact['content']['summary'])
        with self.assertRaisesRegex(PolicyDenied, 'run_check'):
            self.c._report(reviewer, 'passed', ['Reviewed'], [evidence], criterion_checks=checks)
        event = next(e for e in self.store.events(self.c.id) if e['agent_id'] == reviewer.id
                     and e['event_type'] == 'TOOL_COMPLETED' and e['payload']['tool'] == 'run_check')
        checks[-1].update(method='execution', tool_event_ids=[event['event_id']])
        self.c._report(reviewer, 'passed', ['Reviewed'], [evidence], criterion_checks=checks)
        original = artifact['content']['summary']
        context = {'task': {'context': self.c.task.context}, 'host_workflow': {'delivery': self.delivery()}}
        schema = program_schema('complete_program', context)
        self.assertEqual(schema['required'], ['artifact_id'])
        self.assertNotIn(original, json.dumps(schema))
        provider = OpenAIProvider('fixture', 1, 1, api_key='offline')
        def choose(ref):
            return provider._parse_response(response(output=[
                {'type': 'function_call', 'name': 'aawf_complete_program',
                 'arguments': json.dumps({'artifact_id': ref})}]), context)
        with self.assertRaises(ProviderError):
            choose('unreviewed')
        decision = choose(artifact['id'])
        self.assertEqual(decision.arguments['summary'], original)
        for action, selected in [('complete_agent', {'artifacts': [artifact['id']]}),
                                 ('complete_program', {'artifact_id': artifact['id']})]:
            with self.assertRaisesRegex(PolicyDenied, 'exact reviewed summary'):
                await self.c.dispatch(self.root, action, {**selected, 'summary': 'Unreviewed new claim'})
            self.assertIsNone(self.c.final)
        await self.c.dispatch(self.root, decision.action, decision.arguments)
        self.assertEqual(self.c.final['summary'], original)

    async def test_host_metadata_references_real_full_execution_and_reuses_identical_publication(self):
        self.passed_tests(self.root)
        artifact = await self.publish()
        files, _, digest = source_snapshot(self.files.root)
        self.assertEqual(artifact['content']['filenames'], list(files))
        self.assertEqual(artifact['content']['source_snapshot_sha256'], digest)
        event = next(e for e in self.store.events(self.c.id)
                     if e['event_id'] == artifact['content']['test_execution']['tool_event_id'])
        self.assertEqual(event['event_type'], 'TOOL_COMPLETED')
        self.assertEqual(event['agent_id'], self.root.id)
        again = await self.publish()
        self.assertEqual(artifact['id'], again['id'])
        self.assertTrue(again['reused'])
        self.assertEqual(len(self.store.records(self.c.id, 'artifact')), 1)
        self.assertEqual(self.store.records(self.c.id, 'verification'), [])
        self.assertIsNone(self.c.final)
        self.assertEqual(self.delivery()['eligible_artifact_ids'], [])
        self.assertTrue(self.store.verify_integrity())

    async def test_publication_requires_current_full_tests_and_all_files(self):
        with self.assertRaisesRegex(PolicyDenied, 'No passing execution'):
            await self.publish()
        self.passed_tests(self.root, 'test_app.py')
        with self.assertRaises(PolicyDenied): await self.publish()
        self.passed_tests(self.root)
        self.files.write('app.py', 'print(2)')
        with self.assertRaises(PolicyDenied): await self.publish()
        self.passed_tests(self.root)
        self.c.emit('TOOL_COMPLETED', {'tool': 'run_tests', 'result': {
            'success': False, 'snapshot_sha256': source_snapshot(self.files.root)[2],
            'test_selection': {'start_directory': '.', 'pattern': 'test*.py'}}}, self.root)
        with self.assertRaises(PolicyDenied): await self.publish()
        self.passed_tests(self.root)
        self.c.task.context['required_files'] = ['missing.py']
        enable_program_workflow(self.c, self.files)
        with self.assertRaisesRegex(PolicyDenied, 'missing.py'): await self.publish()
        self.assertEqual(self.store.records(self.c.id, 'artifact'), [])

    async def test_roles_host_enablement_and_active_agents_cannot_be_bypassed(self):
        self.passed_tests(self.root)
        worker = self.c._new_agent('Work', self.root)
        with self.assertRaisesRegex(PolicyDenied, 'Wait for active'): await self.publish()
        for action, args in [('publish_program', {'title': 'X', 'summary': 'X'}),
                             ('complete_program', {'artifact_id': 'artifact_fake', 'summary': 'X'})]:
            with self.assertRaisesRegex(PolicyDenied, 'Only the program lead'):
                await self.c.dispatch(worker, action, args)
        worker.status = 'completed'
        artifact = await self.publish()
        reviewer = self.reviewer(artifact)
        self.assertEqual(self.c.context_provider(reviewer)['delivery'], {})
        with self.assertRaisesRegex(PolicyDenied, 'Only the program lead'):
            await self.c.dispatch(reviewer, 'publish_program', {'title': 'X', 'summary': 'X'})
        self.c.program_delivery = None
        with self.assertRaisesRegex(PolicyDenied, 'host-enabled'):
            await self.publish()

    async def test_only_exact_reviewed_id_is_eligible_and_completion_rechecks_source(self):
        self.passed_tests(self.root)
        reviewed = await self.publish()
        await self.approve(reviewed)
        duplicate = await self.publish('Another publication')
        self.assertNotEqual(reviewed['id'], duplicate['id'])
        self.assertEqual(self.delivery()['eligible_artifact_ids'], [reviewed['id']])
        with self.assertRaises(PolicyDenied):
            await self.c.dispatch(self.root, 'complete_program', {'artifact_id': duplicate['id'], 'summary': 'Done'})
        self.files.write('app.py', 'print(42)')
        self.assertEqual(self.delivery()['eligible_artifact_ids'], [])
        with self.assertRaises(PolicyDenied):
            await self.c.dispatch(self.root, 'complete_program', {'artifact_id': reviewed['id'], 'summary': 'Done'})
        self.files.write('app.py', 'print(1)')
        result = await self.c.dispatch(self.root, 'complete_program', {'artifact_id': reviewed['id'], 'summary': 'Done'})
        self.assertEqual(result['artifacts'], [reviewed['id']])
        self.assertTrue(self.store.verify_integrity())

    async def test_active_agents_and_disputes_remove_eligibility(self):
        self.passed_tests(self.root)
        artifact = await self.publish()
        await self.approve(artifact)
        worker = self.c._new_agent('Additional investigation', self.root)
        self.assertEqual(self.delivery()['eligible_artifact_ids'], [])
        worker.status = 'completed'
        claim = self.c._claim(self.root, 'First claim')
        self.c._claim(self.root, 'Conflicting claim', contradictions=[claim['id']])
        self.assertIn('disputed', str(self.delivery()['candidates'][0]['blockers']))
        with self.assertRaisesRegex(PolicyDenied, 'disputed'):
            await self.c.dispatch(self.root, 'complete_program', {'artifact_id': artifact['id'], 'summary': 'Done'})

    async def test_rejection_and_repair_notes_are_not_bypassed(self):
        self.passed_tests(self.root)
        artifact = await self.publish()
        reviewer = self.reviewer(artifact)
        evidence = self.evidence(reviewer)
        self.c._report(reviewer, 'failed', ['Missing edge coverage'], [evidence],
                       criterion_checks=inspection_checks(self.c.task, [evidence], status='failed'))
        with self.assertRaisesRegex(PolicyDenied, 'cannot erase'): await self.publish()
        self.files.write('test_app.py', '# changed coverage')
        self.passed_tests(self.root)
        revision = await self.publish()
        with self.assertRaisesRegex(PolicyDenied, 'repair notes'): self.reviewer(revision)
        self.assertEqual(self.delivery()['eligible_artifact_ids'], [])

    async def test_single_mode_and_custom_acceptance_still_enforced(self):
        self.c.task = replace(self.c.task, require_verification=False,
                              features=replace(self.c.task.features, mode='single', verification=False))
        self.passed_tests(self.root)
        artifact = await self.publish()
        self.assertEqual(self.delivery()['eligible_artifact_ids'], [artifact['id']])
        self.c.acceptance = lambda task, artifacts: 'Additional host requirement'
        with self.assertRaisesRegex(PolicyDenied, 'Additional host requirement'):
            await self.c.dispatch(self.root, 'complete_program', {'artifact_id': artifact['id'], 'summary': 'Done'})
        self.assertIsNone(self.c.final)

    async def test_continuation_preserves_publication_id_without_replaying_side_effects(self):
        self.passed_tests(self.root)
        artifact = await self.publish()
        self.c.request_pause()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        cost = self.c.ledger.totals(self.root.id)['external_cost']
        save_checkpoint(self.c, SimpleNamespace(elapsed_time=1, status='paused'))
        state = load_checkpoint(self.store, self.c.id)
        restored = Controller(self.c.task, IdleProvider(), self.store, Registry(self.files.tools()))
        restore_controller(restored, state, self.c.task.budget)
        enable_program_workflow(restored, self.files)
        again = restored.program_delivery.publish(restored.agents[self.root.id], artifact['title'], artifact['content']['summary'])
        self.assertEqual(again['id'], artifact['id'])
        self.assertTrue(again['reused'])
        self.assertEqual(len(self.store.records(self.c.id, 'artifact')), 1)
        self.assertEqual(restored.ledger.totals(self.root.id)['external_cost'], cost)
        self.assertTrue(self.store.verify_integrity())


class DeliveryProtocolTests(unittest.TestCase):
    def setUp(self):
        self.p = OpenAIProvider('test-model', 2, 8, api_key='not-a-real-key')
        self.context = {'agent': {'role': 'lead'}, 'host_workflow': {'mode': 'python_program',
            'completion_scope': 'final_project', 'delivery': {'eligible_artifact_ids': ['artifact_passed']}}}

    def parse(self, action, args, native=True):
        return self.p._parse_response(response(output=[{'type': 'function_call',
            'name': 'aawf_' + action if native else 'aawf_action',
            'arguments': json.dumps(args if native else {'action': action, 'arguments_json': json.dumps(args)})}]))

    def test_typed_schema_scoped_to_program_lead_and_visible_eligible_ids(self):
        tools = self.p._payload(self.context, 2048)['tools']
        complete = next(t for t in tools if t['name'] == 'aawf_complete_program')
        self.assertEqual(complete['parameters']['properties']['artifact_id']['enum'], ['artifact_passed'])
        for t in tools:
            self.assertTrue(t['strict'])
            self.assertFalse(t['parameters']['additionalProperties'])
            self.assertEqual(set(t['parameters']['properties']), set(t['parameters']['required']))
        for context in ({}, {'agent': {'role': 'lead'}}, {**self.context, 'agent': {'role': 'worker'}},
                        {**self.context, 'agent': {'role': 'verifier'}}):
            names = [t['name'] for t in self.p._payload(context, 2048)['tools']]
            self.assertNotIn('aawf_publish_program', names)
            self.assertNotIn('aawf_complete_program', names)

    def test_reviewed_delivery_history_preserves_rejected_text(self):
        previous = {'artifact_id': 'artifact_passed', 'summary': 'Different wording'}
        context = {**self.context, 'task': {'context': {'reviewed_program_summary': True}},
                   'recent_history': [{'action': 'complete_program', 'arguments': previous,
                                       'result': {'error': 'Summary differs from approved wording'}}]}
        history = self.p._payload(context, 2048)['input'][1]
        recorded = json.loads(history['arguments'])
        self.assertEqual(history['name'], 'aawf_action')
        self.assertEqual(json.loads(recorded['arguments_json']), previous)

    def test_native_and_wrapper_validation_usage_and_history(self):
        args = {'title': 'Small program', 'summary': 'Implemented with tests.'}
        for native in (True, False):
            decision = self.parse('publish_program', args, native)
            self.assertEqual(decision.arguments, args)
            self.assertEqual(decision.usage.tokens, 120)
            for bad in ({'title': 'X'}, {**args, 'filenames': ['invented.py']}, {**args, 'summary': []}, {**args, 'summary': ' '}):
                with self.subTest(native=native, bad=bad), self.assertRaises(ProviderError) as caught:
                    self.parse('publish_program', bad, native)
                self.assertEqual(caught.exception.usage.tokens, 120)
                self.assertIn(caught.exception.diagnostics['envelope_failure_category'], ('program_action_fields', 'program_action_text'))
        payload = self.p._payload({**self.context, 'recent_history': [
            {'action': 'publish_program', 'arguments': args, 'result': {'id': 'artifact_actual'}}]}, 2048)
        self.assertEqual(payload['input'][1]['name'], 'aawf_publish_program')
        self.assertEqual(json.loads(payload['input'][2]['output']), {'id': 'artifact_actual'})
        # Parsing cannot invent approval; host checks the explicit ID at dispatch.
        self.assertEqual(self.parse('complete_program', {'artifact_id': 'artifact_forged', 'summary': 'Done'}).action, 'complete_program')
