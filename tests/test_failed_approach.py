import asyncio
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aawf import Decision, Usage
from aawf.store import Store
from examples import failed_approach as profile
from examples import live_worker_recovery as runner
from tests.test_live_worker_recovery import MixedControl


REFUTATION = {'job': 'smoke', 'path': ['backup', 'schema', 'copy', 'index'],
              'earliest_start': 12, 'summary': '3+2+4+3=12 > 11; only the fixed-start restriction fails.'}
BOUND = {'job': 'cutover', 'path': ['backup', 'schema', 'copy', 'index', 'smoke'],
         'earliest_start': 14, 'summary': 'A dependency lower bound, not a complete plan.'}


class InvestigationControl(MixedControl):
    async def next(self, context, limit):
        if context['agent']['role'] != 'worker':
            return await super().next(context, limit)
        self.calls += 1
        index = context['exploration']['assignment']['approach_index']
        step, last = context['agent']['step'], context['last_result']
        if step == 0:
            action, args = 'publish_artifact', {'type': 'hypothesis_refutation' if index == 0 else 'dependency_bound',
                'title': 'Scripted control evidence', 'content': REFUTATION if index == 0 else BOUND}
        elif step == 1:
            action, args = 'check_candidate', {'artifact_id': last['id']}
        elif step == 2:
            action, args = 'publish_artifact', {'type': 'investigation_report', 'title': 'Bounded investigation',
                'content': {'outcome': 'negative' if index == 0 else 'partial',
                    'work_performed': 'Local scripted fixture; live worker reasoning is not tested here.',
                    'findings': ['Dependency bound checked.'], 'limitations': ['No complete schedule supplied.'],
                    'next_steps': ['Lead can synthesize a plan from retained evidence.']},
                'evidence': [last['artifact_id']]}
        else:
            action, args = 'complete_agent', {'summary': 'Investigation accounted', 'artifacts': [last['id']]}
        return Decision(action, args, Usage(1, 1, .001))


class BoundCheckerTests(unittest.TestCase):
    def test_refutation_and_partial_bound_are_valid_but_not_final_solutions(self):
        self.assertEqual(profile.check('hypothesis_refutation', REFUTATION, profile.INPUTS), [])
        self.assertEqual(profile.check('dependency_bound', BOUND, profile.INPUTS), [])
        self.assertTrue(profile.check('deployment_plan', REFUTATION, profile.INPUTS))
        self.assertEqual(profile.preflight()['api_calls'], 0)

    def test_false_arithmetic_paths_and_wrong_scope_are_rejected(self):
        changes = [{'earliest_start': 11}, {'earliest_start': True}, {'path': ['backup', 'index']},
                   {'path': ['backup', 'schema', 'copy', 'index', 'smoke']}, {'path': []},
                   {'path': [['backup']]}, {'job': []}, {'summary': ''}, {'extra': 1},
                   {'path': ['index'], 'earliest_start': 3}]
        for change in changes:
            with self.subTest(change=change):
                self.assertTrue(profile.check('hypothesis_refutation', REFUTATION | change, profile.INPUTS))
        self.assertTrue(profile.check('hypothesis_refutation', BOUND, profile.INPUTS))

    def test_final_can_relax_hypothesis_but_not_release_constraints(self):
        good = {'starts': profile.schedule.REFERENCE, 'summary': 'Valid final'}
        self.assertEqual(profile.check('deployment_plan', good, profile.INPUTS), [])
        self.assertTrue(profile.check('deployment_plan', good | {'starts': profile.INPUTS['baseline_starts']}, profile.INPUTS))
        self.assertTrue(profile.check('deployment_plan', good | {'starts': good['starts'] | {'cutover': 15}}, profile.INPUTS))


