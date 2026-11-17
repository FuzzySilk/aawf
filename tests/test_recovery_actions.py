"""Free V9 controls: real host gates, typed transport, repeats and continuation."""
import asyncio
import copy
import json
import time
import unittest
import contextlib
import io
import tempfile
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

from aawf import Controller, Decision, Organization, OrganizationV9
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.diagnostics import CompletionDenied
from aawf.providers import OpenAIProvider, ProviderError
from aawf.recovery_actions import ACTIONS
from aawf.gui import validate_request
from aawf.report import report_markdown
from aawf.tools import PolicyDenied
from tests import test_action_protocol as transport
from tests import test_investigations as base
from tests import test_lead_recovery as old
from tests.test_runtime import IdleProvider


def task(**kwargs):
    t = old.task()
    return replace(t, organization=OrganizationV9(**(asdict(t.organization) | {'version': 9} | kwargs)))


def submission(value=14, repair=None):
    return {'title': 'Actual candidate', 'content_json': json.dumps({'value': value}), 'evidence': [], 'repair': repair}


class SimpleRecoveryTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = base.InvestigationTests.asyncSetUp
    asyncTearDown = base.InvestigationTests.asyncTearDown
    actors = base.InvestigationTests.actors
    publish_report = base.InvestigationTests.publish_report
    account = old.LeadRecoveryTests.account

    def controller(self, t=None, provider=None, checked=False):
        c = Controller(t or task(), provider or IdleProvider(), self.store,
            candidate_contract=replace(base.contract(), correction_limit=2) if checked else None)
        c.started = time.monotonic(); self.controllers.append(c)
        return c

    async def open(self, c, lead, worker, actions=4):
        source = await self.account(c, worker)
        return await c.dispatch(lead, 'choose_recovery', old.choice(source, actions=actions))

    async def test_opt_in_roundtrip_and_authority_no_raw_bypass(self):
        self.assertEqual(Organization.from_dict(asdict(task().organization)), task().organization)
        request = {'request_id': 'simple-recovery', 'objective': 'Explore', 'preset': 'collaborative_swarm',
                   'artifact_only': True, 'team': {'simple_recovery': True}}
        self.assertEqual(validate_request(request)[2].organization.version, 9)
        for setting in ({'simple_recovery': 'yes'}, {'simple_recovery': True, 'lead_recovery': False}):
            with self.assertRaises(ValueError): validate_request({**request, 'team': setting})
        for value in (True, 1, 11):
            with self.assertRaises(ValueError): task(max_repeated_actions=value)
        c, lead, workers = await self.actors(task(), checked=True)
        for actor in workers:
            with self.assertRaises(CompletionDenied): await c.dispatch(actor, 'submit_candidate', submission())
        for kind in ('answer', 'correction_plan', 'recovery_decision', 'recovery_result'):
            with self.assertRaises(CompletionDenied):
                await c.dispatch(lead, 'publish_artifact', {'type': kind, 'title': 'Bypass', 'content': {}})
        with self.assertRaises(CompletionDenied): await c.dispatch(lead, 'check_candidate', {'artifact_id': 'invented'})
        self.assertEqual(len(self.store.records(c.id, 'artifact')), 0)
        legacy, root, _ = await self.actors(old.task(), checked=True)
        with self.assertRaises(CompletionDenied): await legacy.dispatch(root, 'submit_candidate', submission())
        # Legacy ordinary publication remains available.
        self.assertEqual((await legacy.dispatch(root, 'publish_artifact', {'type': 'answer', 'title': 'Old', 'content': {'value': 14}}))['type'], 'answer')

    async def test_checked_submission_repair_replay_and_independent_gate(self):
        c, lead, workers = await self.actors(task(), checked=True)
        decision = await self.open(c, lead, workers[0])
        bad = await c.dispatch(lead, 'submit_candidate', submission(15))
        self.assertFalse(bad['check']['passed'])
        repair = {'check_id': bad['check']['id'], 'diagnosis': 'One too large', 'change': 'Use fourteen', 'expected_result': 'Arithmetic passes'}
        good = await c.dispatch(lead, 'submit_candidate', submission(14, repair))
        self.assertTrue(good['check']['passed']); self.assertFalse(c._verified(good['artifact_id']))
        rows = copy.deepcopy(self.store.records(c.id, 'artifact'))
        replay = await c.dispatch(lead, 'submit_candidate', submission(14, repair))
        self.assertEqual(replay['artifact_id'], good['artifact_id']); self.assertTrue(replay['check']['cached'])
        self.assertEqual(self.store.records(c.id, 'artifact'), rows)
        self.assertEqual(len(c.candidate_checks.corrections.attempts(lead)), 1)
        self.assertEqual(c.lead_recovery.used(decision['id']), 3)
        with self.assertRaises(CompletionDenied): await c.dispatch(lead, 'request_verification', {'artifact_id': good['artifact_id']})
        result = await c.dispatch(lead, 'finish_followup', {'decision_id': decision['id'], 'outcome': 'findings',
            'summary': 'Actual candidate checked, not independently approved', 'evidence': [good['artifact_id']]})
        self.assertIn(decision['id'], result['evidence']); self.assertIsNone(c.lead_recovery.active())
        self.assertFalse(c._verified(good['artifact_id'])); self.assertIsNone(c.final)

    async def test_malformed_candidate_and_plan_as_content_still_rejected(self):
        c, lead, workers = await self.actors(task(), checked=True)
        for content in ('{"value":14,"value":15}', '{"value":NaN}', '{bad'):
            with self.assertRaises(ValueError):
                await c.dispatch(lead, 'submit_candidate', {**submission(), 'content_json': content})
        self.assertFalse(self.store.records(c.id, 'artifact'))
        outcome = await c.dispatch(lead, 'submit_candidate', {**submission(),
            'content_json': json.dumps({'change': 'Use fourteen', 'summary': 'All checks pass'})})
        self.assertFalse(outcome['check']['passed']); self.assertIsNone(c.final)

    async def test_state_scoped_schema_and_fallback_transport(self):
        c, lead, workers = await self.actors(task(), checked=True)
        await self.account(c, workers[0])
        provider = OpenAIProvider('test', 2, 8, api_key='private')
        def names():
            context = c._context(lead, deliver_messages=False)
            before = copy.deepcopy(context)
            payload = provider._payload(context, 1000)
            self.assertEqual(context, before)
            general = next(f for f in payload['tools'] if f['name'] == 'aawf_action')['parameters']['properties']['action']['enum']
            return payload, general
        payload, general = names()
        self.assertIn('aawf_choose_recovery', [f['name'] for f in payload['tools']])
        self.assertNotIn('aawf_finish_followup', [f['name'] for f in payload['tools']])
        self.assertNotIn('check_candidate', general)
        for action in ACTIONS: self.assertNotIn(action, general)
        source = c.lead_recovery.source(workers[0].id)
        decision = await c.dispatch(lead, 'choose_recovery', old.choice(source))
        payload, general = names()
        self.assertNotIn('aawf_choose_recovery', [f['name'] for f in payload['tools']])
        self.assertIn('aawf_finish_followup', [f['name'] for f in payload['tools']])
        self.assertNotIn('request_verification', general); self.assertNotIn('complete_agent', general)
        self.assertNotIn('When candidate_checks.correction_policy is present,', payload['instructions'])
        wire = transport.response(output=[{'type': 'function_call', 'name': 'aawf_submit_candidate', 'arguments': json.dumps(submission())}])
        decoded = provider._parse_response(wire)
        self.assertEqual(decoded.action, 'submit_candidate'); self.assertEqual(decoded.arguments, submission())
        wire['output'][0]['arguments'] = json.dumps({**submission(), 'repair': {'change': 'Missing fields'}})
        with self.assertRaises(ProviderError): provider._parse_response(wire)
        with self.assertRaises(ValueError): await c.dispatch(lead, 'submit_candidate', {'title': 'Forged fallback'})
        # Final closure remains available at exhaustion.
        await c.dispatch(lead, 'read_context', {'sections': ['lead_recovery']})
        await c.dispatch(lead, 'read_context', {'sections': ['artifact_index']})
        payload, _ = names()
        self.assertNotIn('aawf_submit_candidate', [f['name'] for f in payload['tools']])
        self.assertIn('aawf_finish_followup', [f['name'] for f in payload['tools']])

    async def test_repeat_guard_is_durable_and_real_change_resets_it(self):
        c, lead, workers = await self.actors(task(), checked=True)
        args = {'sections': ['lead_recovery']}
        for _ in range(2): await c.dispatch(lead, 'read_context', args)
        self.assertFalse(c._pause_requested)
        await c.dispatch(lead, 'submit_candidate', submission())
        for _ in range(2): await c.dispatch(lead, 'read_context', args)
        self.assertFalse(c._pause_requested)
        await c.dispatch(lead, 'read_context', args)
        self.assertTrue(c._pause_requested); self.assertEqual(lead.status, 'blocked')
        event = [e for e in self.store.events(c.id) if e['event_type'] == 'RECOVERY_REPEAT_PAUSE'][-1]
        self.assertEqual(event['payload']['repeats'], 3)
        self.assertTrue(self.store.verify_integrity())

    async def test_peer_evidence_prevents_false_repeat_pause(self):
        c, lead, workers = await self.actors(task())
        args = {'sections': ['artifact_index']}
        for _ in range(2): await c.dispatch(lead, 'read_context', args)
        c._publish(workers[0], 'note', 'New peer evidence', 'A newly available observation')
        await c.dispatch(lead, 'read_context', args)
        self.assertFalse(c._pause_requested)
        recent = [e for e in self.store.events(c.id) if e['event_type'] == 'RECOVERY_ACTION_OBSERVED'][-1]
        self.assertEqual(recent['payload']['repeats'], 1)

    async def test_rejected_unchanged_repair_pauses_without_duplicate_plans(self):
        c, lead, _ = await self.actors(task(), checked=True)
        bad = await c.dispatch(lead, 'submit_candidate', submission(15))
        repair = {'check_id': bad['check']['id'], 'diagnosis': 'One too large',
                  'change': 'Use fourteen', 'expected_result': 'Correct answer'}
        for _ in range(3):
            with self.assertRaises(CompletionDenied):
                await c.dispatch(lead, 'submit_candidate', submission(15, repair))
        self.assertTrue(c._pause_requested)
        self.assertEqual(len(self.store.records(c.id, 'artifact')), 1)
        self.assertEqual(len(self.store.records(c.id, 'candidate_check')), 1)

    async def test_isolation_and_stale_source_are_not_bypassed(self):
        t = task(); t = replace(t, organization=replace(t.organization, communication='isolated', strategy='independent_attempts'))
        c, lead, workers = await self.actors(t, checked=True)
        secret = c._publish(workers[0], 'note', 'Hidden', 'PRIVATE')['id']
        c._block(workers[0], 'Private blocker')
        source = c.lead_recovery.source(workers[0].id)
        await c.dispatch(lead, 'choose_recovery', old.choice(source))
        with self.assertRaises(PolicyDenied):
            await c.dispatch(lead, 'submit_candidate', {**submission(), 'evidence': [secret]})
        self.assertNotIn('PRIVATE', str(c._context(lead, deliver_messages=False)))
        workers[0].status = 'running'; c._save_agent(workers[0], 'AGENT_RESUMED')
        with self.assertRaises(CompletionDenied): await c.dispatch(lead, 'submit_candidate', submission())
        reviewer = c._new_agent('Review', lead, role='verifier', verification_target=secret)
        self.assertIsNone(c.recovery_actions.context(reviewer))
        with self.assertRaises(CompletionDenied): await c.dispatch(reviewer, 'submit_candidate', submission())


