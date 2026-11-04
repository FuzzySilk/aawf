import asyncio
import copy
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from aawf import Budget, Controller, Decision, Features, OrganizationV3, Task, Usage
from aawf.continuation import restore_controller, save_checkpoint, task_from_dict
from aawf.identity import agent_names
from aawf.report import report_markdown
from aawf.store import Store, canonical
from aawf.tools import PolicyDenied
from tests.test_runtime import IdleProvider
from tests.test_swarm_schedule import PeerProvider
from examples.swarm_schedule import make_task, host_acceptance, record_reads, assessment


class WaitingPeerProvider(PeerProvider):
    """Worker 2 sends a finding, then needs Worker 1 to finish before it can."""
    def __init__(self):
        super().__init__()
        self.waited = set()

    async def next(self, context, limit):
        agent = context['agent']
        if (agent['role'] == 'worker' and context['exploration']['assignment']['approach_index'] == 1
                and self.states.get(agent['id']) == 2 and agent['id'] not in self.waited):
            self.waited.add(agent['id'])
            peer = next(a for a in context['agents'] if a['role'] == 'worker' and a['id'] != agent['id'])
            return Decision('wait', {'agent_ids': [peer['id']]}, Usage(1, 1, .001))
        return await super().next(context, limit)


class WaitingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.controllers, self.jobs = [], []

    async def asyncTearDown(self):
        tasks = self.jobs + [t for c in self.controllers for t in c.runners.values()]
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    async def actors(self, policy='direct_peer', concurrency=2, worker_count=2):
        task = Task('Contribute and combine', features=Features(mode='fixed'), fixed_subtasks=tuple('ABC'[:worker_count]),
                    organization=OrganizationV3(population='fixed', workers=worker_count, worker_slots=worker_count, communication=policy, max_active_solvers=concurrency),
                    budget=Budget(max_agents=6))
        c = Controller(task, IdleProvider(), self.store)
        self.controllers.append(c)
        c.started = time.monotonic()
        root = c._new_agent(task.objective, role='lead'); c.root_id = root.id
        a, b = [c._new_agent(name, root) for name in task.fixed_subtasks][:2]
        for task in c.runners.values(): task.cancel()
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        for agent in c.agents.values():
            agent.status = 'running'
            c.runners[agent.id] = asyncio.create_task(asyncio.Event().wait())
            c._context(agent)
        return c, root, a, b

    async def waiting(self, c, agent, targets):
        job = asyncio.create_task(c._wait(agent, targets))
        self.jobs.append(job)
        for _ in range(20):
            await asyncio.sleep(0)
            if agent.id in c.peer_waits.waiters or job.done(): break
        self.assertFalse(job.done(), 'Expected an event-driven wait')
        self.assertIn(agent.id, c.peer_waits.waiters)
        return job

    async def test_message_wakes_without_completion_or_consuming_delivery(self):
        c, root, a, b = await self.actors()
        waiting = await self.waiting(c, a, [b.id])
        sent = c._send(b, a.id, 'Here is the requested finding')
        result = await asyncio.wait_for(waiting, .5)
        self.assertEqual(result['wake_reason'], 'message_received')
        self.assertFalse(c.runners[b.id].done())
        self.assertEqual([m['id'] for m in c.mailboxes[a.id]], [sent['id']])
        self.assertFalse(any(e['event_type'] == 'MESSAGES_DELIVERED' for e in self.store.events(c.id)))
        context = c._context(a)
        self.assertEqual(context['messages'][0]['from_display_name'], 'Worker 2')
        self.assertEqual(context['messages'][0]['to_display_name'], 'Worker 1')
        second = await self.waiting(c, a, [b.id])
        await asyncio.sleep(.02)
        self.assertFalse(second.done(), 'A consumed message cannot create a polling loop')
        self.assertFalse(any(e['event_type'] == 'MODEL_REQUESTED' for e in self.store.events(c.id)))

    async def test_arrivals_between_context_and_wait_are_not_lost(self):
        c, root, a, b = await self.actors()
        c._send(root, a.id, 'New instructions while your model request was in flight')
        self.assertEqual((await c._wait(a, [b.id]))['wake_reason'], 'message_received')
        c._context(a)
        artifact = c._publish(b, 'finding', 'New fact', 'Evidence')
        result = await c._wait(a, [b.id])
        self.assertEqual(result['artifact_ids'], [artifact['id']])
        c._context(a)
        waiting = await self.waiting(c, a, [b.id])
        unrelated = c._publish(root, 'finding', 'Unrelated target', 'Does not wake this wait')
        await asyncio.sleep(.02)
        self.assertFalse(waiting.done())
        fresh = c._publish(b, 'finding', 'New peer fact', 'More evidence')
        result = await asyncio.wait_for(waiting, .5)
        self.assertEqual(result['wake_reason'], 'artifact_published')
        self.assertEqual(result['artifact_ids'], [fresh['id']])
        self.assertNotIn(unrelated['id'], canonical(result))

    async def test_closed_peer_cycle_is_rejected_with_exact_labels(self):
        c, root, a, b = await self.actors()
        waiting = await self.waiting(c, a, [b.id])
        with self.assertRaisesRegex(PolicyDenied, 'Worker 2 cannot wait for Worker 1'):
            await c._wait(b, [a.id])
        self.assertNotIn(b.id, c.peer_waits.waiters)
        c._publish(b, 'finding', 'Progress instead of waiting', 'Partial result')
        self.assertEqual((await asyncio.wait_for(waiting, .5))['wake_reason'], 'artifact_published')
        self.assertTrue(any(e['event_type'] == 'WAIT_CYCLE_PREVENTED' for e in self.store.events(c.id)))

    async def test_wait_any_external_target_can_break_a_cycle(self):
        c, root, a, b = await self.actors(worker_count=3)
        # A third active worker is a legitimate escape from an apparent A/B cycle.
        third = next(agent for agent in c.agents.values() if agent.objective == 'C')
        wa = await self.waiting(c, a, [b.id, third.id])
        wb = await self.waiting(c, b, [a.id])
        with self.assertRaisesRegex(PolicyDenied, 'waiting on one another'):
            await c._wait(third, [b.id])
        self.assertFalse(wa.done() or wb.done())
        third.status = 'completed'
        c.runners[third.id].cancel()
        self.assertEqual((await asyncio.wait_for(wa, .5))['wake_reason'], 'agent_finished')

    async def test_pending_notification_is_not_a_closed_cycle(self):
        c, root, a, b = await self.actors()
        wa = await self.waiting(c, a, [b.id])
        c._send(b, a.id, 'You can progress now')
        wb = await self.waiting(c, b, [a.id])
        self.assertEqual((await asyncio.wait_for(wa, .5))['wake_reason'], 'message_received')
        self.assertFalse(wb.done())
        self.assertFalse(any(e['event_type'] == 'WAIT_CYCLE_PREVENTED' for e in self.store.events(c.id)))

    async def test_hidden_publication_does_not_wake_isolated_lead(self):
        c, root, a, b = await self.actors('isolated')
        waiting = await self.waiting(c, root, [b.id])
        artifact = c._publish(b, 'finding', 'HIDDEN', 'HIDDEN CONTENT')
        await asyncio.sleep(.02)
        self.assertFalse(waiting.done())
        with self.assertRaises(PolicyDenied): c._send(b, root.id, 'Forbidden route')
        self.assertNotIn(artifact['id'], canonical(c._context(root)))
        b.status = 'completed'
        c.runners[b.id].cancel()
        result = await asyncio.wait_for(waiting, .5)
        self.assertEqual(result['wake_reason'], 'agent_finished')
        self.assertIn(artifact['id'], canonical(c._context(root)), 'Completion makes the isolated result visible')

    async def test_wait_releases_solver_slot_and_cancellation_only_cancels_notifier(self):
        c, root, a, b = await self.actors(concurrency=1)
        await c.admission.acquire(a)
        waiting = await self.waiting(c, a, [b.id])
        self.assertNotIn(a.id, c.admission.active)
        await asyncio.wait_for(c.admission.acquire(b), .5)
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)
        self.assertFalse(c.peer_waits.waiters)
        self.assertFalse(c.runners[b.id].done())
        c.admission.release(b)
        await asyncio.wait_for(c.admission.acquire(a), .5)
        c.admission.release(a)

    async def test_names_survive_old_checkpoint_and_do_not_number_roles_globally(self):
        c, root, a, b = await self.actors()
        candidate = c._publish(a, 'finding', 'Candidate', 'data')
        reviewer = c.agents[c._verify(root, candidate['id'])['agent_id']]
        self.assertEqual(c.agent_names(), {root.id:'Lead', a.id:'Worker 1', b.id:'Worker 2', reviewer.id:'Verifier 1'})
        self.assertIn('You are Worker 2', c._context(b)['identity_note'])
        self.assertEqual(c._context(reviewer)['agents'], [])
        save_checkpoint(c, SimpleNamespace(status='paused', elapsed_time=1))
        state = copy.deepcopy(self.store.records(c.id, 'checkpoint')[-1])
        for row in state['agents']: row.pop('display_name')
        restored = Controller(task_from_dict(state['task']), IdleProvider(), self.store)
        restore_controller(restored, state, c.task.budget)
        self.assertEqual(restored.agent_names(), c.agent_names())
        self.assertFalse(restored.peer_waits.waiters)
        self.assertEqual(restored._context(restored.agents[a.id])['agent']['display_name'], 'Worker 1')
        self.assertTrue(self.store.verify_integrity())
        rows = [{'id': 'l', 'role': 'lead'}, {'id': 'w', 'role': 'worker'}, {'id': 'v', 'role': 'verifier'}, {'id':'w2','role':'worker'}]
        self.assertEqual(agent_names(rows), {'l':'Lead','w':'Worker 1','v':'Verifier 1','w2':'Worker 2'})
        report = report_markdown({'agents': rows, 'events': [{'event_type':'WAIT_STARTED','agent_id':'w','payload':{'agent_ids':['w2']}}]})
        self.assertIn('Worker 1 waiting for Worker 2', report)

    async def test_real_controller_completes_peer_handoff_that_previously_deadlocked(self):
        c = Controller(make_task(1), WaitingPeerProvider(), self.store, acceptance=host_acceptance)
        self.controllers.append(c)
        c.action_observer = lambda agent, action, args, result: record_reads(c, agent, action, args, result)
        result = await asyncio.wait_for(c.run(), 5)
        outcome = assessment(c, result)
        for field in ('task_acceptance_passed', 'peer_use_observed', 'audit_intact', 'cost_reconciled'):
            self.assertTrue(outcome[field], outcome)
        self.assertFalse(c.peer_waits.waiters)
        self.assertTrue(any(e['event_type'] == 'WAIT_RESUMED' and e['payload']['wake_reason'] in ('message_received', 'artifact_published')
                            for e in self.store.events(c.id)))
        self.assertEqual(c.ledger.uncertain_calls, 0)
