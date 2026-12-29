import asyncio
import copy
import json
import tempfile
import time
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aawf import Controller, Task
from aawf.continuation import task_from_dict
from aawf.report import report_html, report_markdown
from aawf.sandbox import DockerPython, enable_program_workflow, source_snapshot
from aawf.store import Store
from aawf.tools import FileWorkspace, PolicyDenied, Registry, Tool
from aawf.validation import requirements
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks


class ValidationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name)/'trace.sqlite')
        self.files = FileWorkspace(Path(self.temp.name)/'files')
        self.c = Controller(Task('Build an absolute-value function', ('Negative inputs return positive values.', 'README has reproducible examples.')),
                            IdleProvider(), self.store, Registry(self.files.tools()))
        self.c.started = time.monotonic()
        self.root = self.c._new_agent(self.c.task.objective, role='lead')
        self.c.root_id = self.root.id
        self.candidate = self.c._publish(self.root, 'program', 'Candidate', 'Candidate under review')
        self.verifier = self.c.agents[self.c._verify(self.root, self.candidate['id'])['agent_id']]
        self.evidence = self.c._publish(self.verifier, 'review', 'Checks', 'Independent inspection')['id']

    async def asyncTearDown(self):
        for job in self.c.runners.values():
            job.cancel()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        self.store.close()
        self.temp.cleanup()

    def checks(self):
        return inspection_checks(self.c.task, [self.evidence])

    def report(self, rows, verdict='passed'):
        return self.c._report(self.verifier, verdict, ['Requirement assessment'], [self.evidence], criterion_checks=rows)

    async def test_target_quotes_require_exact_current_content_and_owned_sources(self):
        from tests.test_communication import team
        from aawf.review_protocol import review_schema, validate_review_shape
        from aawf.validation import report_covers_contract
        self.c.task = replace(team(), evidence_packets=['Reinstall 2.3 changes binaries only', ''])
        rows = self.checks()
        ctx = self.c._context(self.verifier)
        schema = review_schema(ctx)
        self.assertIn('target_quotes',schema['properties']['criterion_checks']['items']['anyOf'][0]['required'])
        with self.assertRaises(PolicyDenied):
            self.report(rows)
        for invalid in ([], ['  '], ['Candidate', 'Candidate'], ['Reinstall 2.3 changes binaries only'],
                        ['Independent inspection'], ['candidate under review'], ['Candidate','prior draft']):
            with self.assertRaisesRegex(PolicyDenied,'objective'):
                self.report([dict(rows[0],target_quotes=invalid)])
        self.assertEqual(self.store.records(self.c.id,'verification'),[])
        rows[0]['target_quotes'] = ['Candidate', 'under review']
        validate_review_shape(dict(verdict='passed', findings=['Checked'], confidence=None,
                                   evidence=[self.evidence],criterion_checks=rows))
        report = self.report(rows)
        self.assertTrue(self.c._verified(self.candidate['id']))
        md = report_markdown({'verification':[report], 'artifacts':[], 'agents':[]})
        self.assertIn('Host-matched excerpts',md)
        self.assertIn('> under review',md)
        self.assertFalse(report_covers_contract(self.c.task, report, 'different content'))

    async def test_rejected_source_quote_reviewer_correction_and_fresh_review(self):
        from aawf import Decision
        from tests.test_communication import team
        from aawf.providers import Usage

        source = 'Reinstall 2.3 changes binaries only'
        first = 'Hold the release.'
        corrected = first + ' ' + source + '.'
        task = replace(team(), objective='Explain the reinstall', evidence_packets=[source, ''])
        class Fixture(IdleProvider):
            async def next(self, ctx, limit):
                a, last = ctx['agent'], ctx['last_result'] or {}
                def act(action, **args):
                    return Decision(action, args, Usage(1,1))
                def publish(body):
                    return act('publish_artifact', type='finding', title='Inspection', content=body)
                if a['role'] == 'worker':
                    if a['step'] == 0:
                        return publish('Notes')
                    return act('complete_agent', summary='Done', artifacts=[last['id']])
                if a['role'] == 'verifier':
                    if a['step'] == 0:
                        return publish(source)
                    own = [r['id'] for r in ctx['artifact_index'] if r['author'] == a['id']]
                    rows = inspection_checks(task, own)
                    if 'error' in last:
                        assert 'target_quotes' in last['error']
                        rows[0].update(status='failed', target_quotes=[], rationale='Reinstall omitted')
                    else:
                        rows[0].update(target_quotes=[source])
                    return act('verification_report', verdict=rows[0]['status'], findings=['Checked'],
                               criterion_checks=rows, evidence=own)
                if a['step'] == 0:
                    return publish(first)
                if last.get('type') == 'finding':
                    return act('request_verification', artifact_id=last['id'])
                status = [v for v in ctx['verification_status'] if v['status']=='passed']
                if status:
                    return act('complete_agent', summary='Reviewed', artifacts=[status[0]['artifact_id']])
                if any(v['status']=='failed' for v in ctx['verification_status']):
                    if not any(v['status']=='pending' for v in ctx['verification_status']):
                        return publish(corrected)
                return act('wait', agent_ids=[r['id'] for r in ctx['agents'] if r['role']=='verifier'])

        controller = Controller(task, Fixture(), self.store)
        result = await controller.run()
        reports = self.store.records(controller.id, 'verification')
        self.assertTrue(result.verified)
        self.assertEqual([r['verdict'] for r in reports], ['failed','passed'])
        self.assertEqual(len({r['author'] for r in reports}),2)
        self.assertEqual(len({r['artifact_id'] for r in reports}),2)
        self.assertEqual(sum(e['event_type']=='POLICY_BLOCKED' for e in self.store.events(controller.id)),1)
        self.assertTrue(self.store.verify_integrity())

    async def test_native_report_still_requires_independent_owned_evidence(self):
        from aawf.providers import OpenAIProvider
        from tests.test_action_protocol import response
        provider = OpenAIProvider('test', 1, 1, api_key='test')
        args = dict(verdict='passed', findings=['Reviewed'], evidence=[self.evidence],
                    confidence=None, criterion_checks=self.checks())
        def decision(value):
            return provider._parse_response(response(output=[dict(type='function_call',
                name='aawf_verification_report', arguments=json.dumps(value))]))
        parsed = decision(args)
        with self.assertRaises(PolicyDenied):
            await self.c.dispatch(self.root, parsed.action, parsed.arguments)
        forged = decision({**args, 'evidence': ['artifact_forged']})
        with self.assertRaises(ValueError):
            await self.c.dispatch(self.verifier, forged.action, forged.arguments)
        borrowed = decision({**args, 'evidence': [self.candidate['id']]})
        with self.assertRaises(PolicyDenied):
            await self.c.dispatch(self.verifier, borrowed.action, borrowed.arguments)
        self.assertEqual(self.store.records(self.c.id, 'verification'), [])
        await self.c.dispatch(self.verifier, parsed.action, parsed.arguments)
        self.assertTrue(self.c._verified(self.candidate['id']))
        self.assertTrue(self.store.verify_integrity())

    async def test_missing_failed_unverified_duplicate_unknown_and_malformed_checks_cannot_pass(self):
        variants = [None, [], self.checks()[:-1]]
        for status in ('failed', 'unverified'):
            rows = self.checks(); rows[-1]['status'] = status; variants.append(rows)
        rows = self.checks(); rows[-1]['criterion_id'] = 'objective'; variants.append(rows)
        rows = self.checks(); rows[-1]['criterion_id'] = 'invented'; variants.append(rows)
        rows = self.checks(); rows[-1]['rationale'] = ' '; variants.append(rows)
        rows = self.checks(); rows[-1]['evidence'] = []; variants.append(rows)
        rows = self.checks(); rows[-1]['extra'] = True; variants.append(rows)
        for rows in variants:
            with self.subTest(rows=rows), self.assertRaises((PolicyDenied, ValueError)):
                self.report(rows)
        self.assertEqual(self.store.records(self.c.id, 'verification'), [])
        with self.assertRaises(PolicyDenied):
            await self.c._complete(self.root, 'premature', [self.candidate['id']])

    async def test_every_requirement_is_preserved_on_early_failed_review(self):
        rows = self.checks()[:1]; rows[0]['status'] = 'failed'
        report = self.report(rows, 'failed')
        self.assertEqual([r['status'] for r in report['criterion_checks']], ['failed', 'unverified', 'unverified'])
        self.assertFalse(self.c._verified(self.candidate['id']))
        self.assertEqual(self.c._review_status(self.candidate['id'])['reports'][0]['criterion_checks'], report['criterion_checks'])

    async def test_overall_verdict_must_agree_with_criterion_results(self):
        for verdict in ('failed', 'unresolved'):
            with self.subTest(verdict=verdict), self.assertRaises(PolicyDenied):
                self.report(self.checks(), verdict)
        self.assertEqual(self.store.records(self.c.id, 'verification'), [])
        self.assertIn(self.verifier.status, ('pending', 'running'))
        self.report(self.checks())
        self.assertTrue(self.c._verified(self.candidate['id']))

    async def test_checks_follow_existing_tool_budget_and_verifier_cannot_edit_source(self):
        with self.assertRaisesRegex(PolicyDenied, 'not granted'):
            await self.c._tool(self.verifier, 'write_file', {'path': 'app.py', 'content': 'tampered'})
        self.c.tools.register(Tool('run_check', 'Test fixture', lambda code: {'success': False}, cost=.01))
        self.verifier.tools += ('run_check',)
        before = self.c.ledger.totals(self.root.id)['external_cost']
        result = await self.c._tool(self.verifier, 'run_check', {'code': 'assert False'})
        self.assertFalse(result['success'])
        self.assertEqual(self.c.ledger.tool_calls, 1)
        self.assertAlmostEqual(self.c.ledger.totals(self.root.id)['external_cost'], before + .01)

    async def test_producer_or_other_verifier_evidence_is_not_independent(self):
        rows = self.checks(); rows[0]['evidence'] = [self.candidate['id']]
        with self.assertRaisesRegex(PolicyDenied, 'own published'):
            self.c._report(self.verifier, 'passed', ['claim'], [self.evidence, self.candidate['id']], criterion_checks=rows)
        other = self.c._new_agent('Other review', self.root, role='verifier', verification_target=self.candidate['id'])
        ref = self.c._publish(other, 'review', 'Other evidence', 'Other review')['id']
        rows[0]['evidence'] = [ref]
        with self.assertRaises(PolicyDenied):
            self.c._report(self.verifier, 'passed', ['claim'], [self.evidence, ref], criterion_checks=rows)
        self.assertNotIn(ref, str(self.c._context(self.verifier)))

    async def test_execution_claims_need_own_real_successful_events(self):
        rows = self.checks(); rows[1]['method'] = 'execution'
        for agent, tool, success in [(self.root, 'run_check', True), (self.verifier, 'read_file', True), (self.verifier, 'run_check', False)]:
            event = self.c.emit('TOOL_COMPLETED', {'tool': tool, 'result': {'success': success}}, agent)
            rows[1]['tool_event_ids'] = [event['event_id']]
            with self.assertRaises(PolicyDenied):
                self.report(rows)
        rows[1]['tool_event_ids'] = ['invented']
        with self.assertRaises(PolicyDenied):
            self.report(rows)
        event = self.c.emit('TOOL_COMPLETED', {'tool': 'run_check', 'result': {'success': True}}, self.verifier)
        rows[1]['tool_event_ids'] = [event['event_id']]
        self.assertEqual(self.c._context(self.verifier)['execution_evidence'][-1]['event_id'], event['event_id'])
        self.report(rows)
        await self.c._complete(self.root, 'complete', [self.candidate['id']])
        self.assertIsNotNone(self.c.final)
        self.assertTrue(self.store.verify_integrity())

    async def test_contract_changes_invalidate_review_and_legacy_checkpoints_keep_legacy_semantics(self):
        self.report(self.checks())
        self.assertTrue(self.c._verified(self.candidate['id']))
        self.c.task = replace(self.c.task, acceptance_criteria=('A new criterion',))
        self.assertFalse(self.c._verified(self.candidate['id']))
        encoded = asdict(self.c.task)
        self.assertEqual(requirements(task_from_dict(encoded)), requirements(self.c.task))
        del encoded['validation_version']
        self.assertEqual(requirements(task_from_dict(encoded)), [])

    async def test_program_suite_alone_is_insufficient_and_old_snapshot_probe_cannot_pass(self):
        for name, content in {'app.py': 'def absolute(x): return x', 'test_app.py': '# positive-only suite', 'README.md': 'usage'}.items():
            self.files.write(name, content)
        digest = source_snapshot(self.files.root)[2]
        candidate = self.c._publish(self.root, 'program', 'Current', {'source_snapshot_sha256': digest, 'filenames': list(source_snapshot(self.files.root)[0])})
        self.verifier.verification_target = candidate['id']
        enable_program_workflow(self.c, self.files)
        self.c.emit('TOOL_COMPLETED', {'tool': 'run_tests', 'result': {'success': True, 'snapshot_sha256': digest,
                    'test_selection': {'start_directory': '.', 'pattern': 'test*.py'}}}, self.verifier)
        for name in source_snapshot(self.files.root)[0]:
            await self.c._tool(self.verifier, 'read_file', {'path': name})
        with self.assertRaisesRegex(PolicyDenied, 'own run_check'):
            self.report(self.checks())
        old = self.c.emit('TOOL_COMPLETED', {'tool': 'run_check', 'result': {'success': True, 'snapshot_sha256': 'old'}}, self.verifier)
        with self.assertRaisesRegex(PolicyDenied, 'own run_check'):
            self.report(self.checks())
        self.c.emit('TOOL_COMPLETED', {'tool': 'run_check', 'result': {'success': True, 'snapshot_sha256': digest}}, self.verifier)
        rows = self.checks(); rows[0].update(method='execution', tool_event_ids=[old['event_id']])
        with self.assertRaisesRegex(PolicyDenied, 'different source'):
            self.report(rows)
        self.report(self.checks())

    async def test_reports_distinguish_missing_inspection_execution_and_escape_content(self):
        rows = self.checks(); rows[-1].update(status='unverified', rationale='<script>bad</script>')
        report = self.report(rows, 'unresolved')
        data = {'verification': [report], 'artifacts': [], 'agents': []}
        md = report_markdown(data)
        self.assertIn('UNVERIFIED', md)
        self.assertIn('README has reproducible examples.', md)
        self.assertIn('Inspection (reviewer judgment)', md)
        self.assertNotIn('<script>', report_html(data))
        self.assertIn('No independent requirement checklist', report_markdown({}))


