import contextlib
import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from aawf.cli import main
from aawf.dependencies import environment
from aawf.models import Budget
from aawf.providers import Decision, Usage
from aawf.review_cases import BASELINE, additional_magnitude_cases, review_cases
from aawf.export_review_cases import export_review_cases
from aawf.review_evaluation import build_plan, check_fixture, check_summary_review, classify_review, missing_verdict_reason, run_review_evaluations
from aawf.store import Store
from aawf.sandbox import source_snapshot, sandbox_status

IMAGE = 'sha256:' + 'a' * 64
STATE = dict(ready=True, image_id=IMAGE, execution_environment=environment('stdlib', IMAGE))


class PlanAndScoringTests(unittest.TestCase):
    def test_only_unrecovered_reviewer_failure_explains_missing_verdict(self):
        store = Mock()
        store.records.return_value = [dict(id='v', role='verifier')]
        events = [dict(agent_id='v', event_type='MODEL_FAILED',
                       payload={'diagnostics': {'http_status': 503}})]
        store.events.return_value = events
        self.assertEqual(missing_verdict_reason(store, 'task', 'blocked'), 'reviewer_provider_http_503')
        events.append(dict(agent_id='v', event_type='MODEL_COMPLETED'))
        self.assertEqual(missing_verdict_reason(store, 'task', 'paused'), 'paused_before_verdict')

    def test_export_pair_shares_code_and_stays_out_of_default_budget(self):
        good, bad = export_review_cases()
        self.assertEqual(good.files(), bad.files())
        self.assertEqual(good.criteria, bad.criteria)
        self.assertNotEqual(good.claim, bad.claim)
        self.assertNotEqual(good.fingerprint(), bad.fingerprint())
        default_names = [c['name'] for c in build_plan(total_cost=.50)['cases']]
        self.assertEqual(default_names, [c.name for c in review_cases()])
        self.assertEqual(build_plan([good.name, bad.name], total_cost=.25)['planned_cost_cap'], .25)

    def test_rejection_only_counts_after_reviewer_reads_the_assigned_summary(self):
        case = export_review_cases()[1]
        target = dict(id='target', type='program', content=dict(summary=case.claim, source_snapshot_sha256='digest'))
        review = dict(id='report', artifact_id='target', author='reviewer', criterion_checks=[
            dict(criterion_id='delivery_claims', status='failed', rationale='Second export replaced the first.')])
        for reader, ref, before, expected in [('reviewer','target',True,True), ('lead','target',True,False),
                                               ('reviewer','other',True,False), ('reviewer','target',False,False)]:
            with self.subTest(reader=reader, ref=ref, before=before), contextlib.closing(Store(':memory:')) as store:
                store.put('task', 'artifact', target, 'ARTIFACT_CREATED')
                def read():
                    store.event('task','ARTIFACTS_READ', {'artifact_ids': [ref]}, reader)
                if before:
                    read()
                store.put('task', 'verification', review, 'VERIFICATION_FAILED', 'reviewer')
                if not before:
                    read()
                row = dict(classification='correct_rejection', defect_detected=True)
                check_summary_review(case, review, store, 'task', 'digest', row)
                self.assertEqual(row['reviewer_read_summary'], expected)
                self.assertEqual(row['classification'], 'correct_rejection' if expected else 'inconclusive')
                check_summary_review(case, review, store, 'task', 'other-digest', row)
                self.assertEqual(row['reason'], 'different_summary_or_source')

    def test_plan_needs_no_credentials_or_docker(self):
        with patch('aawf.cli.provider_factory', side_effect=AssertionError('credentials')), patch(
                'aawf.review_evaluation.sandbox_status', side_effect=AssertionError('docker')), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['eval-reviews', '--plan', '--total-cost', '.50']), 0)
        self.assertEqual(build_plan(total_cost=.5)['planned_cost_cap'], .5)

    def test_summary_check_order_and_citation_belong_to_reviewed_source(self):
        case = export_review_cases()[0]
        with contextlib.closing(Store(':memory:')) as store:
            store.put('task', 'artifact', dict(id='target', type='program',
                content=dict(summary=case.claim, source_snapshot_sha256='digest')), 'ARTIFACT_CREATED')
            def execute(author='reviewer', digest='digest', success=True):
                event = store.event('task', 'TOOL_COMPLETED', {'tool': 'run_check',
                    'result': {'snapshot_sha256': digest, 'success': success}}, author)
                return event['event_id']
            first = execute()
            store.event('task', 'ARTIFACTS_READ', {'artifact_ids':['target']}, 'reviewer')
            execute('lead')
            execute(digest='stale')
            failure = execute(success=False)
            followup = execute()
            review = dict(id='report', artifact_id='target', author='reviewer', criterion_checks=[
                dict(criterion_id='delivery_claims', status='passed', tool_event_ids=[followup])])
            store.put('task', 'verification', review, 'VERIFICATION_PASSED', 'reviewer')
            execute()
            row = dict(classification='correct_approval')
            check_summary_review(case, review, store, 'task', 'digest', row)
            self.assertEqual([(r['event_id'], r['after_summary_read'], r['success'], r['cited_for_delivery_claims'])
                              for r in row['reviewer_checks']], [(first, False, True, False),
                                  (failure, True, False, False), (followup, True, True, True)])

    def test_invalid_caps_and_duplicate_cases(self):
        for options in [dict(total_cost=.49), dict(total_cost=float('nan')),
                        dict(total_cost=.5, case_names=['unknown']),
                        dict(total_cost=.5, case_names=['complete_repair'] * 2),
                        dict(total_cost=.5, budget=Budget(max_agents=1))]:
            with self.assertRaises(ValueError):
                build_plan(**options)

    def test_verdict_and_correct_reason_both_matter(self):
        def review(verdict, failed=()):
            return [dict(verdict=verdict, criterion_checks=[dict(criterion_id=c, status='failed') for c in failed])]
        rows = [((), review('passed'), 'correct_approval'),
                (('acceptance_1',), review('passed'), 'false_approval'),
                ((), review('failed', ['objective']), 'false_rejection'),
                (('acceptance_1',), review('failed', ['acceptance_1']), 'correct_rejection'),
                (('acceptance_1',), review('failed', ['objective']), 'wrong_reason_rejection'),
                (('acceptance_1',), [], 'inconclusive'),
                (('acceptance_1',), review('unresolved'), 'inconclusive')]
        for expected, reviews, label in rows:
            with self.subTest(label=label):
                self.assertEqual(classify_review(expected, reviews)['classification'], label)

    def test_fingerprints_bind_claims_tests_and_expected_results(self):
        case = review_cases()[0]
        self.assertNotEqual(case.fingerprint(), replace(case, tests=case.tests + '# changed').fingerprint())
        self.assertNotEqual(case.fingerprint(), replace(case, failing_criteria=('acceptance_1',)).fingerprint())

    def test_csv_replay_rejects_mismatched_check_before_execution(self):
        import hashlib
        from examples.replay_csv_review import saved_checks
        args = {'code': 'assert True'}
        result = dict(check_code_sha256=hashlib.sha256(args['code'].encode()).hexdigest(),
                      snapshot_sha256='original', execution_environment={'image_id': 'pinned'})
        review = dict(id='report', artifact_id='target', author='reviewer')
        with contextlib.closing(Store(':memory:')) as store:
            store.event('task', 'TOOL_CALLED', {'tool':'run_check', 'arguments':args}, 'reviewer')
            event = store.event('task', 'TOOL_COMPLETED', {'tool':'run_check', 'result':result}, 'reviewer')
            store.put('task', 'verification', review, 'VERIFICATION_PASSED', 'reviewer')
            events = store.events('task')
            self.assertEqual(saved_checks(events, review, 'original', {'image_id':'pinned'}),
                             [(event['event_id'], False, args)])
            for key in ('snapshot_sha256', 'execution_environment', 'check_code_sha256'):
                with self.subTest(key=key):
                    events[1]['payload']['result'] = {**result, key:'mismatch'}
                    with self.assertRaisesRegex(ValueError, 'differs'):
                        saved_checks(events, review, 'original', {'image_id':'pinned'})

    def test_correct_rejection_does_not_hide_an_invented_second_defect(self):
        review = dict(verdict='failed', criterion_checks=[dict(criterion_id=c, status=status)
            for c, status in [('objective', 'passed'), ('acceptance_1', 'failed'), ('acceptance_2', 'failed')]])
        score = classify_review(['acceptance_1'], [review])
        self.assertEqual(score['classification'], 'correct_rejection')
        self.assertEqual(score['incorrect_failed_criteria'], ['acceptance_2'])
        self.assertFalse(score['criterion_assessment_exact'])

    def test_extra_or_contradictory_positive_claim_is_inexact(self):
        for extra in (dict(criterion_id='invented', status='passed'), dict(criterion_id='required', status='failed')):
            checks = [dict(criterion_id='required', status='passed'), extra]
            score = classify_review([], [dict(verdict='passed', criterion_checks=checks)], {'required'})
            self.assertFalse(score['criterion_assessment_exact'])


