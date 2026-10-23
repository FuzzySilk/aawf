import contextlib
import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aawf.cli import main
from aawf.dependencies import environment
from aawf.models import Budget
from aawf.providers import Decision, Usage
from aawf.review_cases import BASELINE, review_cases
from aawf.review_evaluation import build_plan, check_fixture, classify_review, run_review_evaluations
from aawf.sandbox import source_snapshot, sandbox_status

IMAGE = 'sha256:' + 'a' * 64
STATE = dict(ready=True, image_id=IMAGE, execution_environment=environment('stdlib', IMAGE))


class PlanAndScoringTests(unittest.TestCase):
    def test_plan_needs_no_credentials_or_docker(self):
        with patch('aawf.cli.provider_factory', side_effect=AssertionError('credentials')), patch(
                'aawf.review_evaluation.sandbox_status', side_effect=AssertionError('docker')), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['eval-reviews', '--plan', '--total-cost', '.50']), 0)
        self.assertEqual(build_plan(total_cost=.5)['planned_cost_cap'], .5)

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

    def test_correct_rejection_does_not_hide_an_invented_second_defect(self):
        review = dict(verdict='failed', criterion_checks=[dict(criterion_id=c, status=status)
            for c, status in [('objective', 'passed'), ('acceptance_1', 'failed'), ('acceptance_2', 'failed')]])
        score = classify_review(['acceptance_1'], [review])
        self.assertEqual(score['classification'], 'correct_rejection')
        self.assertEqual(score['incorrect_failed_criteria'], ['acceptance_2'])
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
    async def test_all_oracles_including_mutation_and_stale_documentation(self):
        state = sandbox_status()
        self.assertTrue(state['ready'], state)
        for case in review_cases():
            with self.subTest(case=case.name):
                checked = await check_fixture(case, state)
                self.assertTrue(checked['valid'], checked)
                self.assertTrue(checked['candidate_suite']['success'])
                self.assertEqual(checked['regression_catches_bug'], 'acceptance_1' not in case.failing_criteria)

    async def test_infrastructure_failure_is_not_a_caught_mutation(self):
        state = sandbox_status()
        async def failed(*args, **kwargs):
            return dict(success=False, exit_code=1, stopped_reason='timeout')
        with patch('aawf.sandbox.DockerPython.run_tests', new=failed):
            self.assertFalse((await check_fixture(review_cases()[0], state))['valid'])