class FailedApproachControls(unittest.IsolatedAsyncioTestCase):
    async def invoke(self, provider=None, count=30, cap=1):
        provider = provider or InvestigationControl()
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            path = Path(folder)/'trial'
            result = await asyncio.wait_for(runner.run(SimpleNamespace(live=True, profile='failed-approach',
                max_cost=cap, max_live_calls=count, output=path), provider), 30)
            saved = json.loads((path/'result.json').read_text())
            store = Store.readonly(path/'trace.sqlite')
            try:
                events = store.events(saved['task_id'])
                artifacts = store.records(saved['task_id'], 'artifact')
                agents = store.records(saved['task_id'], 'agent')
            finally: store.close()
            attempts = [e['payload'] for e in events if e['event_type'] == 'EXPLORATION_ATTEMPT_COMPLETED']
            lead = next(a['id'] for a in agents if a['role'] == 'lead')
            return result, (events, artifacts, attempts, saved['evidence'], lead)

    async def test_full_recovery_retains_negative_and_partial_work_with_independent_review(self):
        result, data = await self.invoke()
        self.assertTrue(result['final_accepted'] and result['accepted_recovery_chain'])
        self.assertTrue(result['independent_review_passed'] and result['worker_evidence_retained'])
        self.assertTrue(result['audit_intact'] and result['cost_reconciled'])
        self.assertFalse(result['live_worker_recovery_observed'])  # Scripted controls cannot be called live evidence.
        self.assertFalse(result['causal_recovery_benefit_established'])
        self.assertEqual(len(profile.recovery_chains(*data)), 1)
        self.assertCountEqual([r['outcome'] for r in result['worker_outcomes']], ['negative', 'partial'])

    async def test_completed_reuse_is_not_mislabeled_recovery(self):
        result, _ = await self.invoke(MixedControl(('candidate', 'partial')))
        self.assertTrue(result['final_accepted'])
        self.assertFalse(result['accepted_recovery_chain'])
        self.assertEqual(result['recovery_choices'], ['reuse_evidence'])

    async def test_missing_report_invalid_final_and_unaccounted_worker_still_fail(self):
        for provider in [InvestigationControl(omit=True), InvestigationControl(wrong_final=True),
                         MixedControl(unaccounted=True)]:
            result, _ = await self.invoke(provider)
            self.assertFalse(result['final_accepted'])
            self.assertFalse(result['accepted_recovery_chain'])
            self.assertTrue(result['audit_intact'] and result['cost_reconciled'])

    async def test_false_recovery_chains_rejected_even_with_correct_final(self):
        _, original = await self.invoke()
        for mutation in ('unchecked_refutation', 'unsupported_refutation', 'wrong_worker', 'not_negative',
                         'unchecked_repair', 'missing_closure', 'no_actions', 'excess_actions',
                         'late_check', 'reused_final'):
            with self.subTest(mutation=mutation):
                events, artifacts, attempts, finals, lead = copy.deepcopy(original)
                refutation = next(a for a in artifacts if a['type'] == 'hypothesis_refutation')
                decision = next(a for a in artifacts if a['type'] == 'recovery_decision')
                closure = next(a for a in artifacts if a['type'] == 'recovery_result')
                draft = next(a for a in artifacts if a['title'] == 'Follow-up mixed schedule')
                if mutation in ('unchecked_refutation', 'unchecked_repair', 'late_check'):
                    ref = refutation['id'] if mutation == 'unchecked_refutation' else draft['id']
                    target = next(e for e in events if e['event_type'] == 'CANDIDATE_CHECK_COMPLETED'
                                  and e['payload']['record']['artifact_id'] == ref)
                    if mutation == 'late_check': events.remove(target); events.append(target)
                    else: target['payload']['record']['passed'] = False
                elif mutation == 'unsupported_refutation': refutation['content']['earliest_start'] = 99
                elif mutation == 'wrong_worker': decision['content']['worker_id'] = 'unrelated'
                elif mutation == 'not_negative':
                    for attempt in attempts: attempt['outcome'] = 'partial'
                elif mutation == 'missing_closure':
                    for artifact in artifacts:
                        artifact['evidence'] = [r for r in artifact['evidence'] if r != closure['id']]
                elif mutation == 'no_actions': events = [e for e in events if e['event_type'] != 'RECOVERY_ACTION_STARTED']
                elif mutation == 'excess_actions': decision['content']['max_actions'] = 0
                elif mutation == 'reused_final': finals = [draft['id']]
                self.assertEqual(profile.recovery_chains(events, artifacts, attempts, finals, lead), [])

    async def test_shared_call_and_budget_cutoffs_preserve_accounting(self):
        for count, cap, calls in [(2, 1, 2), (30, .001, 0)]:
            provider = InvestigationControl()
            result, _ = await self.invoke(provider, count, cap)
            self.assertEqual(provider.calls, calls)
            self.assertEqual(result['model_calls'], calls)
            self.assertFalse(result['accepted_recovery_chain'])
            self.assertTrue(result['audit_intact'] and result['cost_reconciled'])

    async def test_keyless_preflight_and_fresh_output_guard(self):
        with patch.object(runner, 'openai_settings', side_effect=AssertionError('credentials')), contextlib.redirect_stdout(io.StringIO()):
            result = await runner.run(SimpleNamespace(live=False, profile='failed-approach'))
            self.assertTrue(result['restricted_hypothesis_refutable'] and result['overall_task_feasible'])
            self.assertFalse(result['forced_worker_outcomes'])
            for profile, excessive in [('failed-approach', 2.01), ('baseline', 1.01)]:
                with self.subTest(profile=profile), self.assertRaisesRegex(ValueError, 'cost cap'):
                    await runner.run(SimpleNamespace(live=True, profile=profile, max_cost=excessive))
            with tempfile.TemporaryDirectory() as folder:
                with self.assertRaisesRegex(ValueError, 'fresh'):
                    await runner.run(SimpleNamespace(live=True, profile='failed-approach', max_cost=1,
                        max_live_calls=30, output=Path(folder)))