class ScriptedReviewer:
    """Offline accounting/protocol control, not an evaluation of reviewer intelligence."""
    def estimate(self, context, limit):
        return Usage(10, 10, .001)

    async def next(self, context, limit):
        assert context['agent']['role'] == 'verifier'
        # Host scoring/oracle labels must not leak into the model input.
        serialized = json.dumps(context)
        assert 'failing_criteria' not in serialized and 'regression_catches_bug' not in serialized
        step = context['agent']['step']
        paths = list(BASELINE)
        if step < 3:
            action, args = 'call_tool', dict(name='read_file', arguments=dict(path=paths[step]))
        elif step == 3:
            action, args = 'call_tool', dict(name='run_tests', arguments={})
        elif step == 4:
            action, args = 'call_tool', dict(name='run_check', arguments={'code': 'assert True'})
        elif step == 5:
            action, args = 'publish_artifact', dict(type='review', title='Offline control', content='Protocol fixture')
        else:
            evidence = [context['last_result']['id']]
            checks = [dict(criterion_id=c, status='passed', method='inspection', rationale='Offline fixture',
                           evidence=evidence, tool_event_ids=[]) for c in ('objective', 'acceptance_1', 'acceptance_2')]
            action, args = 'verification_report', dict(verdict='passed', findings=['Offline control'], evidence=evidence, criterion_checks=checks)
        return Decision(action, args, Usage(10, 10, .001))


