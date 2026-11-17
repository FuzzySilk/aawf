import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from dataclasses import replace
from unittest.mock import patch

from aawf import Decision, Usage
from examples import lead_recovery_trial as trial
from examples import swarm_schedule as schedule
from tests.validation_fixtures import inspection_checks


class TrialControl:
    def __init__(self, stop=False):
        self.calls = 0
        self.stop = stop

    def estimate(self, context, limit): return Usage(20, 20, .01)

    async def next(self, context, limit):
        self.calls += 1
        role, last = context['agent']['role'], context['last_result']
        if role == 'verifier':
            assert 'lead_recovery' not in context and context['messages'] == []
            if context['agent']['step'] == 0:
                assert schedule.valid_plan(context['snapshot']['artifact'])
                action, args = 'publish_artifact', {'type': 'review', 'title': 'Independent inspection',
                    'content': 'Recalculated each dependency, resource interval and final finish at 15. This is inspection, not deployment.'}
            else:
                refs = [last['id']]
                action, args = 'verification_report', {'verdict': 'passed', 'findings': ['Schedule inspected'],
                    'evidence': refs, 'criterion_checks': inspection_checks(context['validation_requirements'], refs)}
        elif self.stop:
            action, args = 'report_blocker', {'reason': 'Scripted refusal to continue'}
        else:
            recovery = context['lead_recovery']; active = recovery['open_followup']
            artifacts = context['artifact_index']
            reports = [s['report_id'] for s in recovery['sources']]
            decision = next((a for a in artifacts if a['type'] == 'recovery_decision'), None)
            result = next((a for a in artifacts if a['type'] == 'recovery_result'), None)
            final = next((a for a in artifacts if a['title'] == 'Final inspected schedule'), None)
            if not decision:
                source = next(s for s in recovery['sources'] if s['outcome'] == 'negative')
                action, args = 'publish_artifact', {'type': 'recovery_decision', 'title': 'Bounded follow-up',
                    'content': {'worker_id': source['worker_id'], 'state_token': source['state_token'],
                        'choice': 'lead_followup', 'reason': 'Seed failed; investigate repair', 'change': 'Inspect a revised schedule',
                        'expected_result': 'A checked candidate or honest blocker', 'max_actions': 4}, 'evidence': [source['report_id']]}
            elif active:
                draft = next((a for a in artifacts if a['title'] == 'Follow-up draft'), None)
                if active['used_actions'] == 0:
                    action, args = 'publish_artifact', {'type': 'deployment_plan', 'title': 'Follow-up draft',
                        'content': {'starts': schedule.REFERENCE, 'summary': 'Smoke moves from 11 to 12; planning inspection only.'},
                        'evidence': [decision['id'], *reports]}
                elif active['used_actions'] == 1:
                    action, args = 'check_candidate', {'artifact_id': draft['id']}
                else:
                    action, args = 'publish_artifact', {'type': 'recovery_result', 'title': 'Follow-up accounted',
                        'content': {'decision_id': decision['id'], 'outcome': 'findings', 'summary': 'Changed schedule passed deterministic checks.'},
                        'evidence': [decision['id'], draft['id']]}
            elif not final:
                action, args = 'publish_artifact', {'type': 'deployment_plan', 'title': 'Final inspected schedule',
                    'content': {'starts': schedule.REFERENCE, 'summary': 'Move smoke to 12; retain both scripted investigations. Inspection only.'},
                    'evidence': [result['id'], *reports]}
            else:
                status = next(r['status'] for r in context['verification_status'] if r['artifact_id'] == final['id'])
                action, args = ('request_verification', {'artifact_id': final['id']}) if status == 'unreviewed' else (
                    ('complete_agent', {'summary': 'Recovered and independently inspected', 'artifacts': [final['id']]})
                    if status == 'passed' else ('wait', {}))
        return Decision(action, args, Usage(2, 2, .001))


