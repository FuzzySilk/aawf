"""No paid calls: readiness, attribution, timing diagnosis and capability hints."""
import asyncio
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

from aawf import Controller, Task, Budget, Features
from aawf.diagnostics import report_diagnostics
from aawf.exploration import SynthesisNotReady
from aawf.providers import OpenAIProvider
from aawf.store import Store
from aawf.tools import PolicyDenied
from examples import swarm_schedule as trial
from tests.test_runtime import IdleProvider
from tests.test_continuation import SequenceProvider
from tests.test_swarm_schedule import plan, FINDING


class ReadinessTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name)/'trace.sqlite')
        self.controllers = []

    async def asyncTearDown(self):
        runners = [r for c in self.controllers for r in c.runners.values()]
        for r in runners: r.cancel()
        await asyncio.gather(*runners, return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    async def actors(self, enabled=True):
        contract = replace(trial.candidate_contract(), completed_attempts_required=enabled)
        c = Controller(trial.make_task(), IdleProvider(), self.store, candidate_contract=contract)
        self.controllers.append(c)
        c.started = time.monotonic()
        lead = c._new_agent(c.task.objective, role='lead')
        c.root_id = lead.id
        workers = [c._new_agent(c.task.objective, lead, snapshot={'exploration': c.exploration.assignment(i)}) for i in range(2)]
        for r in c.runners.values(): r.cancel()
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        for a in c.agents.values(): a.status = 'running'
        return c, lead, workers

    def publish(self, c, agent, evidence=(), title='Candidate'):
        return c._publish(agent, **plan(), title=title, evidence=list(evidence))['id']

    async def submissions(self, c, workers):
        refs = []
        for worker in workers:
            ref = self.publish(c, worker)
            await c._complete(worker, 'Completed proposal', [ref])
            refs.append(ref)
        return refs

    async def test_premature_review_wait_vs_attention_uses_current_state(self):
        c, lead, workers = await self.actors()
        candidate = self.publish(c, lead)
        with self.assertRaises(SynthesisNotReady) as caught:
            c._verify(lead, candidate)
        self.assertEqual(caught.exception.diagnosis['category'], 'waiting_on_workers')
        self.assertEqual(len(c.agents), 3)
        workers[1].status = 'budget_exhausted'
        diag = c._context(lead, deliver_messages=False)['candidate_checks']['synthesis_readiness']
        self.assertEqual(diag['category'], 'workers_need_attention')
        self.assertEqual(diag['evaluated_artifact_ids'], [candidate])
        self.assertIn('waiting alone cannot', diag['instruction'])
        workers[1].status = 'running'
        self.assertEqual(c.exploration.review_readiness([candidate])['category'], 'waiting_on_workers')
        self.assertFalse(any(e['event_type']=='VERIFICATION_STARTED' for e in self.store.events(c.id)))

    async def test_false_authorship_and_unsubmitted_revisions_cannot_buy_review(self):
        c, lead, workers = await self.actors()
        refs = await self.submissions(c, workers)
        misleading = c._publish(lead, 'schedule_finding', 'Worker 1 completed submission', FINDING)['id']
        unrelated = self.publish(c, workers[1], title='Worker 2 final replacement')
        bad = self.publish(c, lead, [misleading, unrelated])
        with self.assertRaises(SynthesisNotReady) as caught:
            c._verify(lead, bad)
        self.assertEqual(caught.exception.diagnosis['category'], 'missing_submission_evidence')
        self.assertEqual(set(caught.exception.diagnosis['missing_artifact_ids']), set(refs))
        self.assertEqual(len(c.agents), 3)
        self.assertTrue(c.candidate_checks.check(lead, bad)['passed'], 'Valid schedule does not imply correct provenance')
        with self.assertRaises(SynthesisNotReady):
            await c._complete(lead, 'Claimed approved', [bad])
        self.assertIsNone(c.final)

    async def test_transitive_completed_coverage_allows_review_but_not_approval(self):
        c, lead, workers = await self.actors()
        refs = await self.submissions(c, workers)
        synthesis = self.publish(c, lead, refs)
        revision = self.publish(c, lead, [synthesis])
        result = c._verify(lead, revision)
        reviewer = c.agents[result['agent_id']]
        self.assertEqual(reviewer.verification_target, revision)
        self.assertFalse(c._verified(revision))
        self.assertEqual(c.exploration.review_readiness([revision])['category'], 'ready')
        self.assertNotIn('synthesis_readiness', c._context(reviewer, deliver_messages=False)['candidate_checks'])
        self.assertEqual(c._context(reviewer, deliver_messages=False)['candidate_checks']['recent_checks'], [])
        self.assertTrue(self.store.verify_integrity())

    async def test_old_contract_does_not_acquire_gate_and_continuation_cannot_switch(self):
        c, lead, workers = await self.actors(enabled=False)
        self.assertNotIn('completed_attempts_required', c.candidate_checks.descriptor)
        candidate = self.publish(c, lead)
        result = c._verify(lead, candidate)
        self.assertIn(result['agent_id'], c.agents)
        with self.assertRaisesRegex(ValueError, 'original host contract'):
            Controller(c.task, IdleProvider(), self.store, candidate_contract=trial.candidate_contract())
        with self.assertRaisesRegex(ValueError, 'exploration population'):
            Controller(Task('No population'), IdleProvider(), self.store, candidate_contract=trial.candidate_contract())

    async def test_denied_actions_get_diagnosis_without_retry_or_extra_spending(self):
        provider = SequenceProvider([
            ('call_tool', {'name':'unavailable', 'arguments':{}}),
            ('spawn_agent', {'objective':'Extra worker', 'metadata':{}}),
            ('report_blocker', {'reason':'Stop the test'})])
        c = Controller(Task('Control', features=Features(mode='single'), require_verification=False,
                            budget=Budget(max_steps_per_agent=3)),provider,self.store)
        self.controllers.append(c)
        result = await c.run()
        events = self.store.events(c.id)
        denied = [e['payload']['diagnosis']['category'] for e in events if e['event_type']=='POLICY_BLOCKED']
        self.assertEqual(denied, ['unavailable_tool','fixed_population_or_role'])
        self.assertEqual(sum(e['event_type']=='MODEL_REQUESTED' for e in events), 3)
        self.assertAlmostEqual(result.cost['external_cost'], .012)
        report = '\n'.join(report_diagnostics(events))
        self.assertIn('Unavailable tool requests: 1', report)
        self.assertIn('not a claim that a delay is a deadlock', report)


class CapabilityTests(unittest.TestCase):
    def payload(self, **context):
        return OpenAIProvider(api_key='test',model='test',input_price=1,output_price=1)._payload(context,100)

    def actions(self, payload):
        return next(t for t in payload['tools'] if t['name']=='aawf_action')['parameters']['properties']['action']['enum']

    def test_fixed_artifact_team_cannot_select_tools_or_spawning(self):
        actions = self.actions(self.payload(features={'mode':'fixed'},tools=[],agent={'id':'lead','role':'lead'}))
        self.assertNotIn('call_tool',actions)
        self.assertNotIn('spawn_agent',actions)
        self.assertNotIn('assign_files',actions)
        self.assertIn('request_verification',actions)
        self.assertIn('message_agent',actions)
        self.assertIn('wait',actions)

    def test_adaptive_tools_remain_and_single_review_not_advertised(self):
        actions = self.actions(self.payload(features={'mode':'adaptive'},tools=[{'name':'custom'}]))
        self.assertIn('call_tool',actions)
        self.assertIn('spawn_agent',actions)
        self.assertNotIn('request_verification',self.actions(self.payload(features={'mode':'single'})))
        worker = self.payload(features={'mode':'adaptive'},agent={'id':'worker','role':'worker'},
                              host_workflow={'mode':'python_program','completion_scope':'subtask'})
        self.assertIn('assign_files',self.actions(worker), 'Producer workers retain child file-assignment capability')

    def test_verifier_needs_own_evidence_to_advertise_report(self):
        ctx = {'agent':{'id':'reviewer','role':'verifier'},'tools':[], 'artifact_index':[{'id':'target','author':'lead'}]}
        payload = self.payload(**ctx)
        self.assertNotIn('aawf_verification_report',[f['name'] for f in payload['tools']])
        self.assertFalse({'request_verification','spawn_agent','complete_agent','broadcast','message_agent','wait'} & set(self.actions(payload)))
        ctx['artifact_index'].append({'id':'evidence','author':'reviewer'})
        self.assertIn('aawf_verification_report',[f['name'] for f in self.payload(**ctx)['tools']])

    def test_budget_and_wait_cycles_report_as_distinct_historical_causes(self):
        report = '\n'.join(report_diagnostics([{'event_type':'MODEL_BUDGET_BLOCKED','payload':{}},
                                               {'event_type':'WAIT_CYCLE_PREVENTED','payload':{}}]))
        self.assertIn('token/cost admission: 1',report)
        self.assertIn('Closed wait cycles prevented: 1',report)
        self.assertIn('do not restart agents',report)