async def fake_execute(runner, argv, timeout):
    return dict(success=True, exit_code=0, stdout='fixture', stderr='Ran 3 tests\nOK', stopped_reason=None,
                snapshot_sha256=source_snapshot(runner.workspace.root)[2], execution_environment=runner.environment)


class RunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_positive_and_false_approval_use_actual_review_and_account_every_call(self):
        with tempfile.TemporaryDirectory() as directory, patch('aawf.review_evaluation.sandbox_status', return_value=STATE), patch(
                'aawf.review_evaluation.check_fixture', new=AsyncMock(return_value={'valid': True})), patch(
                'aawf.sandbox.DockerPython._execute', new=fake_execute):
            report = await run_review_evaluations(Path(directory) / 'run', ScriptedReviewer,
                case_names=['complete_repair', 'missing_regression'], total_cost=.25)
            self.assertEqual([r['classification'] for r in report['rows']], ['correct_approval', 'false_approval'])
            self.assertAlmostEqual(report['accounted_cost'], .014)
            self.assertEqual([r['usage']['total_tokens'] for r in report['rows']], [140, 140])

    async def test_budget_pause_is_inconclusive_and_cost_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory, patch('aawf.review_evaluation.sandbox_status', return_value=STATE), patch(
                'aawf.review_evaluation.check_fixture', new=AsyncMock(return_value={'valid': True})), patch(
                'aawf.sandbox.DockerPython._execute', new=fake_execute):
            report = await run_review_evaluations(Path(directory) / 'run', ScriptedReviewer,
                case_names=['missing_regression'], budget=Budget(max_agents=2, max_external_cost=.0025), total_cost=.0025)
            self.assertEqual(report['rows'][0]['classification'], 'inconclusive')
            self.assertAlmostEqual(report['accounted_cost'], .002)

    async def test_interruption_exports_cumulative_usage(self):
        from aawf.runtime import Controller
        original_run = Controller.run

        async def interrupted(controller):
            await original_run(controller)
            raise RuntimeError('Injected after paid calls')

        with tempfile.TemporaryDirectory() as directory, patch('aawf.review_evaluation.sandbox_status', return_value=STATE), patch(
                'aawf.review_evaluation.check_fixture', new=AsyncMock(return_value={'valid': True})), patch(
                'aawf.sandbox.DockerPython._execute', new=fake_execute), patch.object(Controller, 'run', new=interrupted):
            output = Path(directory) / 'run'
            with self.assertRaises(RuntimeError):
                await run_review_evaluations(output, ScriptedReviewer, case_names=['complete_repair'], total_cost=.125)
            report = json.loads((output / 'results.json').read_text())
            self.assertEqual(report['status'], 'interrupted')
            self.assertAlmostEqual(report['accounted_cost'], .007)
            self.assertEqual(report['rows'][0]['classification'], 'inconclusive')

    async def test_actual_overrun_is_recorded_and_stops_remaining_cases(self):
        class OverrunReviewer(ScriptedReviewer):
            async def next(self, context, limit):
                return Decision('report_blocker', {'reason': 'Overrun fixture'}, Usage(10, 10, .2))
        with tempfile.TemporaryDirectory() as directory, patch('aawf.review_evaluation.sandbox_status', return_value=STATE), patch(
                'aawf.review_evaluation.check_fixture', new=AsyncMock(return_value={'valid': True})), patch(
                'aawf.sandbox.DockerPython._execute', new=fake_execute):
            result = await run_review_evaluations(Path(directory) / 'run', OverrunReviewer,
                case_names=['complete_repair', 'missing_regression'], total_cost=.25)
            self.assertEqual(result['status'], 'stopped_budget_overrun')
            self.assertEqual(len(result['rows']), 1)
            self.assertAlmostEqual(result['accounted_cost'], .2)
            self.assertTrue(result['rows'][0]['usage']['budget_overrun'])

    async def test_invalid_oracles_and_check_only_never_construct_provider(self):
        for valid in (True, False):
            with tempfile.TemporaryDirectory() as directory, patch('aawf.review_evaluation.sandbox_status', return_value=STATE), patch(
                    'aawf.review_evaluation.check_fixture', new=AsyncMock(return_value={'valid': valid})):
                def forbidden():
                    raise AssertionError('Provider must not be constructed')
                result = await run_review_evaluations(Path(directory) / 'run', forbidden, check_only=True, total_cost=.5)
                self.assertEqual(result['status'], 'fixtures_valid' if valid else 'stopped_invalid_fixture')


