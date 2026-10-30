import asyncio
import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

from aawf import Budget, Controller, Decision, Features, Task, Usage
from aawf.continuation import load_checkpoint, restore_controller
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status, source_snapshot
from aawf.store import Store
from aawf.tools import FileWorkspace, PolicyDenied, Registry
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks


class RepeatingProvider:
    def __init__(self): self.contexts = []
    def estimate(self, context, max_output_tokens): return Usage(5, 5, .01)
    async def next(self, context, max_output_tokens):
        self.contexts.append(context)
        path = ('one.py', 'two.py')[context['agent']['step'] % 2]
        return Decision('call_tool', {'name': 'write_file', 'arguments': {'path': path, 'content': 'value = 1\n'}}, Usage(2, 2, .004))


class ProgressTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.files = FileWorkspace(Path(self.tmp.name) / 'files')
        self.c = Controller(Task('Build', budget=Budget(max_agents=6)), IdleProvider(), self.store, Registry(self.files.tools()))
        self.c.started = time.monotonic()
        self.root = self.c._new_agent('Build', role='lead'); self.c.root_id = self.root.id
        enable_program_workflow(self.c, self.files)
        self.extra = []

    async def asyncTearDown(self):
        for c in [self.c, *self.extra]:
            for runner in c.runners.values(): runner.cancel()
            await asyncio.gather(*c.runners.values(), return_exceptions=True)
        self.store.close(); self.tmp.cleanup()

    async def test_retained_messages_recall_access_and_verifier_isolation(self):
        worker = self.c._new_agent('Module', self.root)
        other = self.c._new_agent('Other', self.root)
        review = self.c._new_agent('Review', self.root, role='verifier')
        sent = self.c._send(worker, self.root.id, 'API agreement ' + 'x'*1200, type='HANDOFF')
        first = self.c._context(self.root)
        self.assertEqual(first['messages'][0]['id'], sent['id'])
        for _ in range(12): context = self.c._context(self.root)
        self.assertEqual(context['messages'], [])
        self.assertEqual(context['recent_messages'][0]['id'], sent['id'])
        self.assertTrue(context['recent_messages'][0]['truncated'])
        reconstructed = Controller(self.c.task, None, self.store, Registry(self.files.tools()))
        reconstructed.id, reconstructed.root_id = self.c.id, self.root.id
        reconstructed.agents = self.c.agents
        reconstructed.ledger = self.c.ledger
        reconstructed.started = self.c.started
        reconstructed.mailboxes = {id_: [] for id_ in self.c.agents}
        self.assertEqual(reconstructed._context(self.root)['recent_messages'][0]['id'], sent['id'])
        self.assertEqual((await self.c.dispatch(self.root, 'read_message', {'message_id': sent['id']}))['message'], sent['message'])
        self.assertEqual(self.c._read_message(worker, sent['id'])['to'], self.root.id)
        for denied in (other, review):
            with self.assertRaises(PolicyDenied): self.c._read_message(denied, sent['id'])
        self.assertEqual(self.c._context(review)['recent_messages'], [])
        self.assertEqual(self.c._context(review)['host_workflow']['worker_contributions'], [])
        delivered = [e for e in self.store.events(self.c.id) if e['event_type'] == 'MESSAGES_DELIVERED']
        self.assertEqual(len(delivered), 1, 'Retained context is not a fresh delivery')

    async def test_write_feedback_real_changes_and_worker_source_provenance(self):
        worker = self.c._new_agent('Module', self.root)
        worker_context = self.c.context_provider(worker)
        self.assertEqual(worker_context['completion_scope'], 'assigned_subtask_handoff')
        self.assertEqual(worker_context['missing_deliverables'], [])
        self.assertIsNone(worker_context['manifest_template'])
        self.assertTrue(worker_context['project_missing_deliverables'])
        self.assertIn('instead of overwriting', self.c.context_provider(self.root)['next_step'])
        async def write(agent, content):
            args = {'name': 'write_file', 'arguments': {'path': 'app.py', 'content': content}}
            result = await self.c.dispatch(agent, 'call_tool', args)
            reason = self.c.action_observer(agent, 'call_tool', args, result)
            self.assertIsNone(reason)
            return result
        first = await write(worker, 'value=1')
        second = await write(worker, 'value=1')
        self.assertTrue(first['changed']); self.assertFalse(second['changed'])
        self.assertEqual(first['sha256'], second['sha256'])
        self.assertTrue(self.c.context_provider(self.root)['worker_contributions'][0]['observed_files'][0]['matches_last_write'])
        with self.assertRaises(PolicyDenied): await write(self.root, 'value=2')
        # Simulate a host edit: provenance must detect changed bytes even when
        # agent-level ownership prevents peers from making this edit.
        self.files.write('app.py', 'value=2')
        self.assertFalse(self.c.context_provider(self.root)['worker_contributions'][0]['observed_files'][0]['matches_last_write'])
        # A legitimate restoration is allowed; only sustained repetition stops work.
        await write(worker, 'value=1')
        self.files.write('test_app.py', '# fixture')
        self.files.write('README.md', 'Usage')
        lead_context = self.c.context_provider(self.root)
        self.assertIn('Use wait', lead_context['next_step'])
        self.assertIsNone(lead_context['suggested_action'])

    async def test_failure_feedback_survives_history_and_is_source_and_role_bound(self):
        for path in ('app.py', 'test_app.py', 'README.md'): self.files.write(path, '# fixture')
        digest = source_snapshot(self.files.root)[2]
        self.c.emit('TOOL_COMPLETED', {'tool': 'run_tests', 'result': {
            'success': True, 'snapshot_sha256': digest,
            'test_selection': {'start_directory': '.', 'pattern': 'test*.py'}}}, self.root)
        event = self.c.emit('TOOL_COMPLETED', {'tool': 'run_tests', 'result': {
            'success': False, 'snapshot_sha256': digest, 'stderr': 'Wrong expected count: 3 != 5',
            'test_selection': {'start_directory': '.', 'pattern': 'test*.py'}}}, self.root)
        self.root.history = []
        context = self.c.context_provider(self.root)
        self.assertEqual(context['latest_test_execution']['event_id'], event['event_id'])
        self.assertFalse(context['passing_tests_on_current_source'], 'New failure must supersede earlier success')
        self.assertIn('Wrong expected count', context['latest_test_execution']['stderr_tail'])
        self.assertIn('test expectation', context['next_step'])
        self.assertIsNone(context['suggested_action'])
        reviewer = self.c._new_agent('Review', self.root, role='verifier')
        self.assertIsNone(self.c.context_provider(reviewer)['latest_test_execution'])
        self.files.write('app.py', '# changed')
        self.assertIsNone(self.c.context_provider(self.root)['latest_test_execution'])

    async def test_lead_read_memory_needs_no_profile_and_survives_history_and_source_edits(self):
        self.files.write('app.py', 'value = 1\n')
        self.files.write('README.md', 'Usage')
        self.assertEqual(self.c.context_provider(self.root)['source_inspections']['files'], [])
        await self.c._tool(self.root, 'read_file', {'path': 'app.py'})
        await self.c._tool(self.root, 'read_file', {'path': 'README.md'})
        self.root.history = []
        context = self.c.context_provider(self.root)
        rows = {r['path']: r for r in context['source_inspections']['files']}
        self.assertEqual(rows['app.py']['content'], 'value = 1\n')
        self.assertEqual(rows['README.md']['content'], 'Usage')
        self.files.write('app.py', 'value = 2\n')
        rows = self.c.context_provider(self.root)['source_inspections']['files']
        self.assertEqual([r['path'] for r in rows], ['README.md'])
        worker = self.c._new_agent('Subtask', self.root)
        self.assertIsNone(self.c.context_provider(worker)['source_inspections'])
        reviewer = self.c._new_agent('Review', self.root, role='verifier')
        self.assertEqual(self.c.context_provider(reviewer)['source_inspections']['files'], [])

    async def test_loop_pauses_before_spending_limit_and_resume_retains_work_cost_and_messages(self):
        provider = RepeatingProvider()
        c = Controller(Task('Build', budget=Budget(max_steps_per_agent=80),
                            features=Features(mode='single', verification=False), require_verification=False),
                       provider, self.store, Registry(self.files.tools()))
        self.extra.append(c); enable_program_workflow(c, self.files)
        result = await c.run()
        self.assertEqual(result.status, 'paused')
        self.assertEqual(len(provider.contexts), 8)  # two distinct writes + six repetitions
        self.assertAlmostEqual(result.cost['external_cost'], .032)
        self.assertEqual(result.cost['total_tokens'], 32)
        self.assertEqual(result.cost['tool_calls'], 8)
        self.assertTrue(any(x['host_workflow']['progress']['warning'] for x in provider.contexts))
        self.assertEqual(self.files.read('one.py'), 'value = 1\n')
        state = load_checkpoint(self.store, c.id)
        class ResumeProvider(RepeatingProvider):
            async def next(self, context, max_output_tokens):
                self.contexts.append(context)
                return Decision('report_blocker', {'reason': 'Fixture stops after inspecting retained state'}, Usage(2, 2, .004))
        resumed = Controller(c.task, ResumeProvider(), self.store, Registry(self.files.tools()))
        self.extra.append(resumed)
        restore_controller(resumed, state, c.task.budget)
        enable_program_workflow(resumed, self.files)
        self.assertEqual(resumed.file_ownership.state(), c.file_ownership.state())
        second = await resumed.run()
        self.assertAlmostEqual(second.cost['external_cost'], .036)
        self.assertEqual(resumed.provider.contexts[0]['host_workflow']['progress']['consecutive_repeated_actions'], 0)
        self.assertEqual(second.cost['tool_calls'], 8, 'No automatic replay on resume')
        self.assertTrue(self.store.verify_integrity())

    async def test_worker_loop_notifies_lead_without_stopping_whole_task(self):
        class Provider(RepeatingProvider):
            async def next(self, context, max_output_tokens):
                if context['agent']['role'] == 'lead':
                    if context['agent']['step'] == 0:
                        return Decision('wait', {}, Usage(2, 2, .004))
                    self.contexts.append(context)
                    return Decision('report_blocker', {'reason': 'Fixture observed stopped worker'}, Usage(2, 2, .004))
                return await super().next(context, max_output_tokens)
        c = Controller(Task('Build', features=Features(mode='fixed'), fixed_subtasks=('Write module',)),
                       Provider(), self.store, Registry(self.files.tools()))
        self.extra.append(c); enable_program_workflow(c, self.files)
        result = await c.run()
        self.assertEqual(result.status, 'blocked')
        worker = next(a for a in c.agents.values() if a.role == 'worker')
        self.assertEqual(worker.status, 'blocked')
        lead_context = c.provider.contexts[-1]
        self.assertEqual(lead_context['messages'][0]['type'], 'BLOCKER')
        self.assertEqual(lead_context['messages'][0]['from'], worker.id)
        self.assertIn('six consecutive', worker.summary)

    async def test_repeated_tests_detected_per_agent_and_new_work_resets_counter(self):
        self.files.write('app.py', '# fixture')
        args = {'name': 'run_tests', 'arguments': {}}
        result = {'snapshot_sha256': source_snapshot(self.files.root)[2], 'success': False}
        for _ in range(4): self.assertIsNone(self.c.action_observer(self.root, 'call_tool', args, result))
        self.assertIsNotNone(self.c.context_provider(self.root)['progress']['warning'])
        reviewer = self.c._new_agent('Review', self.root, role='verifier')
        self.assertIsNone(self.c.action_observer(reviewer, 'call_tool', args, result))
        self.assertEqual(self.c.context_provider(reviewer)['progress']['consecutive_repeated_actions'], 0)
        self.files.write('app.py', '# changed source')
        result['snapshot_sha256'] = source_snapshot(self.files.root)[2]
        self.assertIsNone(self.c.action_observer(self.root, 'call_tool', args, result))
        self.assertEqual(self.c.context_provider(self.root)['progress']['consecutive_repeated_actions'], 0)

    async def test_changing_same_file_while_deliverables_missing_stops_but_new_deliverable_resets(self):
        def write(path, content):
            args = {'name': 'write_file', 'arguments': {'path': path, 'content': content}}
            return self.c.action_observer(self.root, 'call_tool', args, self.files.write(path, content))
        for n in range(10): self.assertIsNone(write('app.py', f'value={n}'))
        self.assertIn('missing', self.c.context_provider(self.root)['progress']['warning'])
        self.assertIsNone(write('README.md', 'Usage'))
        self.assertEqual(self.c.context_provider(self.root)['progress']['file_updates_without_new_deliverable'], 0)
        for n in range(11): self.assertIsNone(write('app.py', f'value={n+20}'))
        reason = write('app.py', 'value=999')
        self.assertIn('twelve lead file updates', reason)
        self.assertIn('unittest test file', reason)

    async def test_worker_feedback_moves_from_saved_checked_to_real_handoff_ids(self):
        worker = self.c._new_agent('Implement module', self.root, files=['app.py'])
        self.assertEqual(self.c.context_provider(worker)['subtask']['assigned_missing_files'], ['app.py'])
        self.files.write('app.py', 'value=1')
        self.c.emit('TOOL_CALLED', {'tool': 'run_check', 'arguments': {'code': 'assert value == 1'}}, worker)
        files, manifest, digest = source_snapshot(self.files.root)
        self.c.emit('TOOL_COMPLETED', {'tool': 'run_check', 'result': {
            'success': True, 'snapshot_sha256': digest, 'files': manifest}}, worker)
        context = self.c.context_provider(worker)
        self.assertIn('Publish a handoff artifact NOW', context['next_step'])
        self.assertEqual(context['review_planning'], {})
        self.assertEqual(context['subtask']['latest_execution']['check_code'], 'assert value == 1')
        self.files.write('unrelated.py', 'other=1')
        self.assertTrue(self.c.context_provider(worker)['subtask']['latest_execution']['assigned_bytes_unchanged'])
        self.files.write('app.py', 'value=2')
        self.assertFalse(self.c.context_provider(worker)['subtask']['latest_execution']['assigned_bytes_unchanged'])
        with self.assertRaisesRegex(ValueError, 'publish_artifact first'):
            await self.c._complete(worker, 'Done', ['artifact_invented'])
        own = self.c._publish(worker, 'handoff', 'Module', 'Saved; changed since execution, needs checking')
        context = self.c.context_provider(worker)
        self.assertEqual(context['subtask']['own_artifact_ids'], [own['id']])
        self.assertIn('complete_agent', context['next_step'])
        reviewer = self.c._new_agent('Review', self.root, role='verifier')
        self.assertEqual(self.c.context_provider(reviewer)['subtask'], {})

    async def test_worker_rewrite_cycles_do_not_reset_on_artifact_search_or_rejected_completion(self):
        worker = self.c._new_agent('Module', self.root)
        def write(n, path='app.py'):
            args = {'name': 'write_file', 'arguments': {'path': path, 'content': f'value={n}'}}
            return self.c.action_observer(worker, 'call_tool', args, self.files.write(path, f'value={n}'))
        for n in range(10): self.assertIsNone(write(n, f'file{n}.py'))  # New deliverables are progress.
        for n in range(8):
            self.assertIsNone(write(n))
            self.c.action_observer(worker, 'read_workspace', {'query': ''}, {'artifacts': []})
            self.c.action_observer(worker, 'complete_agent', {}, {'error_type': 'ValueError'})
        self.assertIn('eight worker', write(8))
        self.assertIn('check', self.c.context_provider(worker)['progress']['warning'])
        self.c.action_observer(worker, 'publish_artifact', {}, {'id': 'fixture'})
        self.assertIsNone(write(9))

    async def test_artifact_search_loop_stops_and_actual_changes_reset_it(self):
        args = {'query': 'app.py'}
        first = await self.c.dispatch(self.root, 'read_workspace', args)
        self.assertIn('not source files', first['scope'])
        for _ in range(6):
            self.assertIsNone(self.c.action_observer(self.root, 'read_workspace', args, first))
        self.assertIn('six consecutive', self.c.action_observer(self.root, 'read_workspace', args, first))
        self.c._publish(self.root, 'note', 'app.py contract', 'New information')
        changed = await self.c.dispatch(self.root, 'read_workspace', args)
        self.assertIsNone(self.c.action_observer(self.root, 'read_workspace', args, changed))
        self.assertEqual(self.c.context_provider(self.root)['progress']['consecutive_repeated_actions'], 0)