class RecoveryTrialTests(unittest.IsolatedAsyncioTestCase):
    async def invoke(self, path, provider, cap=.5):
        with contextlib.redirect_stdout(io.StringIO()):
            return await asyncio.wait_for(trial.run(SimpleNamespace(live=True, max_cost=cap, output=Path(path)), provider), 20)

    async def test_trial_completes_recovery_and_independent_final_review(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = TrialControl()
            result = await self.invoke(folder, provider)
            self.assertTrue(result['final_accepted'] and result['recovery_evidence_retained'])
            self.assertTrue(result['independent_review_passed'] and result['cost_reconciled'] and result['audit_intact'])
            self.assertEqual(result['decisions'], 1); self.assertEqual(result['followup_actions'], 2)
            self.assertEqual(result['model_requests_by_role']['verifier'], 2)
            self.assertEqual(sum(result['model_requests_by_role'].values()), provider.calls)
            self.assertAlmostEqual(result['accounted_cost_usd'], provider.calls * .001)
            manifest = json.loads((Path(folder)/'experiment.json').read_text())
            self.assertEqual(manifest['provider_kind'], 'scripted_test')
            self.assertNotIn('api_key', manifest['model'])
            with self.assertRaisesRegex(ValueError, 'fresh'):
                await self.invoke(folder, provider)

    async def test_unaffordable_call_never_reaches_provider(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = TrialControl()
            result = await self.invoke(folder, provider, .001)
            self.assertFalse(result['final_accepted']); self.assertEqual(provider.calls, 0)
            self.assertEqual(result['accounted_cost_usd'], 0)

    async def test_blocker_is_not_accepted_as_recovered(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = TrialControl(stop=True)
            result = await self.invoke(folder, provider)
            self.assertFalse(result['final_accepted']); self.assertFalse(result['recovery_evidence_retained'])
            self.assertEqual(provider.calls, 1)

    async def test_offline_preflight_never_loads_credentials_or_connects(self):
        with (patch.object(trial, 'openai_settings', side_effect=AssertionError('credentials')),
              patch.object(schedule, 'connection_preflight', side_effect=AssertionError('network')),
              contextlib.redirect_stdout(io.StringIO())):
            result = await trial.run(SimpleNamespace(live=False))
        self.assertTrue(result['v8_single_baseline']); self.assertEqual(result['api_calls'], 0)

    async def test_repair_prose_and_rechecking_old_draft_do_not_approve_bad_content(self):
        class UnappliedRepair(TrialControl):
            async def next(self, context, limit):
                active = context.get('lead_recovery', {}).get('open_followup')
                if not active:
                    return await super().next(context, limit)
                self.calls += 1
                current = context['lead_recovery']['current_decision']
                used = active['used_actions']
                if used == 0:
                    return Decision('publish_artifact', {'type': 'deployment_plan', 'title': 'Misleading summary',
                        'content': {'starts': trial.probe.seed_starts(),
                            'summary': 'Smoke now starts at 12; all constraints pass.'}})
                draft = next(a for a in context['artifact_index'] if a['title'] == 'Misleading summary')
                if used == 1:
                    assert current['candidate']['check_status'] == 'unchecked'
                    return Decision('check_candidate', {'artifact_id': draft['id']})
                if used == 2:
                    check = context['last_result']
                    assert not check['passed'] and current['candidate']['check_status'] == 'failed'
                    return Decision('publish_artifact', {'type': 'correction_plan', 'title': 'Repair intent only',
                        'content': {'check_id': check['id'], 'diagnosis': 'Smoke starts before index ends.',
                            'change': 'Move smoke from 11 to 12.', 'expected_result': 'Dependencies should pass.'},
                        'evidence': [draft['id']]})
                if used == 3:
                    assert current['candidate']['artifact_id'] == draft['id']
                    assert current['candidate']['check_status'] == 'failed'
                    correction = context['candidate_checks']['correction_policy']['current_decision']
                    assert correction['stage'] == 'publish_revised_candidate'
                    return Decision('check_candidate', {'artifact_id': draft['id']})
                assert context['last_result']['cached'] and not context['last_result']['passed']
                assert current['stage'] == 'close_followup' and current['remaining_actions'] == 0
                return Decision('report_blocker', {'reason': 'Repair plan was not applied; follow-up allowance exhausted.'})

        with tempfile.TemporaryDirectory() as folder:
            result = await self.invoke(folder, UnappliedRepair())
            self.assertFalse(result['final_accepted'] or result['independent_review_passed'])
            self.assertEqual(result['followup_actions'], 4)
            self.assertEqual(result['model_requests_by_role']['verifier'], 0)
            self.assertTrue(result['cost_reconciled'] and result['audit_intact'])

    async def test_three_call_probe_stops_after_checked_candidate_and_closure(self):
        class ThreeActions(TrialControl):
            async def next(self, context, limit):
                assert context['agent']['role'] == 'lead'
                active = context['lead_recovery']['open_followup']
                if active and active['used_actions']:
                    self.calls += 1
                    draft = next(a for a in context['artifact_index'] if a['title'] == 'Follow-up draft')
                    return Decision('finish_followup', {'decision_id': active['decision_id'], 'outcome': 'findings',
                        'summary': 'Candidate checked, probe only', 'evidence': [draft['id']]})
                decision = await super().next(context, limit)
                args = decision.arguments
                if args['type'] == 'recovery_decision':
                    return replace(decision, action='choose_recovery', arguments=args['content'])
                return replace(decision, action='submit_candidate', arguments={'title': args['title'],
                    'content_json': json.dumps(args['content']), 'evidence': args['evidence'], 'repair': None})
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            provider = ThreeActions()
            outcome = await trial.run(SimpleNamespace(live=True, simple_recovery=True, max_live_lead_calls=3,
                max_cost=.5, output=Path(folder)), provider)
            manifest = json.loads((Path(folder)/'experiment.json').read_text())
        self.assertEqual(provider.calls, 3)
        self.assertEqual(outcome['framework_status'], 'paused')  # Host action-observer boundary preserves continuation.
        self.assertEqual(outcome['focused_probe']['passing_lead_candidates'], 1)
        self.assertEqual(outcome['focused_probe']['closed_followups_with_findings'], 1)
        self.assertFalse(outcome['final_accepted']); self.assertEqual(outcome['model_requests_by_role']['verifier'], 0)
        self.assertFalse(manifest['paid_verifier_enabled'])
        self.assertTrue(outcome['cost_reconciled'])

    async def test_probe_call_limit_checks_before_estimate_and_never_routes_verifier(self):
        provider = TrialControl(); router = trial.TrialProvider(provider, 3)
        with self.assertRaises(ValueError): trial.TrialProvider(provider, 4)
        router.live_lead_calls = 3
        for role in ('lead', 'verifier'):
            context = {'agent': {'role': role}, 'agents': []}
            self.assertEqual(router.estimate(context, 1000), Usage())
            result = await router.next(context, 1000)
            self.assertEqual(result.action, 'report_blocker')
        self.assertEqual(provider.calls, 0)

    async def test_probe_refuses_unaffordable_first_call(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            provider = TrialControl()
            result = await trial.run(SimpleNamespace(live=True, simple_recovery=True, max_live_lead_calls=3,
                max_cost=.001, output=Path(folder)), provider)
        self.assertEqual(provider.calls, 0)
        self.assertEqual(result['accounted_cost_usd'], 0)
        self.assertEqual(result['focused_probe']['lead_calls'], 0)
