"""Free controls for V8 decisions, accounting, authority and continuation."""
import asyncio
import copy
import unittest
from dataclasses import asdict, replace

from aawf import Organization, OrganizationV8, Decision, Usage
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.diagnostics import CompletionDenied
from aawf.gui import validate_request
from aawf.report import report_markdown
from aawf.tools import PolicyDenied
from tests import test_investigations as base
from tests.test_investigations import OutcomeProvider
from tests.test_work_ledger import v7_task


def task(policy='direct_peer', **kwargs):
    t = v7_task(policy)
    return replace(t, organization=OrganizationV8(**(asdict(t.organization) | {'version': 8} | kwargs)))


def choice(source, kind='lead_followup', actions=2):
    return {'worker_id': source['worker_id'], 'state_token': source['state_token'], 'choice': kind,
            'reason': 'Investigate the gap without claiming success', 'change': 'Check a narrow alternative',
            'expected_result': 'A bounded finding or explicit remaining blocker',
            'max_actions': actions if kind == 'lead_followup' else 0}


class RecoveryProvider(OutcomeProvider):
    def __init__(self, pause=True):
        super().__init__()
        self.pause = pause

    async def next(self, context, limit):
        if context['agent']['role'] == 'lead' and all(a['status'] == 'completed'
                for a in context['agents'] if a['role'] == 'worker'):
            recovery = context['lead_recovery']; active = recovery['open_followup']
            decisions = [a for a in context['artifact_index'] if a['type'] == 'recovery_decision']
            if not decisions:
                source = recovery['sources'][0]
                return Decision('publish_artifact', {'type': 'recovery_decision', 'title': 'Lead follow-up',
                    'content': choice(source, actions=1), 'evidence': [source['report_id']]}, Usage(1,1,.001))
            if active:
                if active['used_actions'] == 0:
                    return Decision('publish_artifact', {'type': 'followup_note', 'title': 'Extra inspection',
                        'content': 'A supported partial investigation can inform a separately checked synthesis.'}, Usage(1,1,.001))
                note = next(a['id'] for a in context['artifact_index'] if a['type'] == 'followup_note')
                return Decision('publish_artifact', {'type': 'recovery_result', 'title': 'Follow-up findings',
                    'content': {'decision_id': active['decision_id'], 'outcome': 'findings', 'summary': 'Additional observation retained'},
                    'evidence': [active['decision_id'], note]}, Usage(1,1,.001))
            if self.pause and len(decisions) == 1:
                source = recovery['sources'][1]
                return Decision('publish_artifact', {'type': 'recovery_decision', 'title': 'Pause for host',
                    'content': choice(source, 'pause'), 'evidence': [source['report_id']]}, Usage(1,1,.001))
        return await super().next(context, limit)


class LeadRecoveryTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = base.InvestigationTests.asyncSetUp
    asyncTearDown = base.InvestigationTests.asyncTearDown
    controller = base.InvestigationTests.controller
    actors = base.InvestigationTests.actors
    publish_report = base.InvestigationTests.publish_report

    async def account(self, c, w):
        report = self.publish_report(c, w, 'inconclusive')
        await c._complete(w, 'Investigation remains inconclusive', [report])
        return c.lead_recovery.source(w.id)

    async def publish(self, c, lead, content, evidence=(), kind='recovery_decision'):
        return await c.dispatch(lead, 'publish_artifact', {'type': kind, 'title': 'Recovery record',
            'content': content, 'evidence': list(evidence)})

    async def close(self, c, lead, decision, evidence=(), outcome='inconclusive'):
        return await self.publish(c, lead, {'decision_id': decision['id'], 'outcome': outcome,
            'summary': 'Work preserved; no final approval claimed'}, [decision['id'], *evidence], 'recovery_result')

    async def test_opt_in_roundtrip_legacy_and_invalid_configuration(self):
        t = task()
        self.assertEqual(Organization.from_dict(asdict(t.organization)), t.organization)
        request = {'request_id': 'recovery-test', 'objective': 'Explore', 'preset': 'collaborative_swarm',
                   'artifact_only': True, 'team': {'lead_recovery': True}}
        self.assertEqual(validate_request(request)[2].organization.version, 8)
        for setting in ({'lead_recovery': 'yes'}, {'lead_recovery': True, 'work_ledger': False}):
            with self.assertRaises(ValueError): validate_request({**request, 'team': setting})
        with self.assertRaises(ValueError): validate_request({**request, 'artifact_only': False})
        for changes in ({'max_recovery_decisions': 0}, {'max_followup_actions': True}):
            with self.assertRaises(ValueError): task(**changes)
        c, lead, _ = await self.actors(v7_task())
        self.assertIsNone(c.lead_recovery.context(lead))
        # V7 artifacts with these names retain ordinary artifact semantics.
        record = c._publish(lead, 'recovery_decision', 'Legacy text', 'ordinary text')
        self.assertEqual(record['content'], 'ordinary text')

    async def test_reuse_requires_accounted_report_and_never_approves_it(self):
        c, lead, workers = await self.actors(task())
        c._block(workers[0], 'No submitted account')
        source = c.lead_recovery.source(workers[0].id)
        with self.assertRaises(CompletionDenied): await self.publish(c, lead, choice(source, 'reuse_evidence'))
        source = await self.account(c, workers[1])
        with self.assertRaises(CompletionDenied): await self.publish(c, lead, choice(source, 'reuse_evidence'))
        decision = await self.publish(c, lead, choice(source, 'reuse_evidence'), [source['report_id']])
        with self.assertRaises(PolicyDenied): await c._verify(lead, decision['id'])
        with self.assertRaises(PolicyDenied): await c._complete(lead, 'Not a solution', [decision['id']])
        self.assertFalse(c._verified(source['report_id'])); self.assertIsNone(c.final)

    async def test_followup_bounds_failed_actions_and_keeps_final_gates(self):
        c, lead, workers = await self.actors(task())
        source = await self.account(c, workers[0])
        decision = await self.publish(c, lead, choice(source, actions=1), [source['report_id']])
        before = copy.deepcopy(c.ledger.totals(lead.id))
        with self.assertRaises(ValueError): await c.dispatch(lead, 'read_workspace', {'query': 3})
        self.assertEqual(c.lead_recovery.used(decision['id']), 1)
        with self.assertRaises(CompletionDenied): await c.dispatch(lead, 'query_agents', {})
        with self.assertRaises(CompletionDenied): await self.publish(c, lead, choice(source), [source['report_id']])
        with self.assertRaises(CompletionDenied): await c._complete(lead, 'Premature', [decision['id']])
        await self.close(c, lead, decision)
        self.assertIsNone(c.lead_recovery.active())
        self.assertEqual(c.ledger.totals(lead.id), before)
        self.assertEqual(len(c.agents), 3)

    async def test_findings_require_new_own_evidence_and_replay_is_idempotent(self):
        c, lead, workers = await self.actors(task())
        source = await self.account(c, workers[0])
        old = c._publish(lead, 'note', 'Old', 'Earlier evidence')['id']
        content = choice(source)
        decision = await self.publish(c, lead, content, [source['report_id']])
        again = await self.publish(c, lead, content, [source['report_id']])
        self.assertEqual(again['id'], decision['id'])
        with self.assertRaises(CompletionDenied): await self.close(c, lead, decision, [old], 'findings')
        note = await c.dispatch(lead, 'publish_artifact', {'type': 'note', 'title': 'New', 'content': 'Follow-up evidence'})
        result = await self.close(c, lead, decision, [note['id']], 'findings')
        replay = await self.close(c, lead, decision, [note['id']], 'findings')
        self.assertEqual(result['id'], replay['id'])
        self.assertEqual(len(c.lead_recovery.records()), 2)
        self.assertEqual(c.lead_recovery.used(decision['id']), 1)

    async def test_stale_source_and_resumed_worker_cannot_trigger_more_work(self):
        c, lead, workers = await self.actors(task()); w = workers[0]
        c._block(w, 'Original stop'); source = c.lead_recovery.source(w.id)
        c._block(w, 'Updated stop')
        with self.assertRaises(CompletionDenied): await self.publish(c, lead, choice(source))
        fresh = c.lead_recovery.source(w.id)
        decision = await self.publish(c, lead, choice(fresh))
        w.status = 'running'; c._save_agent(w, 'AGENT_RESUMED')
        with self.assertRaises(CompletionDenied): await c.dispatch(lead, 'query_agents', {})
        await self.close(c, lead, decision)
        self.assertEqual(w.status, 'running')

    async def test_visibility_worker_and_verifier_boundaries(self):
        c, lead, workers = await self.actors(task('isolated')); w = workers[0]
        draft = c._publish(w, 'note', 'Private', 'PRIVATE_DRAFT')['id']; c._block(w, 'Private stop detail')
        context = c.lead_recovery.context(lead)
        self.assertNotIn(draft, str(context)); self.assertNotIn('Private stop detail', str(context))
        source = c.lead_recovery.source(w.id)
        with self.assertRaises(PolicyDenied): await self.publish(c, lead, choice(source), [draft])
        with self.assertRaises(CompletionDenied): await self.publish(c, workers[1], choice(source))
        reviewer = c._new_agent('Review', lead, role='verifier', verification_target=draft)
        self.assertIsNone(c.lead_recovery.context(reviewer))
        self.assertEqual(c._read_context(reviewer, ['lead_recovery']), {'lead_recovery': {}})
        with self.assertRaises(CompletionDenied): await self.publish(c, reviewer, choice(source))
        self.assertNotIn('lead_recovery', c._context(workers[1], deliver_messages=False))

    async def test_cumulative_decision_cap_and_pause_replay(self):
        c, lead, workers = await self.actors(task(max_recovery_decisions=1))
        source = await self.account(c, workers[0])
        content = choice(source, 'pause')
        record = await self.publish(c, lead, content, [source['report_id']])
        self.assertTrue(c._pause_requested); self.assertEqual(lead.status, 'blocked')
        c._pause_requested = False; lead.status = 'running'
        replay = await self.publish(c, lead, content, [source['report_id']])
        self.assertEqual(record['id'], replay['id']); self.assertFalse(c._pause_requested)
        with self.assertRaises(CompletionDenied):
            await self.publish(c, lead, choice(source, 'reuse_evidence'), [source['report_id']])

    async def test_end_to_end_pause_resume_preserves_work_and_independent_final_review(self):
        c = self.controller(task(), RecoveryProvider())
        first = await asyncio.wait_for(c.run(), 15)
        self.assertEqual(first.status, 'paused')
        workers = [a.id for a in c.agents.values() if a.role == 'worker']
        attempts = copy.deepcopy(c.exploration.attempts())
        state = load_checkpoint(self.store, c.id)
        resumed = self.controller(task_from_dict(state['task']), RecoveryProvider(pause=False))
        before = len(self.store.events(c.id))
        restore_controller(resumed, state, c.task.budget)
        self.assertEqual(len(self.store.events(c.id)), before)
        result = await asyncio.wait_for(resumed.run(), 15)
        self.assertEqual(result.status, 'completed'); self.assertTrue(result.verified)
        self.assertEqual(resumed.exploration.attempts(), attempts)
        self.assertEqual([a.id for a in resumed.agents.values() if a.role == 'worker'], workers)
        self.assertGreater(result.cost['external_cost'], first.cost['external_cost'])  # Synthetic accounting only.
        self.assertEqual(len(resumed.lead_recovery.records()), 3)
        self.assertTrue(self.store.verify_integrity())
        report = report_markdown({'events': self.store.events(c.id), 'agents': self.store.records(c.id, 'agent')})
        self.assertIn('Lead recovery decisions', report)
        self.assertIn('Expected result (unverified)', report)

    async def test_unaccounted_worker_still_blocks_synthesis_after_lead_followup(self):
        c, lead, workers = await self.actors(task())
        c._block(workers[0], 'Cannot finish report'); source = c.lead_recovery.source(workers[0].id)
        decision = await self.publish(c, lead, choice(source))
        await self.close(c, lead, decision)
        await self.account(c, workers[1])
        final = c._publish(lead, 'answer', 'Attempted synthesis', {'value': 14}, evidence=[decision['id']])['id']
        with self.assertRaises(PolicyDenied): await c._complete(lead, 'All done', [final])
        self.assertEqual(c.exploration.review_readiness([final])['category'], 'workers_need_attention')
        self.assertEqual(workers[0].status, 'blocked'); self.assertIsNone(c.final)

    async def test_restore_rejects_changed_version_and_invalid_step_history(self):
        c = self.controller(task(), RecoveryProvider())
        await c.run(); state = load_checkpoint(self.store, c.id)
        with self.assertRaises(ValueError): restore_controller(self.controller(v7_task()), state, c.task.budget)
        decision = next(a for a in c.lead_recovery.records() if a['type'] == 'recovery_decision')
        self.store.event(c.id, 'RECOVERY_ACTION_STARTED', {'decision_id': decision['id'], 'step': 10,
            'limit': 1, 'action': 'query_agents'}, c.root_id)
        with self.assertRaisesRegex(ValueError, 'recovery history'):
            c.lead_recovery.restore_check()

    async def test_open_exhausted_followup_survives_continuation_without_reset(self):
        class StopMidFollowup(RecoveryProvider):
            async def next(self, context, limit):
                active = context.get('lead_recovery', {}).get('open_followup')
                if active and active['used_actions'] == active['max_actions']:
                    return Decision('report_blocker', {'reason': 'Scripted stop before follow-up accounting'}, Usage(1,1,.001))
                return await super().next(context, limit)
        c = self.controller(task(), StopMidFollowup(pause=False))
        first = await asyncio.wait_for(c.run(), 15)
        self.assertEqual(first.status, 'blocked')
        active = c.lead_recovery.active()
        self.assertEqual(c.lead_recovery.used(active['id']), 1)
        state = load_checkpoint(self.store, c.id)
        resumed = self.controller(task_from_dict(state['task']), RecoveryProvider(pause=False))
        restore_controller(resumed, state, c.task.budget)
        self.assertEqual(resumed.lead_recovery.used(active['id']), 1)
        guidance = resumed.lead_recovery.context(resumed.agents[resumed.root_id])['current_decision']
        self.assertEqual(guidance['stage'], 'close_followup')
        self.assertEqual(guidance['remaining_actions'], 0)
        result = await asyncio.wait_for(resumed.run(), 15)
        self.assertEqual(result.status, 'completed'); self.assertTrue(result.verified)
        self.assertEqual(resumed.lead_recovery.used(active['id']), 1)
        self.assertEqual(sum(a['type'] == 'followup_note' for a in self.store.records(c.id, 'artifact')), 1)

    async def test_guidance_distinguishes_reuse_from_followup_and_is_read_only(self):
        c, lead, workers = await self.actors(task())
        source = await self.account(c, workers[0])
        decision = await self.publish(c, lead, choice(source, 'reuse_evidence'), [source['report_id']])
        before = copy.deepcopy(self.store.events(c.id)), copy.deepcopy(c.ledger.totals(lead.id))
        context = c.lead_recovery.context(lead)
        self.assertEqual(context['guidance_version'], 1)
        current = context['current_decision']
        self.assertEqual(current['stage'], 'after_reuse_evidence')
        self.assertEqual(current['latest_record_id'], decision['id'])
        self.assertIsNone(context['open_followup'])
        self.assertIn('no recovery_result', current['instruction'])
        self.assertEqual((self.store.events(c.id), c.ledger.totals(lead.id)), before)
        with self.assertRaises(CompletionDenied): await self.close(c, lead, decision)
        followup = await self.publish(c, lead, choice(source, actions=1), [source['report_id']])
        current = c.lead_recovery.context(lead)['current_decision']
        self.assertEqual(current['stage'], 'followup_work')
        self.assertEqual(current['remaining_actions'], 1)
        self.assertEqual(current['closure']['decision_id'], followup['id'])
        note = await c.dispatch(lead, 'publish_artifact', {'type': 'note', 'title': 'Evidence', 'content': 'Partial finding'})
        current = c.lead_recovery.context(lead)['current_decision']
        self.assertEqual(current['stage'], 'close_followup')
        self.assertEqual(current['closure_reason'], 'allowance_exhausted')
        self.assertEqual(current['remaining_actions'], 0)
        self.assertEqual(current['evidence_ids'], [note['id']])
        await self.close(c, lead, followup, [note['id']], 'findings')
        self.assertEqual(c.lead_recovery.context(lead)['current_decision']['stage'], 'followup_closed')
        self.assertIsNone(c.final)

    async def test_guidance_changed_source_requires_closure_without_spending(self):
        c, lead, workers = await self.actors(task())
        c._block(workers[0], 'Stopped'); source = c.lead_recovery.source(workers[0].id)
        decision = await self.publish(c, lead, choice(source))
        workers[0].status = 'running'; c._save_agent(workers[0], 'AGENT_RESUMED')
        current = c.lead_recovery.context(lead)['current_decision']
        self.assertEqual(current['stage'], 'close_followup')
        self.assertEqual(current['closure_reason'], 'source_changed')
        self.assertEqual(c.lead_recovery.used(decision['id']), 0)
        self.assertEqual(current['remaining_actions'], 2)

    async def test_guidance_tracks_exact_candidate_without_running_checks(self):
        c, lead, workers = await self.actors(task(), checked=True)
        source = await self.account(c, workers[0])
        decision = await self.publish(c, lead, choice(source, actions=4), [source['report_id']])
        draft = await c.dispatch(lead, 'publish_artifact', {'type': 'answer', 'title': 'Wrong', 'content': {'value': 15}})
        current = c.lead_recovery.context(lead)['current_decision']
        self.assertEqual(current['final_submission']['deliverable_type'], 'answer')
        self.assertEqual(current['candidate']['check_status'], 'unchecked')
        self.assertEqual(len(self.store.records(c.id, 'candidate_check')), 0)
        check = await c.dispatch(lead, 'check_candidate', {'artifact_id': draft['id']})
        current = c.lead_recovery.context(lead)['current_decision']
        self.assertEqual(current['candidate']['check_status'], 'failed')
        self.assertEqual(current['candidate']['check_id'], check['id'])
        revised = await c.dispatch(lead, 'publish_artifact', {'type': 'answer', 'title': 'Changed', 'content': {'value': 14}})
        current = c.lead_recovery.context(lead)['current_decision']
        self.assertEqual(current['candidate']['artifact_id'], revised['id'])
        self.assertEqual(current['candidate']['check_status'], 'unchecked')
        await c.dispatch(lead, 'check_candidate', {'artifact_id': revised['id']})
        current = c.lead_recovery.context(lead)['current_decision']
        self.assertEqual(current['candidate']['check_status'], 'passed')
        self.assertEqual(current['stage'], 'close_followup')
        self.assertFalse(c._verified(revised['id']))
        with self.assertRaises(CompletionDenied): await c._verify(lead, revised['id'])
        await self.close(c, lead, decision, [revised['id']], 'findings')

    async def test_guidance_cap_does_not_suggest_new_decisions(self):
        c, lead, workers = await self.actors(task(max_recovery_decisions=1))
        source = await self.account(c, workers[0])
        await self.publish(c, lead, choice(source, 'reuse_evidence'), [source['report_id']])
        current = c.lead_recovery.context(lead)['current_decision']
        self.assertEqual(current['stage'], 'decision_limit_reached')
        self.assertEqual(current['latest_choice'], 'reuse_evidence')
        self.assertIn('No new recovery decision', current['instruction'])
