import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aawf import Decision, Usage
from examples import correction_probe as probe
from examples import swarm_schedule as schedule


class RepairProvider:
    def __init__(self, wrong=False):
        self.calls = 0
        self.wrong = wrong

    def estimate(self, context, limit):
        return Usage(20, 20, .01)

    async def next(self, context, limit):
        self.calls += 1
        phase = (self.calls - 1) % 3
        last = context['last_result']
        guidance = context['candidate_checks']['correction_policy']['current_decision']
        assert guidance['stage'] == ('plan_correction_or_account', 'publish_revised_candidate', 'check_revised_candidate')[phase]
        if self.calls == 1:
            assert guidance['source_content']['starts'] == probe.seed_starts()
        if phase == 0:
            action, args = 'publish_artifact', {'type': 'correction_plan', 'title': 'Test plan',
                'content': {'check_id': last['id'], 'diagnosis': 'Smoke before index completes',
                    'change': 'Move smoke to index finish', 'expected_result': 'Dependencies and deadline pass'},
                'evidence': [last['artifact_id']]}
        elif phase == 1:
            starts = {**schedule.REFERENCE, 'smoke': 10 - self.calls} if self.wrong else dict(schedule.REFERENCE)
            action, args = 'publish_artifact', {'type': 'deployment_plan', 'title': 'Test candidate',
                'content': {'starts': starts, 'summary': 'Test correction'}, 'evidence': [last['id']]}
        else:
            action, args = 'check_candidate', {'artifact_id': last['id']}
        return Decision(action, args, Usage(2, 2, .001))


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_baseline_checker_and_seed_are_identical(self):
        task = probe.make_task(.25)
        self.assertEqual(task.context['release_case'], probe.make_contract().inputs)
        router = probe.ProbeProvider(None)
        seed = await router.next({'agent': {'role': 'worker', 'step': 0}, 'last_result': None,
            'exploration': {'assignment': {'approach_index': 0}}}, 4096)
        self.assertEqual(seed.arguments['content']['starts'], task.context['release_case']['baseline_starts'])
        self.assertEqual(schedule.violations(seed.arguments['content']['starts']),
            [{'rule': 'dependency', 'job': 'smoke', 'related_job': 'index'}])

    async def invoke(self, folder, provider, cap=.25):
        with contextlib.redirect_stdout(io.StringIO()):
            return await asyncio.wait_for(probe.run(SimpleNamespace(live=True, max_cost=cap,
                output=Path(folder)), provider=provider), 15)

    async def test_live_path_with_fake_provider_stops_on_pass_and_reconciles(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = RepairProvider()
            outcome = await self.invoke(folder, provider)
            self.assertTrue(outcome['probe_check_passed'])
            self.assertEqual(provider.calls, 3)
            self.assertEqual(outcome['routed_solver_requests'], 3)
            self.assertEqual(outcome['correction_checks'], 1)
            self.assertFalse(outcome['final_solution_accepted'])
            self.assertTrue(outcome['audit_intact'] and outcome['cost_reconciled'])
            self.assertEqual(outcome['accounted_cost_usd'], .003)
            self.assertTrue((Path(folder) / 'assessment.html').exists())
            data = json.loads((Path(folder) / 'experiment.json').read_text())
            self.assertEqual(data['provider_kind'], 'scripted_test')
            with self.assertRaisesRegex(ValueError, 'fresh'):
                await self.invoke(folder, provider)
            self.assertEqual(provider.calls, 3)

    async def test_two_bad_repairs_stop_without_more_model_calls(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = RepairProvider(wrong=True)
            outcome = await self.invoke(folder, provider)
            self.assertFalse(outcome['probe_check_passed'])
            self.assertEqual(outcome['correction_checks'], 2)
            self.assertEqual(provider.calls, 6)
            self.assertIn('allowance exhausted', outcome['worker_stop_reason'])

    async def test_budget_admission_stops_before_unaffordable_call(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = RepairProvider()
            outcome = await self.invoke(folder, provider, cap=.001)
            self.assertEqual(provider.calls, 0)
            self.assertEqual(outcome['accounted_cost_usd'], 0)
            self.assertFalse(outcome['probe_check_passed'])

    async def test_preflight_cannot_load_credentials_or_connect(self):
        with (patch.object(probe, 'openai_settings', side_effect=AssertionError('credentials')),
                patch.object(schedule, 'connection_preflight', side_effect=AssertionError('network'))):
            with contextlib.redirect_stdout(io.StringIO()):
                result = await probe.run(SimpleNamespace(live=False))
            self.assertFalse(result['model_reasoning_evaluated'])
