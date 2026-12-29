"""Repair coordination regressions; ordinary tests use explicit fake executions."""
import asyncio
import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

from aawf import Controller, Task
from aawf.benchmarks import spawn_metadata
from aawf.continuation import load_checkpoint, restore_controller, save_checkpoint
from aawf.report import report_html, report_markdown
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status, source_snapshot
from aawf.store import Store
from aawf.tools import FileWorkspace, PolicyDenied, Registry, Tool
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks


class RepairTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.files = FileWorkspace(Path(self.tmp.name) / 'files')
        self.files.write('app.py', 'def absolute(x): return x\n')
        self.files.write('test_app.py', 'import unittest\nfrom app import absolute\nclass Tests(unittest.TestCase):\n def test_positive(self): self.assertEqual(absolute(3), 3)\n')
        self.files.write('README.md', 'Run the application.\n')
        self.c = Controller(Task('Build absolute value', ('Test negative inputs.', 'README has a reproducible example.')),
                            IdleProvider(), self.store, Registry(self.files.tools()))
        # Fake successful execution for host-policy tests only. Docker cycle below
        # replaces these tools with actual isolated execution.
        def fake_tests():
            return {'success': True, 'snapshot_sha256': source_snapshot(self.files.root)[2],
                    'test_selection': {'start_directory': '.', 'pattern': 'test*.py'}}
        self.c.tools.register(Tool('run_tests', 'Explicit test double', fake_tests))
        self.c.tools.register(Tool('run_check', 'Explicit test double', lambda code: fake_tests()))
        self.c.started = time.monotonic()
        self.root = self.c._new_agent(self.c.task.objective, role='lead')
        self.c.runners[self.root.id].cancel()  # This fixture drives actions explicitly.
        self.c.root_id = self.root.id
        enable_program_workflow(self.c, self.files)
        self.controllers = [self.c]

    async def asyncTearDown(self):
        jobs = [j for c in self.controllers for j in c.runners.values()]
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    def candidate(self):
        return self.c._publish(self.root, 'program', 'Final candidate', self.c.context_provider(self.root)['manifest_template'])

    async def suite(self, agent=None):
        await self.c._tool(agent or self.root, 'run_tests', {})
        return self.c._context(agent or self.root)['execution_evidence'][-1]['event_id']

    def reviewer(self, candidate):
        reviewer = self.c.agents[self.c._verify(self.root, candidate['id'])['agent_id']]
        self.c.runners[reviewer.id].cancel()
        return reviewer

    async def reject(self):
        await self.suite()
        original = self.candidate()
        verifier = self.reviewer(original)
        evidence = self.c._publish(verifier, 'review', 'Independent defects', 'SECRET_REVIEW_FINDINGS')['id']
        report = self.c._report(verifier, 'failed', ['SECRET_REVIEW_FINDINGS'], [evidence],
                                criterion_checks=inspection_checks(self.c.task, [evidence], status='failed'))
        return original, verifier, report

    async def revision(self):
        self.files.write('app.py', 'def absolute(x): return abs(x)\n')
        event = await self.suite()
        candidate = self.candidate()
        evidence = self.c._publish(self.root, 'repair_evidence', 'Actual changes', 'Changed function; recorded suite run')['id']
        return candidate, event, evidence

    def notes(self, evidence, event=None, files=None):
        return [dict(criterion_id=row['criterion_id'], change_summary='Repair claim <script>unsafe</script>',
                     files=files or ['app.py'], evidence=[evidence], tool_event_ids=[event] if event else [])
                for row in self.c.repair_workflow.obligations()[1]]

    async def record(self, candidate, report, notes):
        return await self.c.dispatch(self.root, 'record_repairs',
                                     dict(artifact_id=candidate['id'], verification_id=report['id'], repairs=notes))

    async def test_partial_repair_cannot_consume_review_slot_and_notes_do_not_approve(self):
        _, _, report = await self.reject()
        revised, event, evidence = await self.revision()
        before = (len(self.c.agents), self.c.ledger.totals(self.root.id))
        await self.record(revised, report, self.notes(evidence, event)[:1])
        with self.assertRaisesRegex(PolicyDenied, 'acceptance_1, acceptance_2'):
            self.reviewer(revised)
        self.assertEqual(before, (len(self.c.agents), self.c.ledger.totals(self.root.id)))
        self.assertFalse(self.c._verified(revised['id']))
        context = self.c._context(self.root)['host_workflow']
        self.assertEqual(context['repair_checklist']['changed_files'], ['app.py'])
        self.assertEqual(len(context['repair_checklist']['items']), 3)
        self.assertEqual(len(context['repair_checklist']['items'][0]['repair_notes']), 1)
        # Simulate the lead claiming all repairs; only a fresh reviewer can approve.
        await self.record(revised, report, self.notes(evidence, event))
        fresh = self.reviewer(revised)
        context = self.c._context(fresh)
        self.assertEqual(context['host_workflow']['repair_checklist'], {})
        self.assertNotIn('SECRET_REVIEW_FINDINGS', str(context))
        self.assertNotIn('unsafe', str(context))
        self.assertFalse(self.c._verified(revised['id']))
        md = report_markdown({'events': self.store.events(self.c.id)})
        self.assertIn('Repair history', md)
        self.assertIn('producer claims', md)
        self.assertNotIn('<script>', report_html({'events': self.store.events(self.c.id)}))

    async def test_repair_batch_rolls_back_and_retry_only_records_new_obligations(self):
        from unittest.mock import patch
        _, _, report = await self.reject()
        revised,event,evidence = await self.revision()
        notes = self.notes(evidence,event)
        original = self.store._event
        def interrupt(task,kind,payload,*args,**kw):
            if kind=='REPAIR_RECORDED' and payload['record']['criterion_id']==notes[1]['criterion_id']:
                raise RuntimeError('interrupted batch')
            return original(task,kind,payload,*args,**kw)
        with patch.object(self.store,'_event',interrupt), self.assertRaises(RuntimeError):
            await self.record(revised,report,notes)
        self.assertEqual(self.store.records(self.c.id,'repair'),[])
        await self.record(revised,report,notes[:1])
        template=self.c.repair_workflow.context()['record_repairs_template']
        self.assertEqual([r['criterion_id'] for r in template['repairs']],[r['criterion_id'] for r in notes[1:]])
        await self.record(revised,report,notes)
        await self.record(revised,report,notes)
        self.assertEqual(sum(e['event_type']=='REPAIR_RECORDED' for e in self.store.events(self.c.id)),len(notes))
        self.assertTrue(self.store.verify_integrity())
        self.assertFalse(self.c._verified(revised['id']))

    async def test_native_full_suite_transport_keeps_permission_and_snapshot_gates(self):
        import json
        from aawf.providers import OpenAIProvider, ProviderError
        from tests.test_action_protocol import response
        provider = OpenAIProvider('fixture', 1, 1, api_key='test-only')
        arguments = {'start_directory': '.', 'pattern': 'test*.py'}
        payload = provider._payload({'tools': [{'name': 'run_tests'}]}, 100)
        self.assertIn('aawf_run_tests', [f['name'] for f in payload['tools']])
        self.assertNotIn('aawf_run_tests', [f['name'] for f in provider._payload({'tools': []}, 100)['tools']])
        data = response(output=[{'type': 'function_call', 'name': 'aawf_run_tests', 'arguments': json.dumps(arguments)}])
        decision = provider._parse_response(data)
        self.assertEqual(decision.arguments, {'name': 'run_tests', 'arguments': arguments})
        self.assertEqual(self.c.context_provider(self.root)['suggested_action']['arguments'], decision.arguments)
        for invalid in ({'pattern': 'test*.py'}, {'start_directory': '.', 'pattern': 123}):
            data['output'][0]['arguments'] = json.dumps(invalid)
            with self.assertRaises(ProviderError):
                provider._parse_response(data)
        self.root.tools = tuple(n for n in self.root.tools if n != 'run_tests')
        with self.assertRaisesRegex(PolicyDenied, 'not granted'):
            await self.c.dispatch(self.root, decision.action, decision.arguments)

    async def test_guidance_distinguishes_manifest_evidence_and_execution_ids(self):
        _, _, report = await self.reject()
        self.files.write('app.py', 'def absolute(x): return abs(x)\n')
        event = await self.suite()
        self.assertIn('Publish the current manifest', self.c.context_provider(self.root)['next_step'])
        candidate = self.candidate()
        self.assertIn('type=repair_evidence', self.c.context_provider(self.root)['next_step'])
        evidence = self.c._publish(self.root, 'repair_evidence', 'Producer checks',
                                   {'source_snapshot_sha256': candidate['content']['source_snapshot_sha256'],
                                    'changes': 'Fixed implementation; tests/docs still need independent review'})['id']
        context = self.c.context_provider(self.root)
        checklist = context['repair_checklist']
        self.assertEqual(checklist['current_candidate_id'], candidate['id'])
        self.assertEqual([r['id'] for r in checklist['producer_evidence']], [evidence])
        self.assertIn(event, [r['event_id'] for r in checklist['successful_producer_checks']])
        self.assertTrue(context['next_step'].startswith('Call record_repairs now'))
        await self.record(candidate, report, self.notes(evidence, event))
        self.assertTrue(self.c.context_provider(self.root)['next_step'].startswith('Request verification'))

    async def test_review_serialization_and_worker_context_isolation(self):
        await self.suite()
        original = self.candidate()
        verifier = self.reviewer(original)
        # A cancelled fixture task has not submitted a report: agent state is pending.
        with self.assertRaisesRegex(PolicyDenied, 'active program review'):
            self.reviewer(self.candidate())
        evidence = self.c._publish(verifier, 'review', 'Unfinished assessment', 'PRIVATE_UNRESOLVED')['id']
        self.c._report(verifier, 'unresolved', ['PRIVATE_UNRESOLVED'], [evidence],
                       criterion_checks=inspection_checks(self.c.task, [evidence], status='unverified'))
        self.assertEqual(len(self.c.repair_workflow.obligations()[1]), 3)
        worker = self.c._new_agent('Fix tests', self.root)
        self.c.runners[worker.id].cancel()
        self.assertEqual(self.c.context_provider(worker)['repair_checklist'], {})
        self.assertEqual(self.c.context_provider(verifier)['repair_checklist'], {})

    async def test_stale_snapshot_new_manifest_and_new_findings_need_new_notes(self):
        _, _, report = await self.reject()
        revised, event, evidence = await self.revision()
        await self.record(revised, report, self.notes(evidence, event))
        with self.assertRaisesRegex(PolicyDenied, 'Missing repair notes'):
            self.reviewer(self.candidate())
        self.files.write('README.md', 'Example: absolute(-3) returns 3.\n')
        with self.assertRaisesRegex(PolicyDenied, 'current saved files'):
            self.reviewer(revised)
        await self.suite()
        new = self.candidate()
        with self.assertRaisesRegex(PolicyDenied, 'Missing repair notes'):
            self.reviewer(new)
        await self.record(new, report, self.notes(evidence))
        fresh = self.reviewer(new)
        fresh_evidence = self.c._publish(fresh, 'review', 'Still missing tests', 'Negative tests missing')['id']
        rows = inspection_checks(self.c.task, [fresh_evidence]); rows[1]['status'] = 'failed'
        newer_report = self.c._report(fresh, 'failed', ['Negative tests missing'], [fresh_evidence], criterion_checks=rows)
        self.assertEqual([r['criterion_id'] for r in self.c.repair_workflow.obligations()[1]], ['acceptance_1'])
        self.assertEqual(self.c.repair_workflow.context()['verification_id'], newer_report['id'])
        with self.assertRaisesRegex(PolicyDenied, 'stale'):
            await self.record(new, report, self.notes(evidence))

    async def test_invalid_evidence_file_claims_execution_and_roles_are_rejected_atomically(self):
        original, verifier, report = await self.reject()
        revised, event, evidence = await self.revision()
        variants = []
        for key, value in [('files', ['README.md']), ('evidence', [original['id']]),
                           ('evidence', [report['evidence'][0]]), ('evidence', [revised['id']]),
                           ('tool_event_ids', ['invented']), ('criterion_id', 'invented')]:
            rows = self.notes(evidence, event); rows[-1][key] = value; variants.append(rows)
        failed = self.c.emit('TOOL_COMPLETED', {'tool': 'run_tests', 'result': {'success': False,
                            'snapshot_sha256': revised['content']['source_snapshot_sha256']}}, self.root)
        rows = self.notes(evidence); rows[-1]['tool_event_ids'] = [failed['event_id']]; variants.append(rows)
        rows = self.notes(evidence); rows[-1]['criterion_id'] = rows[0]['criterion_id']; variants.append(rows)
        for rows in variants:
            with self.subTest(rows=rows), self.assertRaises((PolicyDenied, ValueError)):
                await self.record(revised, report, rows)
            self.assertEqual(self.store.records(self.c.id, 'repair'), [])
        with self.assertRaisesRegex(PolicyDenied, 'Only the lead'):
            self.c._record_repairs(verifier, revised['id'], report['id'], self.notes(evidence))

    async def test_native_repairs_preserve_host_authority_and_stale_snapshot_checks(self):
        import copy
        import json
        from aawf.providers import OpenAIProvider
        from tests.test_action_protocol import response
        _, verifier, report = await self.reject()
        revised, event, evidence = await self.revision()
        provider = OpenAIProvider('fixture', 1, 1, api_key='test-only')
        tools = provider._payload(self.c._context(self.root), 1024)['tools']
        schema = next(t['parameters'] for t in tools if t['name'] == 'aawf_record_repairs')
        self.assertEqual(schema['properties']['repairs']['items']['properties']['files']['items']['enum'], ['app.py'])
        args = dict(artifact_id=revised['id'], verification_id=report['id'], repairs=self.notes(evidence, event))

        def parse(value):
            return provider._parse_response(response(output=[{'type': 'function_call',
                'name': 'aawf_record_repairs', 'arguments': json.dumps(value)}]))

        for field, value in [('files', ['README.md']), ('evidence', [revised['id']]),
                             ('tool_event_ids', ['event_forged'])]:
            forged = copy.deepcopy(args)
            forged['repairs'][-1][field] = value
            decision = parse(forged)  # Valid transport is not proof of authority.
            with self.assertRaises(PolicyDenied):
                await self.c.dispatch(self.root, decision.action, decision.arguments)
            self.assertEqual(self.store.records(self.c.id, 'repair'), [])
        decision = parse(args)
        with self.assertRaisesRegex(PolicyDenied, 'Only the lead'):
            await self.c.dispatch(verifier, decision.action, decision.arguments)
        await self.c.dispatch(self.root, decision.action, decision.arguments)
        self.assertFalse(self.c._verified(revised['id']))
        count = len(self.store.records(self.c.id, 'repair'))
        provider._payload({**self.c._context(self.root), 'recent_history': [
            {'action': decision.action, 'arguments': decision.arguments, 'result': {'status': 'recorded'}}]}, 1024)
        self.assertEqual(len(self.store.records(self.c.id, 'repair')), count)  # History is not execution.
        self.files.write('README.md', 'New source after the schema was generated.\n')
        with self.assertRaises(PolicyDenied):
            await self.c.dispatch(self.root, decision.action, decision.arguments)
        self.assertEqual(len(self.store.records(self.c.id, 'repair')), count)

    async def test_resume_retains_notes_and_rejection_with_no_replayed_tools(self):
        _, _, report = await self.reject()
        revised, event, evidence = await self.revision()
        await self.record(revised, report, self.notes(evidence, event)[:1])
        # Settle the idle fixture agents before saving the host checkpoint.
        for job in self.c.runners.values():
            job.cancel()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        for account in self.c.ledger.accounts.values():
            self.assertEqual(account.reserved_tokens, 0)
        from types import SimpleNamespace
        save_checkpoint(self.c, SimpleNamespace(elapsed_time=1, status='paused'))
        state = load_checkpoint(self.store, self.c.id)
        resumed = Controller(self.c.task, IdleProvider(), self.store, self.c.tools)
        self.controllers.append(resumed)
        restore_controller(resumed, state, self.c.task.budget)
        enable_program_workflow(resumed, self.files)
        self.c, self.root = resumed, resumed.agents[resumed.root_id]
        before = resumed.ledger.tool_calls
        self.assertEqual(resumed.repair_workflow.context()['items'][0]['repair_notes'][0]['artifact_id'], revised['id'])
        with self.assertRaisesRegex(PolicyDenied, 'acceptance_1'):
            self.reviewer(revised)
        self.assertEqual(resumed.ledger.tool_calls, before)
        self.assertTrue(self.store.verify_integrity())

    async def test_last_slot_protected_and_review_history_guides_budget_without_reserving_money(self):
        _, verifier, _ = await self.reject()
        self.c.task = replace(self.c.task, budget=replace(self.c.task.budget, max_agents=3))
        reservation = self.c.ledger.reserve(verifier.id, 50, .1)
        self.c.ledger.settle(reservation, 40, .08)
        plan = self.c.repair_workflow.planning(self.root)
        self.assertEqual(plan['suggested_new_worker_slots'], 0)
        self.assertEqual(plan['observed_review_tokens'], 40)
        self.assertAlmostEqual(plan['observed_review_cost'], .08)
        before = self.c.ledger.totals(self.root.id)
        with self.assertRaisesRegex(PolicyDenied, 'last lifetime slot'):
            self.c._spawn(self.root, 'More work', spawn_metadata())
        self.assertEqual(self.c.ledger.totals(self.root.id), before)

    async def complete_cycle(self):
        original, _, report = await self.reject()
        revised, _, evidence = await self.revision()
        await self.record(revised, report, self.notes(evidence)[:1])
        with self.assertRaisesRegex(PolicyDenied, 'Missing repair notes'):
            self.reviewer(revised)
        self.files.write('test_app.py', self.files.read('test_app.py') + ' def test_negative(self): self.assertEqual(absolute(-3), 3)\n')
        self.files.write('README.md', 'Run: python -c "from app import absolute; print(absolute(-3))"\nExpected output: 3\nTests: python -m unittest discover\n')
        event = await self.suite()
        final = self.candidate()
        evidence = self.c._publish(self.root, 'repair_evidence', 'All repairs', 'Function, negative regression and reproducible README; full suite recorded')['id']
        await self.record(final, report, self.notes(evidence, event, ['app.py', 'test_app.py', 'README.md']))
        fresh = self.reviewer(final)
        for path in source_snapshot(self.files.root)[0]:
            await self.c._tool(fresh, 'read_file', {'path': path})
        suite_event = await self.suite(fresh)
        result = await self.c._tool(fresh, 'run_check', {'code': 'from app import absolute\nassert absolute(-7) == 7\nassert absolute(0) == 0\nprint("Independent negative and zero checks passed")'})
        self.assertTrue(result['success'])
        own = self.c._publish(fresh, 'review', 'Independent final review', 'Inspected all files, full suite and independent edge checks')['id']
        rows = inspection_checks(self.c.task, [own])
        rows[0].update(method='execution', tool_event_ids=[suite_event])
        self.c._report(fresh, 'passed', ['All requirements checked'], [own], criterion_checks=rows)
        await self.c._complete(self.root, 'Repaired and verified', [final['id']])
        self.assertIsNotNone(self.c.final)
        self.assertFalse(self.c._verified(original['id']))
        self.assertTrue(self.c._verified(final['id']))
        self.assertEqual(self.c.repair_workflow.context()['items'], [])
        self.assertEqual(len(self.c.agents), 3)
        self.assertTrue(self.store.verify_integrity())

    async def drive_recovery(self, verdicts, limit=2):
        from aawf.program_recovery import review_program
        from aawf.store import canonical
        await self.suite()
        before = self.files.read('test_app.py')
        requests = []

        def propose(request):
            requests.append(request)
            yield from ()
            changes = {'app.py': 'def absolute(x): return abs(x)\n',
                       'README.md': 'Use absolute(-3) to obtain 3.',
                       request['new_test']: 'import unittest\nfrom app import absolute\nclass Negative(unittest.TestCase):\n def test_negative(self): self.assertEqual(absolute(-3), 3)\n'}
            return canonical({'changes': changes, 'notes': {
                row['criterion_id']: {'summary': 'Fix negatives, example and negative test', 'files': list(changes)}
                for row in request['issues']}})

        context = self.c._context(self.root)
        cycle = review_program(context, title='Absolute', summary='Program', max_repairs=limit,
                               files=source_snapshot(self.files.root)[0], editable=['app.py','README.md'],
                               propose=propose)
        decision = next(cycle)
        reviews = []
        for _ in range(25):
            if decision.action == 'report_blocker':
                self.assertIsNone(self.c.final)
                break
            result = await self.c.dispatch(self.root, decision.action, decision.arguments)
            if decision.action == 'request_verification':
                reviewer = self.c.agents[result['agent_id']]
                self.c.runners[reviewer.id].cancel()
                verdict = verdicts[len(reviews)]
                if verdict == 'passed':
                    for path in source_snapshot(self.files.root)[0]:
                        await self.c._tool(reviewer, 'read_file', {'path': path})
                    await self.suite(reviewer)
                    await self.c._tool(reviewer, 'run_check', {'code': 'assert True'})
                ref = self.c._publish(reviewer, 'review', 'Review', 'Inspection')['id']
                reviews.append(self.c._report(reviewer, verdict, ['checked'], [ref],
                               criterion_checks=inspection_checks(self.c.task, [ref], status=verdict)))
            if decision.action == 'complete_program':
                self.assertTrue(self.c.final)
                break
            self.root.last_result = result
            decision = cycle.send(self.c._context(self.root))
        else:
            self.fail('Unbounded recovery')
        self.assertEqual(self.files.read('test_app.py'), before)
        self.assertTrue(self.store.verify_integrity())
        return requests, reviews

    async def test_automatic_repair_gets_fresh_verifier(self):
        requests, reviews = await self.drive_recovery(['failed','passed'])
        self.assertEqual(len(requests), 1)
        self.assertNotEqual(reviews[0]['author'], reviews[1]['author'])
        self.assertNotEqual(reviews[0]['artifact_id'], reviews[1]['artifact_id'])
        self.assertEqual(self.c.final['artifacts'], [reviews[1]['artifact_id']])
        notes = self.store.records(self.c.id, 'repair')
        self.assertEqual(len(notes), len(requests[0]['issues']))
        self.assertTrue(all(n['verification_id'] == reviews[0]['id'] and n['tool_event_ids'] for n in notes))

    async def test_automatic_repair_stops_after_limit(self):
        requests, reviews = await self.drive_recovery(['failed','failed'], limit=1)
        self.assertEqual((len(requests),len(reviews)), (1,2))
        self.assertIsNone(self.c.final)

    async def test_automatic_repair_skips_already_approved_program(self):
        requests, reviews = await self.drive_recovery(['passed'])
        self.assertFalse(requests)
        self.assertEqual(self.c.final['artifacts'], [reviews[0]['artifact_id']])

    async def test_automatic_repair_requires_fresh_slot(self):
        self.c.task = replace(self.c.task, budget=replace(self.c.task.budget, max_agents=2))
        requests, reviews = await self.drive_recovery(['failed'])
        self.assertFalse(requests)
        self.assertEqual(len(reviews), 1)
        self.assertIsNone(self.c.final)

    async def test_automatic_repair_disabled(self):
        requests, reviews = await self.drive_recovery(['failed'], limit=0)
        self.assertEqual((len(requests),len(reviews)), (0,1))

    def test_repair_plan_protects_tests_and_paths(self):
        from aawf.program_recovery import repair_plan
        from aawf.store import canonical
        files = {'app.py':'original','test_app.py':'original'}
        for path in ('test_app.py', '../bad.py', 'unexpected.py'):
            plan = {'changes': {path:'replacement'}, 'notes': {'a':{'summary':'changed','files':[path]}}}
            with self.assertRaises(ValueError):
                repair_plan(canonical(plan), files, list(files), [{'criterion_id':'a'}], 'test_repair_1.py')

    async def test_complete_reject_partial_repair_full_repair_and_independent_review_cycle(self):
        await self.complete_cycle()

    @unittest.skipUnless(os.environ.get('AAWF_DOCKER_TESTS') == '1', 'Opt-in real Docker execution')
    async def test_real_docker_repair_cycle(self):
        status = sandbox_status()
        self.assertTrue(status['ready'], status)
        runner = DockerPython(self.files, status['image_id'])
        self.c.tools = Registry([*self.files.tools(), *runner.tools()])
        self.root.tools = tuple(self.c.tools.names())
        # Demonstrate the starting program's producer suite misses the defect.
        self.assertTrue((await self.c._tool(self.root, 'run_tests', {}))['success'])
        self.assertFalse((await self.c._tool(self.root, 'run_check', {'code': 'from app import absolute\nassert absolute(-7) == 7'}))['success'])
        await self.complete_cycle()
