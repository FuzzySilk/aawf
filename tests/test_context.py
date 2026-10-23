import asyncio
import copy
import json
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from aawf import Budget, Controller, Task
from aawf.context import focus_worker_context
from aawf.providers import OpenAIProvider
from aawf.sandbox import enable_program_workflow, source_snapshot
from aawf.store import Store, canonical
from aawf.tools import FileWorkspace, PolicyDenied, Registry
from tests.test_runtime import IdleProvider


class FocusedContextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'trace.sqlite')
        self.files = FileWorkspace(Path(self.temp.name) / 'files')
        self.c = Controller(Task('Build modules with a precise public contract', ('Keep interfaces compatible',),
            constraints=('Offline only',), context={'required_files': ['app.py'], 'custom_input': 'preserve me'},
            budget=Budget(max_agents=8)), IdleProvider(), self.store, Registry(self.files.tools()))
        self.c.started = time.monotonic()
        enable_program_workflow(self.c, self.files)
        self.lead = self.c._new_agent(self.c.task.objective, role='lead'); self.c.root_id = self.lead.id
        self.worker = self.c._new_agent('Implement app.py', self.lead, files=['app.py'])
        self.peer = self.c._new_agent('Implement peer.py', self.lead, files=['peer.py'])

    async def asyncTearDown(self):
        for job in self.c.runners.values(): job.cancel()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        self.store.close(); self.temp.cleanup()

    async def test_program_review_projection_omits_claim_but_preserves_canonical_artifact(self):
        content = {'host_assembled': True, 'summary': 'All regressions were delivered',
                   'filenames': ['app.py'], 'source_snapshot_sha256': 'abc'}
        artifact = self.c._publish(self.lead, 'program', 'Candidate', content)
        reviewer = self.c._new_agent('Review', self.lead, role='verifier', snapshot={'artifact': artifact},
                                    verification_target=artifact['id'])
        projected = self.c._context(reviewer)['snapshot']['artifact']['content']
        self.assertNotIn('summary', projected)
        self.assertEqual(projected['source_snapshot_sha256'], 'abc')
        self.assertEqual(projected['filenames'], ['app.py'])
        self.assertEqual(reviewer.snapshot['artifact']['content'], content)
        self.assertEqual(self.c._read(reviewer, query=artifact['id'])['artifacts'][0]['content'], content)
        from aawf.context import focus_verifier_context
        context = self.c._context(reviewer, focused=False)
        context['snapshot']['artifact']['type'] = 'research'
        self.assertEqual(focus_verifier_context(context), context, 'Prose can itself be the deliverable')

    async def test_source_inspections_keep_complete_current_reads_without_bypassing_read_gate(self):
        self.files.write('app.py', 'value = 1\n')
        self.files.write('test_app.py', '# Only one test\n')
        self.files.write('README.md', 'Known bug: old behavior\n')
        artifact = self.c._publish(self.lead, 'program', 'Candidate', {})
        reviewer = self.c._new_agent('Review', self.lead, role='verifier', verification_target=artifact['id'])
        def evidence(): return self.c._context(reviewer)['host_workflow']['source_inspections']
        await self.c._tool(self.lead, 'read_file', {'path': 'README.md'})
        self.assertEqual(evidence()['files'], [], 'Never inherit producer reads')
        for path in ('app.py', 'test_app.py', 'README.md'):
            await self.c._tool(reviewer, 'read_file', {'path': path})
        reviewer.history = []  # Evidence survives the bounded model history.
        rows = {r['path']: r for r in evidence()['files']}
        self.assertEqual(rows['test_app.py']['content'], '# Only one test\n')
        self.assertTrue(rows['test_app.py']['read_returned_complete_file'])
        self.files.write('README.md', 'Corrected\n')
        self.assertNotIn('README.md', [r['path'] for r in evidence()['files']])
        self.assertIn('README.md', self.c.program_delivery.program.unread_files(reviewer, source_snapshot(self.files.root)[0]))
        self.files.write('large.py', '# ' + '\u00e9' * 5000)
        await self.c._tool(reviewer, 'read_file', {'path': 'large.py'})
        rows = {r['path']: r for r in evidence()['files']}
        self.assertFalse(rows['large.py']['content_included'])
        self.assertNotIn('content', rows['large.py'])
        self.assertEqual(rows['large.py']['bytes'], 10002)
        self.assertLessEqual(sum(len(r.get('content', '').encode()) for r in rows.values()), 8000)
        self.assertTrue(self.store.verify_integrity())

    async def test_projection_keeps_contract_current_result_and_retrievable_interfaces(self):
        parent_artifact = self.c._publish(self.lead, 'interface', 'Public interfaces', 'app exports value')
        shared = self.c._publish(self.peer, 'interface', 'Needed interface', 'peer exports other')
        unrelated = self.c._publish(self.peer, 'note', 'Unrelated draft', 'draft')
        self.c._send(self.peer, self.worker.id, 'Use this interface', artifact_refs=[shared['id']])
        self.peer.summary = 'peer details ' * 1000
        old_source = '# older source\n' * 2000
        current_source = 'value = 1\n'
        self.worker.history = [dict(action='call_tool', tool='read_file', path='app.py', result=old_source),
            dict(action='call_tool', tool='read_file', path='app.py', result=current_source,
                 arguments={'name': 'read_file', 'arguments': {'path': 'app.py'}})]
        self.worker.last_result = current_source
        full = self.c._context(self.worker, deliver_messages=False, focused=False)
        before = copy.deepcopy(full)
        focused = focus_worker_context(full)
        self.assertEqual(full, before, 'Projection must not mutate canonical state')
        for name in ('objective', 'acceptance_criteria', 'constraints'):
            self.assertEqual(focused['task'][name], full['task'][name])
        for name in ('agent', 'snapshot', 'messages', 'recent_messages', 'tools', 'last_result', 'budget'):
            self.assertEqual(focused[name], full[name])
        self.assertEqual(focused['task']['context']['custom_input'], 'preserve me')
        self.assertEqual(focused['recent_history'][-1], full['recent_history'][-1])
        self.assertTrue(focused['recent_history'][0]['result']['context_omitted'])
        self.assertEqual({a['id'] for a in focused['artifact_index']}, {parent_artifact['id'], shared['id']})
        self.assertNotIn(unrelated['id'], str(focused['artifact_index']))
        self.assertLess(len(canonical(focused)), len(canonical(full)) // 2)
        self.assertEqual(self.worker.history[0]['result'], old_source)
        expanded = await self.c.dispatch(self.worker, 'read_context', {'sections': ['artifact_index', 'task', 'agents']})
        self.assertIn(unrelated['id'], str(expanded['artifact_index']))
        self.assertEqual(expanded['task']['context']['required_files'], ['app.py'])
        self.assertEqual(next(a for a in expanded['agents'] if a['id'] == self.peer.id)['summary'], self.peer.summary)
        self.assertEqual(self.c._read(self.worker, query=shared['id'])['artifacts'][0]['content'], 'peer exports other')
        self.assertEqual(len(self.c.mailboxes[self.worker.id]), 1, 'Expanded context must not consume messages')
        delivered = self.c._context(self.worker)
        self.assertEqual(len(delivered['messages']), 1)
        self.assertEqual(len(self.c._context(self.worker)['recent_messages']), 1)
        self.assertEqual(sum(e['event_type'] == 'MESSAGES_DELIVERED' for e in self.store.events(self.c.id)), 1)

    async def test_expansion_cannot_bypass_role_or_feature_filters(self):
        target = self.c._publish(self.lead, 'program', 'Candidate', {})
        secret = self.c._publish(self.peer, 'review', 'Unrelated peer reasoning', 'private-other-context')
        reviewer = self.c._new_agent('Review', self.lead, role='verifier', verification_target=target['id'])
        expanded = await self.c.dispatch(reviewer, 'read_context', {'sections': ['artifact_index', 'agents', 'verification_status', 'host_workflow']})
        self.assertEqual(expanded['agents'], [])
        self.assertEqual(expanded['verification_status'], [])
        self.assertNotIn(secret['id'], str(expanded))
        self.assertEqual(expanded['host_workflow']['file_ownership'], {'read_only': True})
        self.assertNotIn('context_profile', self.c._context(reviewer))
        self.assertNotIn('context_profile', self.c._context(self.lead))
        self.c.task = replace(self.c.task, features=replace(self.c.task.features, shared_workspace=False, agent_visibility=False))
        expanded = self.c._read_context(self.worker, ['artifact_index', 'agents'])
        self.assertEqual(expanded, {'artifact_index': [], 'agents': []})
        for invalid in ([], ['messages'], ['history'], ['task', 'task'], [42], 'task'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.c._read_context(self.worker, invalid)

    async def test_focused_payload_preserves_last_call_and_reserves_exact_payload_estimate(self):
        provider = OpenAIProvider('test-model', 1, 2, api_key='private-key')
        self.worker.history = [{'action': 'call_tool', 'tool': 'read_file', 'path': 'app.py', 'result': 'large old source\n' * 1000},
            {'action': 'call_tool', 'tool': 'write_file', 'path': 'app.py', 'result': {'path': 'app.py', 'changed': True},
             'arguments': {'name': 'write_file', 'arguments': {'path': 'app.py', 'content': 'value = 1\n'}}}]
        self.worker.last_result = self.worker.history[-1]['result']
        context = self.c._context(self.worker)
        payload = provider._payload(context, 100)
        self.assertEqual(json.loads(payload['input'][1]['arguments'])['content'], 'value = 1\n')
        self.assertEqual(json.loads(payload['input'][2]['output']), self.worker.last_result)
        self.assertEqual(provider.estimate(context, 100).input_tokens, len(canonical(payload).encode()) + 1024)
        self.assertNotIn('large old source', canonical(payload))
        self.assertEqual(context['context_profile']['compacted_history_results'], 1)

    async def test_errors_are_retained_and_repeated_expansion_is_not_progress(self):
        error = {'error': 'important detail ' * 1000, 'error_type': 'PolicyDenied'}
        self.worker.history = [{'action': 'call_tool', 'result': error}, {'action': 'wait', 'result': {}}]
        self.assertEqual(self.c._context(self.worker)['recent_history'][0]['result'], error)
        args = {'sections': ['task']}
        result = self.c._read_context(self.worker, **args)
        for _ in range(6): self.assertIsNone(self.c.action_observer(self.worker, 'read_context', args, result))
        self.assertIn('six consecutive', self.c.action_observer(self.worker, 'read_context', args, result))
        args = {'sections': ['host_workflow']}
        for _ in range(6):
            observed = self.c._read_context(self.peer, **args)
            self.assertIsNone(self.c.action_observer(self.peer, 'read_context', args, observed))
        observed = self.c._read_context(self.peer, **args)
        self.assertIn('six consecutive', self.c.action_observer(self.peer, 'read_context', args, observed))

    async def test_projection_does_not_replace_checkpoint_history_or_ownership(self):
        from aawf.continuation import save_checkpoint, load_checkpoint, restore_controller
        source = '# retained historical bytes\n' * 1000
        self.worker.history = [{'action': 'call_tool', 'tool': 'read_file', 'path': 'app.py', 'result': source},
                               {'action': 'wait', 'result': {'agents': []}}]
        self.worker.last_result = self.worker.history[-1]['result']
        self.c._context(self.worker)
        self.c.request_pause()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        charged = self.c.ledger.totals(self.c.root_id)['external_cost']
        save_checkpoint(self.c, SimpleNamespace(elapsed_time=1, status='paused'))
        state = load_checkpoint(self.store, self.c.id)
        restored = Controller(self.c.task, IdleProvider(), self.store, Registry(self.files.tools()))
        restore_controller(restored, state, self.c.task.budget)
        enable_program_workflow(restored, self.files)
        worker = restored.agents[self.worker.id]
        self.assertEqual(worker.history[0]['result'], source)
        self.assertTrue(restored._context(worker)['recent_history'][0]['result']['context_omitted'])
        self.assertEqual(restored.file_ownership.state(), self.c.file_ownership.state())
        self.assertEqual(restored.ledger.totals(restored.root_id)['external_cost'], charged)

    async def test_review_readiness_matches_enforcement_and_invalidates_changed_source(self):
        for name, content in {'app.py': 'value=1', 'test_app.py': '# fixture', 'README.md': 'Usage'}.items(): self.files.write(name, content)
        files, manifest, digest = source_snapshot(self.files.root)
        def execution(agent, tool, success=True):
            self.c.emit('TOOL_COMPLETED', {'tool': tool, 'result': {'snapshot_sha256': digest, 'success': success,
                'test_selection': {'start_directory': '.', 'pattern': 'test*.py'}, 'files': manifest}}, agent)
        execution(self.lead, 'run_tests')
        candidate = self.c._publish(self.lead, 'program', 'Manifest', {'source_snapshot_sha256': digest, 'filenames': list(files)})
        reviewer = self.c._new_agent('Review', self.lead, role='verifier', verification_target=candidate['id'])
        def readiness(): return self.c._context(reviewer)['host_workflow']['review_readiness']
        initial = readiness()
        self.assertEqual(initial['suggested_action']['arguments']['name'], 'run_tests')
        self.assertEqual(self.c.verification_gate(reviewer, 'passed'), initial['blockers'][0]['message'])
        self.assertTrue(self.c.verification_gate(reviewer, 'failed'))
        execution(reviewer, 'run_tests')
        self.assertEqual(readiness()['suggested_action']['arguments']['arguments']['path'], 'README.md')
        for path in files: await self.c._tool(reviewer, 'read_file', {'path': path})
        self.assertEqual(readiness()['blockers'][0]['code'], 'independent_assertions')
        execution(reviewer, 'run_check')
        evidence = self.c._publish(reviewer, 'review', 'Own findings', 'Inspection and assertions')['id']
        self.assertTrue(readiness()['ready_for_passing_report'])
        self.assertTrue(self.c.verification_gate(reviewer, 'passed'))
        with self.assertRaises(PolicyDenied):
            self.c._report(reviewer, 'passed', ['claim'], [evidence], criterion_checks=[])
        execution(reviewer, 'run_tests', False)
        failed = readiness()
        self.assertFalse(failed['ready_for_passing_report'])
        self.assertIsNone(failed['suggested_action'], 'Do not encourage repeating unchanged failures')
        self.files.write('app.py', 'value=2')
        changed = readiness()
        self.assertEqual(changed['blockers'][0]['code'], 'source_changed')
        self.assertIn('independent_assertions', [b['code'] for b in changed['blockers']])
        self.assertFalse(changed['ready_for_passing_report'])
        self.assertTrue(self.store.verify_integrity())