class IndependentCheckUnitTests(unittest.IsolatedAsyncioTestCase):
    async def test_code_bounds_transport_and_no_host_source_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            files = FileWorkspace(temp); files.write('app.py', 'value = 3')
            runner = DockerPython(files, 'sha256:' + 'a'*64)
            before = source_snapshot(temp)[2]
            code = 'import app\nassert app.value == 3\nprint("checked")'
            with patch.object(runner, '_execute', new=AsyncMock(return_value={'success': True})) as execute:
                result = await runner.run_check(code)
                execute.assert_awaited_once_with(['-c', code], 30)
                self.assertIn('check_code_sha256', result)
                for value in ('', None, 'x'*24001, '\0'):
                    with self.assertRaises(ValueError):
                        await runner.run_check(value)
                self.assertEqual(execute.await_count, 1)
            self.assertEqual(source_snapshot(temp)[2], before)
            from aawf.providers import OpenAIProvider
            from tests.test_action_protocol import response
            provider = OpenAIProvider('test', 1, 1, api_key='test-only')
            decision = provider._parse_response(response(output=[{'type': 'function_call', 'name': 'aawf_run_check', 'arguments': json.dumps({'code': code})}]))
            self.assertEqual(decision.arguments, {'name': 'run_check', 'arguments': {'code': code}})
            payload = provider._payload({'tools': [{'name': 'read_file'}]}, 100)
            self.assertNotIn('aawf_run_check', str(payload['tools']))