class TypedRecoveryProvider(old.RecoveryProvider):
    """Follow the actual V9 API; use the existing independent verifier fixture."""
    def __init__(self, pause=False):
        super().__init__(pause=False); self.stop_after_submit = pause

    async def next(self, context, limit):
        if context['agent']['role'] != 'lead' or not all(a['status'] == 'completed' for a in context['agents'] if a['role'] == 'worker'):
            return await super().next(context, limit)
        state = context['lead_recovery']; active = state['open_followup']; artifacts = context['artifact_index']
        decisions = [a for a in artifacts if a['type'] == 'recovery_decision']
        results = [a for a in artifacts if a['type'] == 'recovery_result']
        if not decisions:
            return Decision('choose_recovery', old.choice(state['sources'][0], actions=2))
        if active:
            if not active['used_actions']:
                return Decision('submit_candidate', submission())
            if self.stop_after_submit:
                return Decision('report_blocker', {'reason': 'Checkpoint after checked submission'})
            candidate = next(a for a in artifacts if a['type'] == 'answer' and a['author'] == context['agent']['id'])
            return Decision('finish_followup', {'decision_id': active['decision_id'], 'outcome': 'findings',
                'summary': 'Checked actual content', 'evidence': [candidate['id']]})
        final = next((a for a in artifacts if a['title'] == 'Final typed candidate'), None)
        if not final:
            args = submission(); args['title'] = 'Final typed candidate'
            args['evidence'] = [results[-1]['id'], *[s['report_id'] for s in state['sources']]]
            return Decision('submit_candidate', args)
        status = next(r['status'] for r in context['verification_status'] if r['artifact_id'] == final['id'])
        return Decision('request_verification', {'artifact_id': final['id']}) if status == 'unreviewed' else (
            Decision('complete_agent', {'summary': 'Finished', 'artifacts': [final['id']]}) if status == 'passed' else Decision('wait', {}))


class RecoveryContinuationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = SimpleRecoveryTests.asyncSetUp
    asyncTearDown = SimpleRecoveryTests.asyncTearDown
    controller = SimpleRecoveryTests.controller

    async def test_pause_resume_keeps_submission_and_reaches_independent_acceptance(self):
        c = self.controller(task(), TypedRecoveryProvider(pause=True), checked=True)
        first = await asyncio.wait_for(c.run(), 30)
        self.assertEqual(first.status, 'blocked')
        state = load_checkpoint(self.store, c.id)
        submits = [e for e in self.store.events(c.id) if e['event_type'] == 'RECOVERY_CANDIDATE_SUBMITTED']
        self.assertEqual(len(submits), 1)
        resumed = self.controller(task_from_dict(state['task']), TypedRecoveryProvider(), checked=True)
        before = len(self.store.events(c.id))
        restore_controller(resumed, state, c.task.budget)
        self.assertEqual(len(self.store.events(c.id)), before)
        final = await asyncio.wait_for(resumed.run(), 30)
        self.assertEqual(final.status, 'completed'); self.assertTrue(final.verified)
        self.assertEqual(len([e for e in self.store.events(c.id) if e['event_type'] == 'RECOVERY_CANDIDATE_SUBMITTED']), 2)
        self.assertTrue(self.store.verify_integrity())
        report = report_markdown({'events': self.store.events(c.id), 'agents': self.store.records(c.id, 'agent')})
        self.assertIn('Worker participation', report)
        self.assertIn('Final-review reserve', report)
        self.assertIn('Investigation accounted for', report)

    async def test_repeat_pause_survives_restore_and_can_continue_with_useful_work(self):
        class RepeatedReads(TypedRecoveryProvider):
            async def next(self, context, limit):
                if context['agent']['role'] == 'lead' and all(a['status'] == 'completed' for a in context['agents'] if a['role'] == 'worker'):
                    return Decision('read_context', {'sections': ['lead_recovery']})
                return await super().next(context, limit)
        c = self.controller(task(), RepeatedReads(), checked=True)
        first = await asyncio.wait_for(c.run(), 30)
        self.assertEqual(first.status, 'paused')
        observed = [e for e in self.store.events(c.id) if e['event_type'] == 'RECOVERY_ACTION_OBSERVED' and e['payload']['action'] == 'read_context']
        self.assertEqual(observed[-1]['payload']['repeats'], 3)
        state = load_checkpoint(self.store, c.id)
        resumed = self.controller(task_from_dict(state['task']), TypedRecoveryProvider(), checked=True)
        restore_controller(resumed, state, c.task.budget)
        result = await asyncio.wait_for(resumed.run(), 30)
        self.assertEqual(result.status, 'completed'); self.assertTrue(result.verified)
        self.assertEqual(len([e for e in self.store.events(c.id) if e['event_type'] == 'RECOVERY_REPEAT_PAUSE']), 1)


class ScheduleRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_typed_schedule_path_retains_both_workers_and_independent_review(self):
        from examples import lead_recovery_trial as trial
        from tests.test_lead_recovery_trial import TrialControl
        class NativeControl(TrialControl):
            async def next(self, context, limit):
                active = context.get('lead_recovery', {}).get('open_followup')
                if active and active['used_actions']:
                    self.calls += 1
                    draft = next(a for a in context['artifact_index'] if a['title'] == 'Follow-up draft')
                    return Decision('finish_followup', {'decision_id': active['decision_id'], 'outcome': 'findings',
                        'summary': 'Actual revised schedule passed the automatic check.', 'evidence': [draft['id']]})
                decision = await super().next(context, limit)
                if context['agent']['role'] != 'lead' or decision.action != 'publish_artifact': return decision
                args = decision.arguments
                if args['type'] == 'recovery_decision':
                    return replace(decision, action='choose_recovery', arguments=args['content'])
                if args['type'] == 'deployment_plan':
                    return replace(decision, action='submit_candidate', arguments={'title': args['title'],
                        'content_json': json.dumps(args['content']), 'evidence': args['evidence'], 'repair': None})
                return decision
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            result = await trial.run(SimpleNamespace(live=True, simple_recovery=True, max_cost=.5, output=Path(folder)), NativeControl())
        self.assertTrue(result['final_accepted'] and result['independent_review_passed'] and result['recovery_evidence_retained'])
        self.assertEqual(result['followup_actions'], 1)
        self.assertEqual(result['model_requests_by_role']['verifier'], 2)
        self.assertTrue(result['cost_reconciled'] and result['audit_intact'])
