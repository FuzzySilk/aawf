"""Real isolated worker-handoff regression control; opt-in, never uses a model."""
import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path

from aawf import Budget, Controller, Task
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status
from aawf.store import Store
from aawf.tools import FileWorkspace, PolicyDenied, Registry
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks

GOOD = 'def normalize(service):\n if not isinstance(service,str): raise ValueError("service must be text")\n return service.strip()\n'
BAD = 'def normalize(service):\n return str(service).strip()\n'
ORIGINAL = ('import unittest\nfrom app import normalize\nclass Tests(unittest.TestCase):\n'
            ' def test_text(self): self.assertEqual(normalize(" api "),"api")\n'
            ' def test_type(self):\n  with self.assertRaises(ValueError): normalize(123)\n')
WEAK = ('import unittest\nfrom app import normalize\nclass Tests(unittest.TestCase):\n'
        ' def test_text(self): self.assertEqual(normalize(" api "),"api")\n')


@unittest.skipUnless(os.environ.get('AAWF_DOCKER_TESTS') == '1', 'Opt-in Docker integration')
class WorkerRegressionDockerTests(unittest.IsolatedAsyncioTestCase):
    async def test_lost_worker_assertion_blocks_false_approval_then_repair_completes(self):
        status = sandbox_status()
        self.assertTrue(status['ready'], status.get('message'))
        with tempfile.TemporaryDirectory() as directory:
            workspace = FileWorkspace(Path(directory) / 'files')
            workspace.write('README.md', 'Use normalize with text; reject other types. Run unittest discover.')
            env = status['execution_environment']
            store = Store(Path(directory) / 'trace.sqlite')
            task = Task('Normalize text services and reject non-strings', budget=Budget(max_agents=5),
                        context={'python_sandbox': True, 'execution_environment': env})
            c = Controller(task, IdleProvider(), store, Registry(workspace.tools() + DockerPython(workspace, env['image_id'], env).tools()))
            c.started = time.monotonic()
            enable_program_workflow(c, workspace)
            root = c._new_agent(task.objective, role='lead'); c.root_id = root.id
            c.runners[root.id].cancel()
            guard = c.program_delivery.program.worker_regressions
            async def write(agent, path, content):
                return await c._tool(agent, 'write_file', {'path': path, 'content': content})
            async def reviewer(candidate):
                agent = c.agents[c._verify(root, candidate['id'])['agent_id']]
                c.runners[agent.id].cancel()
                for path in workspace.list_files()['files']:
                    await c._tool(agent, 'read_file', {'path': path})
                await c._tool(agent, 'run_tests', {})
                await c._tool(agent, 'run_check', {'code': 'from app import normalize\nassert normalize(" api ")=="api"'})
                evidence = c._publish(agent, 'review', 'Independent checks', 'Checked current source and own execution')
                return agent, evidence
            try:
                worker = c._new_agent('Implement and test normalize', root, files=['app.py', 'test_app.py'])
                c.runners[worker.id].cancel()
                await write(worker, 'app.py', GOOD); await write(worker, 'test_app.py', ORIGINAL)
                self.assertTrue((await c._tool(worker, 'run_tests', {'pattern': 'test_app.py'}))['success'])
                handoff = c._publish(worker, 'handoff', 'Tested normalizer', 'Own suite passed')
                await c._complete(worker, 'Done', [handoff['id']])
                self.assertEqual(guard.baselines()[0]['tests']['test_app.py'], ORIGINAL)
                await write(root, 'app.py', BAD); await write(root, 'test_app.py', WEAK)
                self.assertTrue((await c._tool(root, 'run_tests', {}))['success'], 'The weakened submitted suite misses the bug')
                self.assertEqual(guard.rows(root)[0]['execution']['status'], 'failed')
                candidate = c.program_delivery.publish(root, 'Buggy integration', 'Needs review')
                verifier, evidence = await reviewer(candidate)
                self.assertEqual(guard.rows(verifier)[0]['execution']['status'], 'failed')
                checks = inspection_checks(task, [evidence['id']])
                with self.assertRaisesRegex(PolicyDenied, 'Original worker regressions failed'):
                    c._report(verifier, 'passed', ['Missed bug'], [evidence['id']], criterion_checks=checks)
                c._report(verifier, 'failed', ['Preserved type assertion fails'], [evidence['id']],
                          criterion_checks=inspection_checks(task, [evidence['id']], status='failed'))
                await write(root, 'app.py', GOOD)
                await c._tool(root, 'run_tests', {})
                self.assertEqual(guard.rows(root)[0]['execution']['status'], 'passed')
                fixed = c.program_delivery.publish(root, 'Repaired integration', 'Restored type validation')
                producer = c._publish(root, 'repair_evidence', 'Repair', 'Restored non-string rejection; original tests pass')
                report, obligations = c.repair_workflow.obligations()
                c.repair_workflow.record(root, fixed['id'], report['id'], [
                    {'criterion_id': row['criterion_id'], 'change_summary': 'Restored type validation', 'files': ['app.py'],
                     'evidence': [producer['id']], 'tool_event_ids': []} for row in obligations])
                fresh, evidence = await reviewer(fixed)
                self.assertEqual(guard.rows(fresh)[0]['execution']['status'], 'passed')
                c._report(fresh, 'passed', ['Regression repaired'], [evidence['id']],
                          criterion_checks=inspection_checks(task, [evidence['id']]))
                await c._complete(root, 'Completed', [fixed['id']])
                self.assertIsNotNone(c.final)
                self.assertEqual(workspace.read('test_app.py'), WEAK, 'Original tests run in a disposable overlay, not by modifying the submitted program')
                self.assertTrue(store.verify_integrity())
                self.assertEqual(c.ledger.totals(root.id)['external_cost'], 0)
            finally:
                for pending in c.runners.values(): pending.cancel()
                await asyncio.gather(*c.runners.values(), return_exceptions=True)
                store.close()