@unittest.skipUnless(os.environ.get('AAWF_DOCKER_TESTS') == '1', 'opt-in real Docker integration')
class HandoffIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_three_workers_lead_integration_and_fresh_verifier_complete(self):
        from tests.test_program_evaluation import STATS, FILTER, CLI
        from aawf.program_cases import program_cases
        from aawf.program_evaluation import grade_program, make_program_task
        state = sandbox_status()
        if not state['ready']: self.fail(state['message'])
        sources = {'text_stats.py': STATS, 'line_filter.py': FILTER, 'toolbox.py': CLI}
        test_source = '''import unittest
from text_stats import analyze
from line_filter import select_lines
class Tests(unittest.TestCase):
    def test_stats(self): self.assertEqual(analyze('abc-123 café'), dict(lines=1,words=3,characters=12))
    def test_filter(self): self.assertEqual(select_lines('Straße\\nOther', 'strasse', True), ['Straße'])
'''
        class BuildProvider:
            def __init__(self): self.worker_files = {}; self.contexts = []
            def estimate(self, context, max_output_tokens): return Usage(10, 10, 0)
            async def next(self, ctx, max_output_tokens):
                self.contexts.append(ctx)
                a=ctx['agent']; step=a['step']; role=a['role']; last=ctx['last_result']
                def tool(name, **arguments): return 'call_tool', {'name': name, 'arguments': arguments}
                if role == 'worker':
                    path = next(p for p in sources if p in a['objective'])
                    if step == 0: action,args=tool('write_file', path=path, content=sources[path])
                    elif step == 1:
                        action,args='publish_artifact',dict(type='handoff',title=path,content={'file':path,'note':'Implementation saved; integration tests belong to lead.'})
                    else:
                        own=next(x['id'] for x in ctx['artifact_index'] if x['author']==a['id'])
                        action,args='complete_agent',dict(summary=f'{path} handed off',artifacts=[own])
                elif role == 'lead':
                    if step == 0: action,args='wait',{}
                    elif any(x['role']=='worker' and x['status'] not in {'completed','blocked'} for x in ctx['agents']):
                        action,args='wait',{}
                    elif not any(x['type']=='program' and x['author']==a['id'] for x in ctx['artifact_index']):
                        files=ctx['host_workflow']['files']
                        if 'test_toolbox.py' not in files: action,args=tool('write_file',path='test_toolbox.py',content=test_source)
                        elif 'README.md' not in files:
                            action,args=tool('write_file',path='README.md',content='Run python toolbox.py stats INPUT.txt or python toolbox.py find INPUT.txt TEXT. Run python -m unittest discover. UTF-8 input; errors exit 2. Statistics use ASCII word runs and Unicode characters.\n')
                        elif not ctx['host_workflow']['passing_tests_on_current_source']: action,args=tool('run_tests')
                        else: action,args='publish_artifact',dict(type='program',title='Integrated toolkit',content=ctx['host_workflow']['manifest_template'])
                    else:
                        candidate=next(x['id'] for x in ctx['artifact_index'] if x['type']=='program' and x['author']==a['id'])
                        review=next(x for x in ctx['verification_status'] if x['artifact_id']==candidate)
                        if review['status']=='unreviewed': action,args='request_verification',dict(artifact_id=candidate)
                        elif review['status']=='passed': action,args='complete_agent',dict(summary='Integrated and independently checked',artifacts=[candidate])
                        else: action,args='wait',dict(agent_ids=review['active_verifier_ids'])
                else:
                    paths=ctx['host_workflow']['files']
                    if step<len(paths): action,args=tool('read_file',path=paths[step])
                    elif step==len(paths): action,args=tool('run_tests')
                    elif step==len(paths)+1:
                        action,args=tool('run_check',code="from text_stats import analyze\nfrom line_filter import select_lines\nassert analyze('')['lines']==0\nassert select_lines('a.b\\naxb', '.')==['a.b']\nprint('independent empty/literal checks passed')")
                    elif step==len(paths)+2:
                        action,args='publish_artifact',dict(type='review_evidence',title='Independent source and execution review',content='Read all files, ran full suite and independent empty/literal checks.')
                    else:
                        evidence=[last['id']]
                        action,args='verification_report',dict(verdict='passed', findings=['Fixture source, README and executions satisfy the contract'], evidence=evidence, criterion_checks=inspection_checks(ctx['validation_requirements'],evidence))
                return Decision(action,args,Usage(2,2,0))
        with tempfile.TemporaryDirectory() as folder:
            files=FileWorkspace(Path(folder)/'files'); store=Store(Path(folder)/'trace.sqlite')
            try:
                runner=DockerPython(files,state['image_id']); case=program_cases()[1]
                task=make_program_task(case,'fixed',Budget(max_steps_per_agent=25,max_wall_time=120))
                provider=BuildProvider(); controller=Controller(task,provider,store,Registry(files.tools()+runner.tools()))
                enable_program_workflow(controller,files)
                result=await controller.run()
                self.assertEqual(result.status,'completed',result.to_dict())
                self.assertTrue(result.verified)
                self.assertEqual(result.agents_used,5)
                self.assertEqual(sum(a.role=='worker' and a.status=='completed' for a in controller.agents.values()),3)
                leads=[c for c in provider.contexts if c['agent']['role']=='lead']
                self.assertEqual(len(leads[-1]['recent_messages']),3)
                self.assertEqual(len(leads[-1]['host_workflow']['file_ownership']['handoffs']),3)
                self.assertTrue(all(owner == controller.root_id for owner in controller.file_ownership.state()['owners'].values()))
                self.assertTrue(all(x['artifact_ids'] for x in leads[-1]['host_workflow']['worker_contributions']))
                self.assertTrue(all(not c['recent_messages'] and not c['host_workflow']['worker_contributions'] for c in provider.contexts if c['agent']['role']=='verifier'))
                self.assertTrue((await grade_program(case,files,runner))['passed'])
                self.assertTrue(store.verify_integrity())
            finally: store.close()