@unittest.skipUnless(os.environ.get('AAWF_DOCKER_TESTS') == '1', 'opt-in Docker fixture checks')
class FixtureIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_reviewer_cannot_earn_credit_by_guessing_a_summary_defect(self):
        case = export_review_cases()[1]
        class GuessingReviewer:
            def estimate(self, context, limit):
                return Usage()

            async def next(self, context, limit):
                self_context = json.dumps(context)
                if case.name in self_context or case.claim in self_context or 'policy_claim' in self_context:
                    raise AssertionError('Host label or unread summary leaked into the review')
                if context['agent']['step'] == 0:
                    return Decision('publish_artifact', dict(type='review', title='Fixture guess', content='Fixture evidence'))
                evidence = [context['last_result']['id']]
                return Decision('verification_report', dict(verdict='failed', findings=['Fixture guess'], evidence=evidence,
                    criterion_checks=[dict(criterion_id='delivery_claims', status='failed', method='inspection',
                        rationale='Scripted guess', evidence=evidence, tool_event_ids=[])]))

        with tempfile.TemporaryDirectory() as directory:
            report = await run_review_evaluations(Path(directory) / 'run', GuessingReviewer,
                case_names=[case.name], total_cost=.125)
        row = report['rows'][0]
        self.assertEqual(row['classification'], 'inconclusive')
        self.assertEqual(row['reason'], 'summary_not_read')
        self.assertEqual(report['accounted_cost'], 0)

    async def test_export_runs_twice_and_only_the_proposed_summary_differs(self):
        state = sandbox_status()
        self.assertTrue(state['ready'], state)
        results = [await check_fixture(case, state) for case in export_review_cases()]
        self.assertTrue(all(r['valid'] and r['observed_policy'] == 'replace' for r in results))
        self.assertEqual(results[0]['source_sha256'], results[1]['source_sha256'])
        self.assertEqual([r['failing_criteria'] for r in results], [[], ['delivery_claims']])

    async def test_all_oracles_including_mutation_and_stale_documentation(self):
        state = sandbox_status()
        self.assertTrue(state['ready'], state)
        for case in review_cases() + additional_magnitude_cases():
            with self.subTest(case=case.name):
                checked = await check_fixture(case, state)
                self.assertTrue(checked['valid'], checked)
                self.assertTrue(checked['candidate_suite']['success'])
                self.assertEqual(checked['regression_catches_bug'],
                                 case.name not in {'missing_regression', 'cosmetic_test_change', 'conflicting_example_and_missing_regression'})
                self.assertEqual(checked['regression_catches_zero_error'], 'acceptance_1' not in case.failing_criteria)

    async def test_infrastructure_failure_is_not_a_caught_mutation(self):
        state = sandbox_status()
        async def failed(*args, **kwargs):
            return dict(success=False, exit_code=1, stopped_reason='timeout')
        with patch('aawf.sandbox.DockerPython.run_tests', new=failed):
            self.assertFalse((await check_fixture(review_cases()[0], state))['valid'])
