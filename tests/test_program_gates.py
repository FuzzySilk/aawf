from tests.validation_fixtures import inspection_checks
import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from aawf import Controller, Task
from aawf.sandbox import enable_program_workflow, source_snapshot, validate_required_files
from aawf.store import Store
from aawf.tools import FileWorkspace, PolicyDenied, Registry
from tests.test_runtime import IdleProvider

class ProgramGateTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_mode_guidance_completes_with_current_manifest_and_tests(self):
        from dataclasses import replace
        from aawf.models import Features
        self.c.task = replace(self.c.task, features=Features(mode='single', verification=False),
                              require_verification=False)
        self.assertIn('run_tests', self.c.context_provider(self.root)['next_step'])
        self.passed_tests(self.root)
        guidance = self.c.context_provider(self.root)
        self.assertFalse(guidance['independent_verification_required'])
        self.assertIn('Publish a final program manifest', guidance['next_step'])
        self.assertNotIn('Then request verification', guidance['next_step'])
        candidate = self.candidate()
        self.assertIn('complete_agent', self.c.context_provider(self.root)['next_step'])
        with self.assertRaises(PolicyDenied):
            self.reviewer(candidate)
        # Single mode still rejects stale source/tests rather than bypassing build gates.
        self.files.write('app.py', 'print(2)')
        with self.assertRaises(PolicyDenied):
            await self.c._complete(self.root, 'done', [candidate['id']])
        self.passed_tests(self.root)
        fresh = self.candidate()
        await self.c._complete(self.root, 'done', [fresh['id']])
        self.assertIsNotNone(self.c.final)
        self.assertEqual(self.c.final['artifacts'], [fresh['id']])
        self.assertEqual(self.store.records(self.c.id, 'verification'), [])

    async def test_required_files_cannot_be_omitted_from_truthful_manifest(self):
        self.c.task.context['required_files'] = ['app.py', 'cli.py', 'test_cli.py']
        enable_program_workflow(self.c, self.files)
        self.passed_tests(self.root)
        candidate = self.candidate()
        with self.assertRaisesRegex(PolicyDenied, 'cli.py'):
            self.reviewer(candidate)
        self.assertIn('cli.py', self.c.context_provider(self.root)['missing_deliverables'])
        self.assertIn('test_cli.py', self.c.acceptance(self.c.task, [self.c._artifact(candidate['id'])]))
        self.assertEqual(len(self.c.agents), 1)
        self.files.write('cli.py', '# implementation')
        self.files.write('test_cli.py', '# test')
        self.passed_tests(self.root)
        self.reviewer(self.candidate())

    async def test_required_file_request_validation(self):
        from aawf.gui import validate_request
        request = {'request_id': 'requiredfiles', 'objective': 'Build', 'python_sandbox': True,
                   'required_files': ['src/app.py', 'README.md']}
        self.assertEqual(validate_request(request)[2].context['required_files'], request['required_files'])
        for value in ['app.py', [None], ['../app.py'], ['/app.py'], ['.env'], ['x//y'],
                      ['A.py', 'a.py'], ['x', 'x/y'], ['CON.py'], ['x\\y'], ['a.py.'], ['x:*'], ['.git/a']]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_required_files(value)
        with self.assertRaisesRegex(ValueError, 'build mode'):
            validate_request({**request, 'python_sandbox': False})
    async def test_direct_file_transport_still_enforces_permissions_and_dispatches_once(self):
        import copy
        import json
        from aawf.providers import OpenAIProvider
        from tests.test_action_protocol import response
        provider = OpenAIProvider('test', 1, 1, api_key='not-a-real-key')
        content = 'value = "a\\nb"\n# Unicode: café\n'
        data = response(output=[dict(type='function_call', name='aawf_write_file',
                                    arguments=json.dumps(dict(path='new.py', content=content)))])
        decision = provider._parse_response(data)
        await self.c.dispatch(self.root, decision.action, decision.arguments)
        self.assertEqual(self.files.read('new.py'), content)
        writes = [e for e in self.store.events(self.c.id) if e['event_type'] == 'TOOL_COMPLETED' and e['payload'].get('tool') == 'write_file']
        self.assertEqual(len(writes), 1)
        duplicate = copy.deepcopy(data)
        duplicate['output'].append(copy.deepcopy(duplicate['output'][0]))
        from aawf.providers import ProviderError
        with self.assertRaises(ProviderError):
            provider._parse_response(duplicate)
        decision.arguments['arguments']['path'] = '../escape.py'
        with self.assertRaises(PolicyDenied):
            await self.c.dispatch(self.root, decision.action, decision.arguments)
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.files = FileWorkspace(Path(self.tmp.name) / 'files')
        for path, content in {'app.py': 'print(1)', 'test_app.py': '# fixture', 'README.md': 'Instructions'}.items():
            self.files.write(path, content)
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.c = Controller(Task('Build and independently review a program'), IdleProvider(), self.store,
                            tools=Registry(self.files.tools()))
        self.c.started = time.monotonic()
        self.root = self.c._new_agent('Build', role='lead')
        self.c.root_id = self.root.id
        enable_program_workflow(self.c, self.files)
    async def asyncTearDown(self):
        for runner in self.c.runners.values():
            runner.cancel()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()
    def candidate(self, names=None):
        files, _, digest = source_snapshot(self.files.root)
        return self.c._publish(self.root, 'program', 'Candidate', {
            'source_snapshot_sha256': digest, 'filenames': list(files) if names is None else names})
    def passed_tests(self, agent, pattern='test*.py'):
        self.c.emit('TOOL_COMPLETED', {'tool': 'run_tests', 'result': {
            'success': True, 'snapshot_sha256': source_snapshot(self.files.root)[2],
            'test_selection': {'start_directory': '.', 'pattern': pattern}}}, agent)
        if agent.role == 'verifier':
            self.c.emit('TOOL_COMPLETED', {'tool': 'run_check', 'result': {'success': True, 'snapshot_sha256': source_snapshot(self.files.root)[2]}}, agent)
    def reviewer(self, artifact):
        return self.c.agents[self.c._verify(self.root, artifact['id'])['agent_id']]
    def evidence(self, reviewer):
        return self.c._publish(reviewer, 'review', 'Evidence', 'Independent inspection')['id']
    async def test_false_missing_duplicate_and_invalid_manifest_files_denied_before_spawn(self):
        self.passed_tests(self.root)
        for names in [[], ['app.py'], ['app.py', 'test_app.py', 'README.md', 'invented.py'],
                      ['app.py', 'test_app.py', 'README.md', 'app.py'], [None], 'app.py']:
            with self.subTest(names=names), self.assertRaisesRegex(PolicyDenied, 'filenames'):
                self.reviewer(self.candidate(names))
        self.assertEqual(len(self.c.agents), 1)
        workflow = self.c.context_provider(self.root)
        self.assertIn('Publish a final program manifest', workflow['next_step'])
        self.assertEqual(workflow['manifest_template']['filenames'], list(source_snapshot(self.files.root)[0]))
    async def test_focused_tests_are_not_full_suite_evidence(self):
        candidate = self.candidate()
        self.passed_tests(self.root, 'test_app.py')
        with self.assertRaisesRegex(PolicyDenied, 'No passing execution'):
            self.reviewer(candidate)
        self.passed_tests(self.root)
        reviewer = self.reviewer(candidate)
        self.passed_tests(reviewer, 'test_app.py')
        with self.assertRaisesRegex(PolicyDenied, 'yourself'):
            evidence_id = self.evidence(reviewer)
            self.c._report(reviewer, 'passed', ['fine'], [evidence_id], criterion_checks=inspection_checks(self.c.task, [evidence_id]))
    async def test_actual_current_reads_required_and_rechecked_at_completion(self):
        self.passed_tests(self.root)
        candidate = self.candidate()
        reviewer = self.reviewer(candidate)
        self.passed_tests(reviewer)
        evidence = self.evidence(reviewer)
        with self.assertRaisesRegex(PolicyDenied, 'Files still unread'):
            self.c._report(reviewer, 'passed', ['claimed inspection'], [evidence], criterion_checks=inspection_checks(self.c.task, [evidence]))
        for path in source_snapshot(self.files.root)[0]:
            await self.c._tool(reviewer, 'read_file', {'path': path})
        self.c._report(reviewer, 'passed', ['read and tested'], [evidence], criterion_checks=inspection_checks(self.c.task, [evidence]))
        await self.c._complete(self.root, 'done', [candidate['id']])
        self.assertIsNotNone(self.c.final)
        self.assertTrue(self.store.verify_integrity())
    async def test_republished_rejected_snapshot_cannot_buy_new_review(self):
        self.passed_tests(self.root)
        candidate = self.candidate()
        reviewer = self.reviewer(candidate)
        evidence_id = self.evidence(reviewer)
        self.c._report(reviewer, 'failed', ['Missing edge coverage'], [evidence_id], criterion_checks=inspection_checks(self.c.task, [evidence_id], status='failed'))
        for _ in range(2):
            with self.assertRaisesRegex(PolicyDenied, 'cannot erase'):
                self.reviewer(self.candidate())
        self.assertEqual(len(self.c.agents), 2)
        # Reconstruct the workflow as continuation does: rejection lives in the audit store.
        enable_program_workflow(self.c, self.files)
        with self.assertRaisesRegex(PolicyDenied, 'cannot erase'):
            self.reviewer(self.candidate())
        self.files.write('test_app.py', '# revised coverage')
        self.passed_tests(self.root)
        revised = self.candidate()
        producer_evidence = self.c._publish(self.root, 'repair_evidence', 'Coverage update', 'Added edge coverage')['id']
        report, rows = self.c.repair_workflow.obligations()
        self.c._record_repairs(self.root, revised['id'], report['id'], [
            {'criterion_id': row['criterion_id'], 'change_summary': 'Revised test coverage',
             'files': ['test_app.py'], 'evidence': [producer_evidence], 'tool_event_ids': []} for row in rows])
        fresh = self.reviewer(revised)
        context = self.c._context(fresh)
        self.assertNotIn('Missing edge coverage', str(context))
        self.assertEqual(context['verification_status'], [])
    async def test_unresolved_review_and_stale_read_cannot_pass_new_source(self):
        self.passed_tests(self.root)
        candidate = self.candidate()
        reviewer = self.reviewer(candidate)
        for path in source_snapshot(self.files.root)[0]:
            await self.c._tool(reviewer, 'read_file', {'path': path})
        self.files.write('app.py', 'print(2)')
        self.assertIn('app.py', self.c.context_provider.__self__.unread_files(reviewer, source_snapshot(self.files.root)[0]))
        evidence_id = self.evidence(reviewer)
        self.c._report(reviewer, 'unresolved', ['Source changed during inspection'], [evidence_id], criterion_checks=inspection_checks(self.c.task, [evidence_id], status='unverified'))
        self.files.write('app.py', 'print(1)')
        self.passed_tests(self.root)
        with self.assertRaisesRegex(PolicyDenied, 'cannot erase'):
            self.reviewer(self.candidate())
