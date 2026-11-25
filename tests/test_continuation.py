import asyncio
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aawf import Budget, Controller, Decision, Features, Task, Usage
from aawf.continuation import load_checkpoint, restore_controller
from aawf.store import Store
from aawf.tools import PolicyDenied, Registry, Tool


class SequenceProvider:
    def __init__(self, actions):
        self.actions = actions
        self.contexts = []

    def estimate(self, context, max_output_tokens):
        return Usage(5, 5, .01)

    async def next(self, context, max_output_tokens):
        self.contexts.append(context)
        action, args = self.actions[context['agent']['step']]
        return Decision(action, args, Usage(2, 2, .004))


class ContinuationTests(unittest.IsolatedAsyncioTestCase):
    async def test_verifier_receives_only_designated_original_briefs_after_restore(self):
        from types import SimpleNamespace
        from aawf.continuation import save_checkpoint, task_from_dict
        from aawf.providers import OpenAIProvider
        task = Task("Review exports", fixed_subtasks=("Implement", "Test"), features=Features(mode="fixed"),
                    context={"python_sandbox": True}, worker_briefs=[
                        {"worker": 1, "text": "worker_only_case"}, {"worker": 2, "text": "verifiable_layout",
                         "share_with_verifiers": True}])
        first = Controller(task, SequenceProvider([]), self.store)
        lead = first._new_agent(task.objective, role="lead")
        first.root_id = lead.id
        reviewer = first._new_agent("Review", lead, role="verifier")
        try:
            save_checkpoint(first, SimpleNamespace(status='paused', elapsed_time=1))
            state = load_checkpoint(self.store, first.id)
            resumed = Controller(task_from_dict(state['task']), SequenceProvider([]), self.store)
            restore_controller(resumed, state, task.budget)
            for controller in (first, resumed):
                agent = controller.agents[reviewer.id]
                for view in (controller._context(agent), controller._read_context(agent, ['task'])):
                    payload = OpenAIProvider._input(view)
                    self.assertIn("verifiable_layout", payload)
                    self.assertNotIn("worker_only_case", payload)
            changed = replace(task, worker_briefs=[{"worker": 1, "text": "worker_only_case", "share_with_verifiers": True}])
            with self.assertRaisesRegex(ValueError, "same worker briefs"):
                restore_controller(Controller(changed, SequenceProvider([]), self.store), state, task.budget)
        finally:
            for runner in first.runners.values():
                runner.cancel()
            await asyncio.gather(*first.runners.values(), return_exceptions=True)

    async def test_recovery_labels_history_and_refreshes_capacity_after_first_action(self):
        import copy
        c, _, state = await self.paused()
        # Reproduce a historical capacity failure without deleting its record.
        root = next(a for a in state['agents'] if a['id']==state['root_id'])
        root['history'] = [{'action':'request_verification','result':{'error':'Lifetime agent cap reached','error_type':'PolicyDenied'}},
                           {'action':'report_blocker','arguments':{'reason':'No slots'},'result':{'status':'blocked'}}]
        original = copy.deepcopy(state)
        events = self.store.events(c.id)
        resumed = self.controller([])
        limits = replace(self.task.budget,max_agents=self.task.budget.max_agents+2,max_steps_per_agent=8)
        restore_controller(resumed,state,limits)
        agent = resumed.agents[resumed.root_id]
        ctx = resumed._context(agent,deliver_messages=False)
        self.assertEqual(state,original)
        self.assertEqual(self.store.events(c.id),events)
        self.assertTrue(all(h['before_continuation'] for h in ctx['recent_history']))
        self.assertEqual(ctx['recent_history'][0]['result']['error'],'Lifetime agent cap reached')
        self.assertEqual(ctx['recovery_state']['remaining_agent_slots'],limits.max_agents-1)
        self.assertEqual(ctx['recovery_state']['changed_limits']['max_agents']['current'],limits.max_agents)
        # Marker remains visible after last_result is replaced by a normal call.
        agent.last_result={'artifacts':[]}
        agent.history.append({'action':'read_workspace','result':agent.last_result})
        ctx=resumed._context(agent,deliver_messages=False)
        self.assertNotIn('before_continuation',ctx['recent_history'][-1])
        self.assertTrue(ctx['recovery_state'])
        resumed.task=replace(resumed.task,budget=replace(limits,max_agents=1))
        self.assertEqual(resumed._context(agent,deliver_messages=False)['recovery_state']['remaining_agent_slots'],0)
        self.assertEqual(resumed._read_context(agent,['recovery_state'])['recovery_state']['remaining_agent_slots'],0)

    async def test_resume_refreshes_whole_roster_reuses_review_and_preserves_old_wait(self):
        from tests.validation_fixtures import inspection_checks
        class Pausing:
            def estimate(self, c, limit):
                return Usage(1_000_000 if c['agent']['role']=='verifier' else 2, 0, .001)
            async def next(self, c, limit):
                step = c['agent']['step']
                if step == 0:
                    return Decision('publish_artifact', {'type':'note', 'title':'Candidate', 'content':'Finished work'}, Usage(1,0,.001))
                if step == 1:
                    return Decision('request_verification', {'artifact_id':c['last_result']['id']}, Usage(1,0,.001))
                return Decision('wait', {}, Usage(1,0,.001))
        task = Task('Check resumed review', budget=Budget(max_steps_per_agent=3))
        first = Controller(task, Pausing(), self.store)
        before = await first.run()
        self.assertEqual(before.status, 'paused')
        state = load_checkpoint(self.store, first.id)
        old_events = self.store.events(first.id)
        reviewer = next(a for a in state['agents'] if a['role']=='verifier')
        candidate = reviewer['verification_target']
        self.assertEqual(reviewer['status'], 'budget_exhausted')
        contexts = []
        class Continuing:
            def estimate(self, c, limit): return Usage(2,0,.001)
            async def next(self, c, limit):
                contexts.append(c)
                own = [a['id'] for a in c['artifact_index'] if a['author']==c['agent']['id']]
                if c['agent']['role']=='verifier':
                    if not own:
                        action, args = 'publish_artifact', {'type':'review','title':'Checked','content':'Fixture evidence'}
                    else:
                        action, args = 'verification_report', {'verdict':'passed', 'findings':['Checked'], 'evidence':own,
                            'criterion_checks':inspection_checks(c['validation_requirements'], own)}
                elif c['last_result'].get('continuation'):
                    action, args = 'request_verification', {'artifact_id':candidate}
                elif any(v['status']=='passed' and v['artifact_id']==candidate for v in c['verification_status']):
                    action, args = 'complete_agent', {'summary':'Done','artifacts':[candidate]}
                else:
                    action, args = 'wait', {}
                return Decision(action, args, Usage(1,0,.001))
        resumed = Controller(task, Continuing(), self.store)
        restore_controller(resumed, state, replace(task.budget, max_steps_per_agent=8))
        self.assertEqual(self.store.events(first.id), old_events, 'Restore preflight must not write audit records')
        self.assertEqual(resumed.agents[reviewer['id']].status, 'pending')
        self.assertNotIn('budget', resumed.agents[reviewer['id']].summary)
        after = await resumed.run()
        self.assertEqual(after.status, 'completed')
        self.assertTrue(after.verified)
        self.assertEqual(after.agents_used, 2)
        lead_context = next(c for c in contexts if c['agent']['role']=='lead')
        self.assertEqual(lead_context['recent_history'][-1]['result']['agents'][0]['status'], 'budget_exhausted')
        self.assertTrue(lead_context['last_result']['continuation'])
        current = next(a for a in lead_context['agents'] if a['id']==reviewer['id'])
        self.assertIn(current['status'], {'pending','running'})
        self.assertNotIn('budget', current['summary'])
        events = self.store.events(first.id)
        resumed_at = next(i for i,e in enumerate(events) if e['event_type']=='TASK_RESUMED')
        first_request = next(i for i,e in enumerate(events[resumed_at:],resumed_at) if e['event_type']=='MODEL_REQUESTED')
        refreshed = {e['agent_id'] for e in events[resumed_at:first_request] if e['event_type']=='AGENT_RESUMED'}
        self.assertEqual(refreshed, set(resumed.agents))
        self.assertEqual(sum(e['event_type']=='VERIFICATION_STARTED' for e in events), 1)
        self.assertAlmostEqual(after.cost['external_cost'], before.cost['external_cost'] + .001 * len(contexts))
        self.assertTrue(self.store.verify_integrity())

    async def test_resume_preserves_host_requirement_contract(self):
        from aawf.validation import requirements, contract_hash
        self.task = replace(self.task, acceptance_criteria=('Example output is reproducible.',),
                            context={'required_files': ['app.py', 'README.md']})
        c, _, state = await self.paused()
        next_c = self.controller([], task=replace(self.task, acceptance_criteria=('Try to replace criteria',)))
        restore_controller(next_c, state, replace(self.task.budget, max_steps_per_agent=2))
        self.assertEqual(requirements(next_c.task), requirements(c.task))
        self.assertEqual(contract_hash(next_c.task), contract_hash(c.task))
        self.assertEqual(next_c.task.context['required_files'], ['app.py', 'README.md'])
        self.assertEqual(next_c.task.validation_version, 1)

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.calls = []
        self.registry = Registry([Tool('append', 'Side effect', lambda: self.calls.append('once'))])
        self.task = Task('Persist work', budget=Budget(max_steps_per_agent=1),
                         features=Features(mode='single', verification=False), require_verification=False)

    async def asyncTearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def controller(self, actions, task=None):
        return Controller(task or self.task, SequenceProvider(actions), self.store, self.registry)

    async def paused(self):
        c = self.controller([('call_tool', {'name': 'append', 'arguments': {}})])
        result = await c.run()
        self.assertEqual(result.status, 'paused')
        return c, result, load_checkpoint(self.store, c.id)

    async def test_resume_keeps_ids_history_charges_turns_without_replaying_tool(self):
        c, first, state = await self.paused()
        next_c = self.controller([('call_tool', {'name': 'append', 'arguments': {}}),
                                  ('report_blocker', {'reason': 'Need input'})])
        restore_controller(next_c, state, replace(self.task.budget, max_steps_per_agent=2, max_external_cost=6))
        second = await next_c.run()
        self.assertEqual(second.status, 'blocked')
        self.assertEqual(second.task_id, first.task_id)
        self.assertEqual(next_c.root_id, c.root_id)
        self.assertEqual(self.calls, ['once'])
        self.assertEqual(second.cost['total_tokens'], 8)
        self.assertAlmostEqual(second.cost['external_cost'], .008)
        self.assertEqual(second.cost['tool_calls'], 1)
        self.assertEqual(next_c.agents[c.root_id].turns_used, 2)
        context = next_c.provider.contexts[0]
        self.assertEqual(context['recent_history'][0]['action'], 'call_tool')
        self.assertTrue(context['last_result']['continuation'])
        self.assertEqual(len([e for e in self.store.events(c.id) if e['event_type'] == 'AGENT_STARTED']), 1)
        self.assertTrue(self.store.verify_integrity())

    async def test_exhausted_turns_and_decreasing_limits_rejected(self):
        _, _, state = await self.paused()
        with self.assertRaisesRegex(ValueError, 'turns'):
            restore_controller(self.controller([]), state, self.task.budget)
        with self.assertRaisesRegex(ValueError, 'cannot be reduced'):
            restore_controller(self.controller([]), state, replace(self.task.budget, max_external_cost=1))

    async def test_total_wall_time_excludes_paused_time(self):
        _, first, state = await self.paused()
        state['elapsed'] = 10
        c = self.controller([None, ('report_blocker', {'reason': 'Check'})])
        restore_controller(c, state, replace(self.task.budget, max_steps_per_agent=2))
        result = await c.run()
        self.assertGreaterEqual(result.elapsed_time, 10)
        self.assertLess(result.elapsed_time, 12)
        state['elapsed'] = 121
        with self.assertRaisesRegex(ValueError, 'time allowance'):
            restore_controller(self.controller([]), state, replace(self.task.budget, max_steps_per_agent=2))

    async def test_crash_after_checkpoint_is_not_automatically_resumed(self):
        c, _, _ = await self.paused()
        c.emit('MODEL_REQUESTED', {'reserved_tokens': 10, 'reserved_cost': .01})
        with self.assertRaisesRegex(ValueError, 'did not stop cleanly'):
            load_checkpoint(self.store, c.id)

    async def test_audit_failure_and_unsettled_usage_rejected(self):
        c, _, state = await self.paused()
        with patch.object(self.store, 'verify_integrity', return_value=False):
            with self.assertRaisesRegex(ValueError, 'integrity'):
                load_checkpoint(self.store, c.id)
        state['accounts'][c.root_id]['reserved_tokens'] = 10
        self.store.put(c.id, 'checkpoint', state, 'CHECKPOINT_SAVED')
        with self.assertRaisesRegex(ValueError, 'Unsettled'):
            load_checkpoint(self.store, c.id)

    async def test_ambiguous_external_side_effect_blocks_continuation(self):
        def failed():
            self.calls.append('happened')
            raise OSError('Connection lost after action')
        self.registry = Registry([Tool('external_send', 'External action', failed)])
        c = self.controller([('call_tool', {'name': 'external_send', 'arguments': {}})])
        result = await c.run()
        self.assertEqual(result.status, 'failed')
        with self.assertRaisesRegex(ValueError, 'unknown outcome'):
            load_checkpoint(self.store, c.id)
        self.assertEqual(self.calls, ['happened'])

    async def test_pause_settles_inflight_usage_and_preserves_messages(self):
        class Waiting(SequenceProvider):
            async def next(self, context, max_output_tokens):
                self.contexts.append(context)
                await asyncio.sleep(10)
        c = Controller(self.task, Waiting([]), self.store, self.registry)
        runner = asyncio.create_task(c.run())
        while not c.provider.contexts:
            await asyncio.sleep(.001)
        c.request_pause()
        result = await runner
        state = load_checkpoint(self.store, c.id)
        self.assertEqual(result.status, 'paused')
        self.assertEqual(result.cost['uncertain_calls'], 1)
        self.assertEqual(result.cost['total_tokens'], 10)
        self.assertAlmostEqual(result.cost['external_cost'], .01)
        next_c = self.controller([None, ('report_blocker', {'reason': 'Check'})])
        state['pending_messages'][c.root_id] = [{'id': 'saved-message', 'content': 'Preserved'}]
        restore_controller(next_c, state, replace(self.task.budget, max_steps_per_agent=2))
        later = await next_c.run()
        self.assertEqual(next_c.provider.contexts[0]['messages'][0]['id'], 'saved-message')
        self.assertEqual(later.cost['uncertain_calls'], 1)
        self.assertEqual(later.cost['total_tokens'], 14)

    async def test_legacy_clean_lead_run_reconciles_usage(self):
        with patch('aawf.continuation.save_checkpoint'):
            c = self.controller([('call_tool', {'name': 'append', 'arguments': {}})])
            result = await c.run()
        state = load_checkpoint(self.store, c.id)
        self.assertEqual(state['accounts'][c.root_id]['tokens'], result.cost['total_tokens'])
        self.assertEqual(state['agents'][0]['turns_used'], 1)
        self.assertEqual(state['agents'][0]['history'][0]['action'], 'call_tool')

    async def test_completed_run_cannot_continue(self):
        c = self.controller([('publish_artifact', {'type': 'summary', 'title': 'Result', 'content': 'done'})])
        _, _, state = await self.paused()
        state['status'] = 'completed'
        self.store.put(state['id'], 'checkpoint', state, 'CHECKPOINT_SAVED')
        with self.assertRaisesRegex(ValueError, 'already completed'):
            load_checkpoint(self.store, state['id'])

    async def test_capabilities_cannot_disappear_or_remove_python_requirement(self):
        _, _, state = await self.paused()
        c = self.controller([])
        c.tools = Registry()
        budget = replace(self.task.budget, max_steps_per_agent=2)
        with self.assertRaisesRegex(ValueError, 'capability is unavailable'):
            restore_controller(c, state, budget)
        state['task']['context']['python_sandbox'] = True
        with self.assertRaisesRegex(ValueError, 'Cannot remove'):
            restore_controller(self.controller([]), state, budget, python_sandbox=False)

    async def test_verifier_denial_explains_its_actual_role(self):
        from aawf.models import Agent
        c = self.controller([])
        verifier = Agent('reviewer', c.id, 'lead', 'Review', 'verifier', 1, (), {}, verification_target='candidate')
        with self.assertRaisesRegex(PolicyDenied, 'You ARE the assigned verifier'):
            c._verify(verifier, 'candidate')

    async def test_completed_independent_review_survives_resume_and_legacy_import(self):
        from tests.test_runtime import ReviewReservationProvider
        for legacy in [False, True]:
            task = Task('Review', budget=Budget(max_steps_per_agent=3))
            c = Controller(task, ReviewReservationProvider(), self.store)
            if legacy:
                with patch('aawf.continuation.save_checkpoint'):
                    before = await c.run()
            else:
                before = await c.run()
            self.assertEqual(before.status, 'paused')
            self.assertEqual(len(before.verification_summary), 1)
            state = load_checkpoint(self.store, c.id)
            resumed = Controller(task, ReviewReservationProvider(), self.store)
            restore_controller(resumed, state, replace(task.budget, max_steps_per_agent=4))
            after = await resumed.run()
            self.assertEqual(after.status, 'completed')
            self.assertTrue(after.verified)
            self.assertEqual(after.agents_used, 2)
            self.assertEqual(len(after.verification_summary), 1)
            self.assertEqual(after.cost['total_tokens'], before.cost['total_tokens'] + 2)
            with self.assertRaisesRegex(ValueError, 'already completed'):
                load_checkpoint(self.store, c.id)
