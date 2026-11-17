"""Deterministic progress, privacy and continuation checks; no API calls."""
import asyncio
import copy
import json
import unittest
from dataclasses import asdict, replace

from aawf import Organization, OrganizationV7
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.gui import validate_request
from aawf.report import report_markdown
from aawf.tools import PolicyDenied
from tests import test_investigations as base
from tests.test_investigations import OutcomeProvider, v6_task


def v7_task(policy='direct_peer'):
    t = v6_task(policy)
    return replace(t, organization=OrganizationV7(**(asdict(t.organization) | {'version': 7})))


class WorkLedgerTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = base.InvestigationTests.asyncSetUp
    asyncTearDown = base.InvestigationTests.asyncTearDown
    controller = base.InvestigationTests.controller
    actors = base.InvestigationTests.actors
    publish_report = base.InvestigationTests.publish_report

    def card(self, c, agent):
        c.work_ledger.sync()
        return next(r for r in self.store.records(c.id, 'work_item') if r['owner_id'] == agent.id)

    async def test_roundtrip_opt_in_and_old_versions_have_no_ledger(self):
        t = v7_task()
        self.assertEqual(Organization.from_dict(json.loads(json.dumps(asdict(t.organization)))), t.organization)
        req = {'request_id': 'ledger-test', 'objective': 'Investigate', 'preset': 'collaborative_swarm',
               'artifact_only': True, 'team': {'work_ledger': True}}
        self.assertEqual(validate_request(req)[2].organization.version, 7)
        for settings in ({'work_ledger': 'yes'}, {'work_ledger': True, 'investigation_outcomes': False}):
            with self.assertRaises(ValueError): validate_request({**req, 'team': settings})
        with self.assertRaises(ValueError): validate_request({**req, 'artifact_only': False})
        c, lead, workers = await self.actors(v6_task())
        c._context(lead, deliver_messages=False)
        self.assertEqual(self.store.records(c.id, 'work_item'), [])
        self.assertNotIn('work_progress', c._context(lead))

    async def test_durable_stable_revisions_and_artifact_hashes(self):
        c, lead, workers = await self.actors(v7_task())
        before = self.card(c, workers[0])
        count = len(self.store.events(c.id))
        for _ in range(3): c.work_ledger.sync()
        self.assertEqual(len(self.store.events(c.id)), count)
        ref = c._publish(workers[0], 'note', 'Evidence', {'observation': 1})['id']
        after = self.card(c, workers[0])
        self.assertGreater(after['revision'], before['revision'])
        self.assertEqual(after['recent_artifacts'][0]['id'], ref)
        self.assertEqual(len(after['recent_artifacts'][0]['sha256']), 64)
        self.assertFalse(after['obligations'][0]['satisfied'])
        self.assertTrue(self.store.verify_integrity())

    async def test_activity_is_not_evidence_or_quality_and_cached_checks_are_not_new(self):
        c, lead, workers = await self.actors(v7_task(), checked=True)
        w = workers[0]
        ref = c._publish(w, 'answer', 'Draft', {'value': 15})['id']
        check = c.candidate_checks.check(w, ref)
        initial = self.card(c, w)
        c.emit('MODEL_REQUESTED', {'safe': True}, w)
        c._message(w, workers[1].id, 'Thinking about it')
        current = self.card(c, w)
        self.assertNotEqual(current['last_activity'], initial['last_activity'])
        self.assertEqual(current['last_evidence_change'], initial['last_evidence_change'])
        self.assertFalse(current['recent_checks'][0]['passed'])
        self.assertEqual(current['recent_checks'][0]['id'], check['id'])
        c.candidate_checks.check(w, ref)
        self.assertEqual(self.card(c, w)['check_count'], 1)
        self.assertEqual(len(c.agents), 3)
        self.assertIsNone(c.final)

    async def test_wait_state_wake_and_stopped_dependency(self):
        c, lead, workers = await self.actors(v7_task())
        c.emit('WAIT_STARTED', {'agent_ids': [workers[1].id]}, workers[0])
        self.assertEqual(self.card(c, workers[0])['state'], 'waiting')
        c.emit('WAIT_RESUMED', {'agent_ids': [workers[1].id], 'wake_reason': 'artifact_published'}, workers[0])
        self.assertEqual(self.card(c, workers[0])['state'], 'working')
        c._block(workers[1], 'Stopped')
        card = self.card(c, lead)
        self.assertEqual(card['state'], 'needs_attention')
        self.assertIn('Waiting alone', card['next_step'])
        self.assertEqual(workers[1].status, 'blocked')
        self.assertFalse(card['obligations'][0]['satisfied'])
        self.assertEqual(len(c.agents), 3)

    async def test_outcome_closes_only_its_own_obligation(self):
        c, lead, workers = await self.actors(v7_task())
        for w in workers:
            ref = self.publish_report(c, w, 'inconclusive')
            await c._complete(w, 'No solution yet', [ref])
            card = self.card(c, w)
            self.assertEqual(card['state'], 'accounted')
            self.assertTrue(card['obligations'][0]['satisfied'])
            self.assertFalse(card['submission']['solution_accepted'])
        lead_card = self.card(c, lead)
        self.assertTrue(lead_card['obligations'][0]['satisfied'])
        self.assertFalse(lead_card['obligations'][1]['satisfied'])
        with self.assertRaises(PolicyDenied): await c._complete(lead, 'No final solution', [])
        self.assertIsNone(c.final)

    async def test_isolated_lead_cannot_observe_unfinished_worker_evidence(self):
        c, lead, workers = await self.actors(v7_task('isolated'))
        ref = c._publish(workers[0], 'note', 'Private draft', 'PRIVATE_WORKER_CONTENT')['id']
        rows = c._context(lead, deliver_messages=False)['work_progress']['items']
        row = next(r for r in rows if r['owner_id'] == workers[0].id)
        self.assertEqual(set(row), {'id', 'owner_id', 'display_name', 'agent_status'})
        self.assertNotIn(ref, json.dumps(rows))
        own_rows = c._context(workers[1], deliver_messages=False)['work_progress']['items']
        self.assertEqual([r['owner_id'] for r in own_rows], [workers[1].id])
        report = self.publish_report(c, workers[0], 'partial', [ref])
        await c._complete(workers[0], 'Accounted', [report])
        row = next(r for r in c._context(lead)['work_progress']['items'] if r['owner_id'] == workers[0].id)
        self.assertEqual(row['submission']['outcome'], 'partial')

    async def test_verifier_and_disabled_roster_cannot_read_progress(self):
        c, lead, workers = await self.actors(v7_task())
        final = c._publish(lead, 'answer', 'Candidate', {'value': 14})['id']
        reviewer = c._new_agent('Review', lead, role='verifier', verification_target=final)
        c.runners[reviewer.id].cancel()
        await asyncio.gather(c.runners[reviewer.id], return_exceptions=True)
        self.assertNotIn('work_progress', c._context(reviewer, deliver_messages=False))
        self.assertEqual(c._read_context(reviewer, ['work_progress']), {'work_progress': {}})
        self.assertFalse(any(r['owner_id'] == reviewer.id for r in self.store.records(c.id, 'work_item')))
        t = v7_task()
        private, root, _ = await self.actors(replace(t, features=replace(t.features, agent_visibility=False)))
        self.assertEqual(private._context(root)['work_progress'], {})

    async def test_reports_context_and_continuation_without_duplicate_work(self):
        c = self.controller(v7_task(), OutcomeProvider(stop=True))
        first = await asyncio.wait_for(c.run(), 10)
        state = load_checkpoint(self.store, c.id)
        before = len(self.store.events(c.id))
        old_workers = [r for r in self.store.records(c.id, 'work_item') if r['role'] == 'worker']
        resumed = self.controller(task_from_dict(state['task']), OutcomeProvider())
        restore_controller(resumed, state, c.task.budget)
        self.assertEqual(len(self.store.events(c.id)), before, 'Preflight must remain read-only')
        final = await asyncio.wait_for(resumed.run(), 10)
        self.assertEqual(final.status, 'completed')
        self.assertTrue(final.verified)
        self.assertEqual(old_workers, [r for r in self.store.records(c.id, 'work_item') if r['role'] == 'worker'])
        self.assertEqual(len(resumed.exploration.attempts()), 2)
        self.assertGreater(final.cost['external_cost'], first.cost['external_cost'])
        self.assertTrue(self.store.verify_integrity())
        report = report_markdown({'events': self.store.events(c.id), 'agents': self.store.records(c.id, 'agent')})
        self.assertIn('Host work ledger', report)
        self.assertIn('Accounted outcome: negative', report)
        self.assertIn('not a quality verdict', report)

    async def test_inconsistent_saved_projection_and_version_switch_fail_closed(self):
        c = self.controller(v7_task(), OutcomeProvider(stop=True))
        await c.run()
        state = load_checkpoint(self.store, c.id)
        with self.assertRaisesRegex(ValueError, 'same saved organization'):
            restore_controller(self.controller(v6_task()), state, c.task.budget)
        record = copy.deepcopy(self.store.records(c.id, 'work_item')[0])
        record['state'] = 'completed'
        self.store.put(c.id, 'work_item', record, 'WORK_ITEM_UPDATED', record['owner_id'])
        with self.assertRaisesRegex(ValueError, 'work ledger is inconsistent'):
            restore_controller(self.controller(c.task), state, c.task.budget)
