import asyncio
import copy
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from aawf import Budget, Controller, Task
from aawf.budgets import BudgetExceeded
from aawf.continuation import load_checkpoint, restore_controller, save_checkpoint
from aawf.dependencies import environment
from aawf.sandbox import enable_program_workflow, source_snapshot
from aawf.store import Store
from aawf.tools import FileWorkspace, PolicyDenied, Registry, Tool
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks


class WorkerRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.files = FileWorkspace(Path(self.tmp.name) / 'files')
        self.files.write('README.md', 'Run tests.')
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.env = environment('stdlib', 'sha256:' + 'a' * 64)
        self.task = Task('Build', context={'python_sandbox': True, 'execution_environment': self.env},
                         budget=Budget(max_agents=8))
        self.normal_success = True
        def tests(start_directory='.', pattern='test*.py'):
            _, manifest, digest = source_snapshot(self.files.root)
            return {'success': self.normal_success, 'files': manifest, 'snapshot_sha256': digest,
                    'execution_environment': self.env, 'test_selection': {'start_directory': start_directory, 'pattern': pattern}}
        self.registry = Registry(self.files.tools() + [Tool('run_tests', 'Explicit unit-test double', tests),
                                                      Tool('run_check', 'Explicit unit-test double', lambda code: tests())])
        self.c = Controller(self.task, IdleProvider(), self.store, self.registry)
        self.c.started = time.monotonic()
        enable_program_workflow(self.c, self.files)
        self.root = self.agent('lead')
        self.c.root_id = self.root.id
        self.guard = self.c.program_delivery.program.worker_regressions
        self.executions = []
        self.preserved_success = True
        async def execute(baseline, files, env):
            self.executions.append((baseline['id'], copy.deepcopy(files)))
            digest = hashlib.sha256(json.dumps({**files, **baseline['tests']}, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
            return {'success': self.preserved_success, 'snapshot_sha256': digest, 'execution_environment': env,
                    'stderr': 'preserved assertion failed' if not self.preserved_success else ''}
        self.guard.execute = execute

    def agent(self, role, **kwargs):
        a = self.c._new_agent('Build', None if role == 'lead' else self.root, role=role, **kwargs)
        self.c.runners[a.id].cancel()
        return a

    async def asyncTearDown(self):
        for job in self.c.runners.values(): job.cancel()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    async def handoff(self, test_success=True):
        worker = self.agent('worker', files=['app.py', 'test_app.py'])
        for path, content in [('app.py', 'def value(): return 1\n'),
                              ('test_app.py', 'import unittest\nfrom app import value\nclass Tests(unittest.TestCase):\n def test_value(self): self.assertEqual(value(),1)\n')]:
            await self.c._tool(worker, 'write_file', {'path': path, 'content': content})
        self.normal_success = test_success
        await self.c._tool(worker, 'run_tests', {'pattern': 'test_app.py'})
        artifact = self.c._publish(worker, 'handoff', 'Tested module', 'Producer claims must not reach independent verifier')
        await self.c._complete(worker, 'Ready', [artifact['id']])
        self.normal_success = True
        return worker

    async def full(self, agent=None):
        return await self.c._tool(agent or self.root, 'run_tests', {})

    async def reviewer(self):
        artifact = self.c.program_delivery.publish(self.root, 'Candidate', 'Ready')
        reviewer = self.c.agents[self.c._verify(self.root, artifact['id'])['agent_id']]
        self.c.runners[reviewer.id].cancel()
        return artifact, reviewer

    async def test_preserved_bytes_survive_rewrite_and_rerun_before_review(self):
        await self.handoff()
        baseline = self.guard.baselines()[0]
        original = baseline['tests']['test_app.py']
        self.files.write('test_app.py', 'import unittest\n# rewritten\n')
        self.assertEqual(self.guard.baselines()[0]['tests']['test_app.py'], original)
        with self.assertRaisesRegex(PolicyDenied, 'run_tests'):
            self.c.program_delivery.publish(self.root, 'Premature', 'No full suite yet')
        before = self.c.ledger.tool_calls
        await self.full()
        self.assertEqual(self.c.ledger.tool_calls, before + 2)
        self.assertTrue(self.guard.gate(self.root))
        self.assertEqual(self.guard.rows(self.root)[0]['changed_tests'], ['test_app.py'])
        artifact, reviewer = await self.reviewer()
        self.assertIsNone(self.guard.rows(reviewer)[0]['execution'])
        self.assertNotIn('Producer claims', str(self.guard.context(reviewer)))
        self.assertIsNot(self.guard.gate(reviewer), True)
        await self.full(reviewer)
        self.assertIs(self.guard.gate(reviewer), True)
        self.assertEqual(len(self.executions), 2)

    async def test_failed_or_unselected_worker_tests_are_not_certified(self):
        await self.handoff(False)
        self.assertEqual(self.guard.baselines(), [])
        self.assertTrue(any(e['event_type'] == 'WORKER_TEST_CAPTURE_UNAVAILABLE' for e in self.store.events(self.c.id)))
        await self.full()
        self.assertEqual(self.executions, [])

    async def test_cache_and_source_invalidation_and_budget(self):
        await self.handoff()
        await self.full()
        await self.full()
        self.assertEqual(len(self.executions), 1)
        self.files.write('README.md', 'New candidate')
        self.assertIsNot(self.guard.gate(self.root), True)
        self.c.ledger.tool_calls = self.c.task.budget.max_tool_calls
        with self.assertRaises(BudgetExceeded): await self.guard.evaluate(self.root)
        self.assertEqual(len(self.executions), 1)

    async def test_wrong_execution_snapshot_and_source_race_are_unavailable(self):
        await self.handoff()
        async def wrong(*args):
            return {'success': True, 'snapshot_sha256': 'forged', 'execution_environment': self.env}
        self.guard.execute = wrong
        await self.full()
        self.assertEqual(self.guard.rows(self.root)[0]['execution']['status'], 'unavailable')
        self.assertIsNot(self.guard.gate(self.root, review_admission=True), True)
        async def changed(baseline, files, env):
            digest = hashlib.sha256(json.dumps({**files, **baseline['tests']}, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
            self.files.write('app.py', 'def value(): return 99\n')
            return {'success': True, 'snapshot_sha256': digest, 'execution_environment': env}
        self.guard.execute = changed
        await self.full()
        self.assertIsNot(self.guard.gate(self.root, review_admission=True), True)
        self.assertEqual(self.store.records(self.c.id, 'worker_regression')[-1]['status'], 'unavailable')

    async def test_stale_full_suite_does_not_launch_preserved_execution(self):
        await self.handoff()
        original = self.registry.get('run_tests').handler
        def stale():
            result = original()
            self.files.write('app.py', 'def value(): return 99\n')
            return result
        self.registry._tools['run_tests'] = Tool('run_tests', 'Explicit stale-result test double', stale)
        await self.full()
        self.assertEqual(self.executions, [])

    async def test_cancellation_records_interruption_without_acceptance(self):
        await self.handoff()
        async def cancelled(*args): raise asyncio.CancelledError()
        self.guard.execute = cancelled
        with self.assertRaises(asyncio.CancelledError): await self.full()
        self.assertEqual(self.guard.rows(self.root)[0]['execution']['status'], 'interrupted')

    async def test_explicit_review_requires_independent_reads_checks_and_evidence(self):
        await self.handoff()
        baseline = self.guard.baselines()[0]
        self.files.write('test_app.py', 'import unittest\n# corrected expectation in real workflow\n')
        self.preserved_success = False
        await self.full()
        # A recorded failure can be reviewed, but cannot silently pass.
        artifact, reviewer = await self.reviewer()
        await self.full(reviewer)
        own = self.c._publish(reviewer, 'review', 'Contract analysis', 'Original expectation conflicts with task')
        args = {'baseline_id': baseline['id'], 'rationale': 'Reviewed original expectation against the task contract.', 'evidence': [own['id']]}
        with self.assertRaises(PolicyDenied): await self.c.dispatch(self.root, 'review_test_change', args)
        with self.assertRaisesRegex(PolicyDenied, 'Read all original'):
            await self.c.dispatch(reviewer, 'review_test_change', args)
        first = await self.c.dispatch(reviewer, 'read_worker_test', {'baseline_id': baseline['id'], 'path': 'test_app.py', 'limit': 10})
        with self.assertRaises(PolicyDenied): await self.c.dispatch(reviewer, 'review_test_change', args)
        await self.c.dispatch(reviewer, 'read_worker_test', {'baseline_id': baseline['id'], 'path': 'test_app.py', 'offset': first['next_offset']})
        for path in self.files.list_files()['files']:
            await self.c._tool(reviewer, 'read_file', {'path': path})
        await self.c._tool(reviewer, 'run_check', {'code': 'assert True'})
        decision = await self.c.dispatch(reviewer, 'review_test_change', args)
        self.assertEqual(decision['status'], 'test_expectation_reviewed_not_program_approval')
        self.assertFalse(self.c._verified(artifact['id']))
        self.c._report(reviewer, 'passed', ['Checked'], [own['id']], criterion_checks=inspection_checks(self.task, [own['id']]))
        await self.c._complete(self.root, 'Done', [artifact['id']])
        self.assertIsNotNone(self.c.final)
        self.files.write('app.py', 'def value(): return 2\n')
        self.assertIsNot(self.guard.gate(reviewer), True)

    async def test_failing_original_tests_block_verdict_without_explicit_decision(self):
        await self.handoff()
        self.preserved_success = False
        await self.full()
        _, reviewer = await self.reviewer()
        await self.full(reviewer)
        for path in self.files.list_files()['files']:
            await self.c._tool(reviewer, 'read_file', {'path': path})
        await self.c._tool(reviewer, 'run_check', {'code': 'assert True'})
        own = self.c._publish(reviewer, 'review', 'Evidence', 'Claim pass')
        with self.assertRaisesRegex(PolicyDenied, 'Original worker regressions failed'):
            self.c._report(reviewer, 'passed', ['Claim'], [own['id']], criterion_checks=inspection_checks(self.task, [own['id']]))

    async def test_continuation_keeps_baselines_and_cached_results_without_execution(self):
        await self.handoff()
        await self.full()
        for job in self.c.runners.values(): job.cancel()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        save_checkpoint(self.c, SimpleNamespace(status='paused', elapsed_time=1))
        state = load_checkpoint(self.store, self.c.id)
        restored = Controller(self.task, IdleProvider(), self.store, self.registry)
        restore_controller(restored, state, self.task.budget)
        enable_program_workflow(restored, self.files)
        guard = restored.program_delivery.program.worker_regressions
        self.assertEqual(guard.baselines(), self.guard.baselines())
        self.assertIs(guard.gate(restored.agents[self.root.id]), True)
        async def never(*args): raise AssertionError('Cached result must not execute again')
        guard.execute = never
        await guard.evaluate(restored.agents[self.root.id])
        self.assertTrue(self.store.verify_integrity())

    async def test_preserved_reads_honor_permissions_ranges_and_role(self):
        worker = await self.handoff()
        baseline = self.guard.baselines()[0]
        args = {'baseline_id': baseline['id'], 'path': 'test_app.py'}
        with self.assertRaises(PolicyDenied): await self.c.dispatch(worker, 'read_worker_test', args)
        self.root.tools = tuple(n for n in self.root.tools if n != 'read_file')
        with self.assertRaises(PolicyDenied): await self.c.dispatch(self.root, 'read_worker_test', args)
        self.root.tools = (*self.root.tools, 'read_file')
        for update in ({'path': '../test_app.py'}, {'offset': -1}, {'limit': 20000}, {'offset': True}):
            with self.assertRaises(ValueError): await self.c.dispatch(self.root, 'read_worker_test', {**args, **update})
        value = await self.c.dispatch(self.root, 'read_worker_test', args)
        self.assertEqual(value['content'], baseline['tests']['test_app.py'])

    async def test_historical_handoff_without_baseline_is_not_reinterpreted(self):
        self.store.put(self.c.id, 'file_handoff', {'id': 'old_worker', 'from': 'old_worker',
            'to': self.root.id, 'files': {'test_legacy.py': 'unknown'}, 'artifact_ids': []}, 'FILE_HANDOFF_RECORDED')
        self.assertEqual(self.guard.baselines(), [])
        self.assertIs(self.guard.gate(self.root), True)
        await self.guard.evaluate(self.root)
        self.assertEqual(self.executions, [])

    def test_provider_advertises_test_review_only_to_program_verifiers(self):
        from aawf.providers import OpenAIProvider
        provider = OpenAIProvider('fixture', 1, 1, api_key='unused')
        for role, mode, expected in [('lead', 'python_program', False), ('verifier', 'python_program', True),
                                     ('worker', 'python_program', False), ('verifier', 'research', False)]:
            payload = provider._payload({'agent': {'role': role}, 'host_workflow': {'mode': mode}}, 100)
            schema = next(t for t in payload['tools'] if t['name'] == 'aawf_action')['parameters']
            self.assertEqual('review_test_change' in schema['properties']['action']['enum'], expected)
