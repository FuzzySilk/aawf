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
from aawf.runtime import VerificationRequired
from tests.test_runtime import IdleProvider
from tests.test_swarm_schedule import PeerProvider
from tests.validation_fixtures import inspection_checks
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


class DelayedReviewProvider(IdleProvider):
    """The host must not call the lead between review notes and formal verdict."""
    def __init__(self, verdict):
        self.verdict = verdict
        self.notes_requested = asyncio.Event()
        self.release_notes = asyncio.Event()
        self.verdict_requested = asyncio.Event()
        self.release_verdict = asyncio.Event()
        self.lead_calls = 0
        self.candidate = None

    async def next(self, context, limit):
        last = context['last_result']
        if context['agent']['role'] == 'verifier':
            if not last:
                self.notes_requested.set()
                await self.release_notes.wait()
                return Decision('publish_artifact', {'type':'finding', 'title':'Preliminary notes', 'content':'Inspection evidence'}, Usage(1,1,.001))
            self.verdict_requested.set()
            await self.release_verdict.wait()
            return Decision('verification_report', {'verdict':self.verdict, 'findings':['Independent check'],
                'evidence':[last['id']], 'criterion_checks':inspection_checks(context['validation_requirements'], [last['id']], 'unverified' if self.verdict == 'unresolved' else self.verdict)}, Usage(1,1,.001))
        self.lead_calls += 1
        if self.lead_calls == 1:
            action, args = 'publish_artifact', {'type':'design','title':'Candidate','content':'Concrete design'}
        elif self.lead_calls == 2:
            self.candidate = last['id']
            action, args = 'request_verification', {'artifact_id':self.candidate}
        elif self.lead_calls == 3:
            action, args = 'wait', {'agent_ids':[last['agent_id']]}
        else:
            assert self.release_verdict.is_set(), 'Lead woke on preliminary review evidence'
            assert last['verification_status'][0]['status'] == self.verdict, last
            if self.verdict == 'passed':
                action, args = 'complete_agent', {'summary':'Reviewed exact candidate','artifacts':[self.candidate]}
            else:
                action, args = 'report_blocker', {'reason':'Independent review rejected candidate'}
        return Decision(action, args, Usage(1,1,.001))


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

    async def reviewer(self, c, root):
        candidate = c._publish(root, 'design', 'Review candidate', 'Content')
        reviewer = c.agents[c._verify(root, candidate['id'])['agent_id']]
        c.runners[reviewer.id].cancel()
        await asyncio.gather(c.runners[reviewer.id], return_exceptions=True)
        reviewer.status = 'running'
        c.runners[reviewer.id] = asyncio.create_task(asyncio.Event().wait())
        return candidate, reviewer

    async def test_review_only_wait_ignores_notes_and_unrelated_mail_before_and_during_wait(self):
        c, root, a, b = await self.actors()
        candidate, reviewer = await self.reviewer(c, root)
        c._context(root)
        first = c._publish(reviewer, 'finding', 'Early notes', 'Not a verdict')
        c._send(a, root.id, 'Unrelated update')
        waiting = await self.waiting(c, root, [reviewer.id])
        c._publish(reviewer, 'finding', 'More notes', 'Still not a verdict')
        c._send(b, root.id, 'Another update')
        for _ in range(10): await asyncio.sleep(0)
        self.assertFalse(waiting.done())
        self.assertFalse(c.peer_waits.waiters[root.id]['event'].is_set())
        self.assertEqual(len(c.mailboxes[root.id]), 2)
        c._report(reviewer, 'passed', ['Checked'], [first['id']], criterion_checks=inspection_checks(c.task,[first['id']]))
        c.runners[reviewer.id].cancel()
        result = await asyncio.wait_for(waiting,.5)
        self.assertEqual(result['wake_reason'], 'verification_finished')
        status = result['verification_status'][0]
        self.assertEqual(status['status'], 'passed')
        self.assertEqual(status['next_action']['artifacts'], [candidate['id']])
        self.assertNotIn('criterion_checks',status['reports'][0])
        self.assertEqual(len(c._context(root)['messages']),2)

    async def test_mixed_wait_ignores_review_notes_but_wakes_on_worker_progress(self):
        c, root, a, b = await self.actors()
        candidate, reviewer = await self.reviewer(c, root)
        waiting = await self.waiting(c, root, [reviewer.id, a.id])
        c._publish(reviewer, 'finding', 'Review notes', 'Not final')
        for _ in range(10): await asyncio.sleep(0)
        self.assertFalse(waiting.done())
        c._publish(a, 'finding', 'Worker progress', 'New result')
        result = await asyncio.wait_for(waiting,.5)
        self.assertEqual(result['wake_reason'],'artifact_published')
        self.assertEqual(result['verification_status'][0]['status'],'pending')

    async def test_review_termination_without_verdict_never_claims_pass(self):
        for stop in ('failed','cancelled','paused','blocked'):
            with self.subTest(stop=stop):
                c, root, a, b = await self.actors()
                candidate, reviewer = await self.reviewer(c, root)
                waiting = await self.waiting(c, root, [reviewer.id])
                reviewer.status = stop
                c.runners[reviewer.id].cancel()
                result = await asyncio.wait_for(waiting,.5)
                self.assertEqual(result['wake_reason'],'verification_finished')
                self.assertNotEqual(result['verification_status'][0]['status'],'passed')
                self.assertFalse(c._verified(candidate['id']))
                again = await c._wait(root, [reviewer.id])
                self.assertEqual(again['wake_reason'],'no_pending_agents')
                self.assertNotEqual(again['verification_status'][0]['status'],'passed')

    async def test_hidden_review_target_not_disclosed_by_wait_result(self):
        c, root, a, b = await self.actors('isolated')
        candidate, reviewer = await self.reviewer(c, root)
        # Lead roster access does not imply visibility of an unfinished worker's artifact.
        hidden = c._publish(a, 'design', 'Hidden candidate', 'Private result')
        reviewer.verification_target = hidden['id']
        waiting = await self.waiting(c, root, [reviewer.id])
        reviewer.status='cancelled'; c.runners[reviewer.id].cancel()
        result = await asyncio.wait_for(waiting,.5)
        self.assertNotIn('verification_status',result)
        self.assertNotIn(hidden['id'],canonical(result))

    async def test_real_controller_waits_for_delayed_verdict_without_extra_lead_calls(self):
        for verdict in ('passed','failed','unresolved'):
            with self.subTest(verdict=verdict):
                provider = DelayedReviewProvider(verdict)
                c = Controller(Task('Produce a design'), provider, self.store)
                self.controllers.append(c)
                job = asyncio.create_task(c.run()); self.jobs.append(job)
                await asyncio.wait_for(provider.notes_requested.wait(),2)
                for _ in range(30):
                    if c.root_id in c.peer_waits.waiters: break
                    await asyncio.sleep(0)
                self.assertIn(c.root_id,c.peer_waits.waiters)
                provider.release_notes.set()
                await asyncio.wait_for(provider.verdict_requested.wait(),2)
                for _ in range(30): await asyncio.sleep(0)
                self.assertEqual(provider.lead_calls,3)
                self.assertIn(c.root_id,c.peer_waits.waiters)
                provider.release_verdict.set()
                result = await asyncio.wait_for(job,2)
                self.assertEqual(result.status,'completed' if verdict=='passed' else 'blocked')
                self.assertEqual(provider.lead_calls,4)
                self.assertEqual(len([a for a in self.store.records(c.id,'artifact') if a['author']==c.root_id]),1)
                self.assertEqual(c.ledger.uncertain_calls,0)
                self.assertTrue(self.store.verify_integrity())

    async def test_review_wait_releases_slot_and_cancels_without_stopping_reviewer(self):
        c, root, a, b = await self.actors(concurrency=1)
        candidate, reviewer = await self.reviewer(c, root)
        await c.admission.acquire(root)
        waiting = await self.waiting(c, root, [reviewer.id])
        await asyncio.wait_for(c.admission.acquire(a),.5)
        c._publish(reviewer,'finding','Early notes','Not final')
        waiting.cancel()
        await asyncio.gather(waiting,return_exceptions=True)
        self.assertFalse(c.peer_waits.waiters)
        self.assertFalse(c.runners[reviewer.id].done())
        self.assertNotIn(root.id,c.admission.active)
        c.admission.release(a)

    async def test_reviewed_candidate_survives_revision_without_approval_transfer(self):
        c = Controller(Task('Produce a design'),IdleProvider(),self.store)
        self.controllers.append(c); c.started=time.monotonic()
        root=c._new_agent(c.task.objective,role='lead');c.root_id=root.id
        c.runners[root.id].cancel();await asyncio.gather(c.runners[root.id],return_exceptions=True)
        candidate, reviewer=await self.reviewer(c,root)
        evidence=c._publish(reviewer,'finding','Review','Independent checks')
        c._report(reviewer,'passed',['Checked'],[evidence['id']],criterion_checks=inspection_checks(c.task,[evidence['id']]))
        c.runners[reviewer.id].cancel();await asyncio.gather(c.runners[reviewer.id],return_exceptions=True)
        already_done=await c._wait(root,[reviewer.id])
        self.assertEqual(already_done['verification_status'][0]['status'],'passed')
        revision=c._publish(root,'design','Revision','Substantively changed content')
        self.assertEqual(c._context(root)['finalization']['reviewed_candidates'],[{'artifact_id':candidate['id'],'title':candidate['title']}])
        self.assertNotIn('finalization',c._context(reviewer))
        with self.assertRaises(VerificationRequired):
            await c._complete(root,'New version',[revision['id']])
        c.acceptance=lambda task,artifacts:'Independent acceptance still fails'
        with self.assertRaisesRegex(PolicyDenied,'Host acceptance check failed'):
            await c._complete(root,'Reviewed version',[candidate['id']])
        c.acceptance=None
        await c._complete(root,'Choose existing reviewed version',[candidate['id']])
        self.assertEqual(c.final['artifacts'],[candidate['id']])
        self.assertFalse(c._verified(revision['id']))

    async def test_report_distinguishes_candidate_reviews_from_run_completion(self):
        report=report_markdown({'results':[{'status':'blocked','verified':False}],
            'artifacts':[{'id':'old','title':'Incomplete draft'}, {'id':'good','title':'Combined design'}],
            'verification':[{'artifact_id':'old','verdict':'failed'}, {'artifact_id':'good','verdict':'passed'}]})
        self.assertIn('1 passed, 1 failed, 0 unresolved',report)
        self.assertIn('**Run status:** blocked',report)
        self.assertIn('**Candidate:** Combined design · **Recorded verdict:** PASSED',report)
        self.assertIn('a passing candidate does not mean the run completed',report)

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
