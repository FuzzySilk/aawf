import asyncio
import tempfile
import time
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

from aawf import Budget, Controller, Decision, Features, Organization, OrganizationV2, Task, Usage
from aawf.benchmarks import ScriptedProvider, builtin_cases
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.evaluation import make_task, score
from aawf.gui import validate_request
from aawf.providers import ProviderError
from aawf.report import report_markdown
from aawf.store import Store
from aawf.tools import PolicyDenied, Registry, Tool
from tests.test_continuation import SequenceProvider
from tests.test_runtime import IdleProvider


def solo():
    return Task('Scheduling control', features=Features(mode='single', verification=False), require_verification=False,
                organization=OrganizationV2(strategy='direct', population='single', workers=0,
                    verification='disabled', worker_slots=0, verifier_slots=0, max_active_solvers=1))


class CapacityContractTests(unittest.TestCase):
    def test_dashboard_admits_v2_and_report_distinguishes_requested_population(self):
        config = OrganizationV2(population='fixed', workers=2, max_active_solvers=1)
        task = validate_request({'request_id': 'v2-team-example', 'objective': 'Work',
                                 'fixed_subtasks': ['A', 'B'], 'organization': asdict(config)})[2]
        self.assertEqual(task.organization, config)
        report = report_markdown({'agents': [{'id': 'a', 'role': 'worker', 'status': 'cancelled'}],
            'events': [{'event_type': 'TASK_STARTED', 'payload': asdict(task)},
                       {'event_type': 'SOLVER_SLOT_ACQUIRED', 'payload': {'active': 1}}]})
        self.assertIn('requested 2; created 1; completed 0', report)
        self.assertIn('solver turns:** 1 / 1', report)

    def test_v2_round_trip_does_not_change_v1(self):
        config = OrganizationV2(max_active_solvers=2)
        self.assertEqual(Organization.from_dict(asdict(config)), config)
        self.assertIs(type(Organization.from_dict(asdict(Organization()))), Organization)
        self.assertTrue(Organization(max_active_solvers=1).runtime_limitations())
        self.assertFalse(config.runtime_limitations())
        with self.assertRaises(ValueError):
            Organization.from_dict({**asdict(Organization()), 'worker_slots': 2})
        with self.assertRaises(ValueError):
            Organization.from_dict({**asdict(config), 'version': 3})

    def test_role_pool_validation_and_global_budget(self):
        for changes in ({'worker_slots': True}, {'verifier_slots': -1}, {'coordinator_slots': 2},
                        {'verification': 'disabled'}, {'verifier_slots': 0},
                        {'population': 'fixed', 'workers': 3, 'worker_slots': 2}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                OrganizationV2(**changes)
        with self.assertRaisesRegex(ValueError, 'lifetime budget'):
            Task('Work', budget=Budget(max_agents=4), organization=OrganizationV2())
        with self.assertRaisesRegex(ValueError, 'depth'):
            Task('Work', budget=Budget(max_agent_depth=0), organization=OrganizationV2())
        with self.assertRaisesRegex(ValueError, 'cannot execute'):
            Task('Work', organization=OrganizationV2(communication='direct_peer'))


class SchedulingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.controllers = []

    def controller(self, task, provider=None, tools=None):
        c = Controller(task, provider or IdleProvider(), self.store, tools)
        c.started = time.monotonic()
        self.controllers.append(c)
        return c

    async def asyncTearDown(self):
        for c in self.controllers:
            for runner in c.runners.values():
                runner.cancel()
            await asyncio.gather(*c.runners.values(), return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    async def test_fixed_population_completes_with_one_solver_slot_and_review(self):
        case = builtin_cases()[0]
        task = make_task(case, Features(mode='fixed'), Budget(max_agents=6))
        task = replace(task, organization=OrganizationV2(population='fixed', workers=3,
                           worker_slots=3, max_active_solvers=1))
        c = self.controller(task, ScriptedProvider(), Registry(case.tools()))
        result = await asyncio.wait_for(c.run(), 5)
        self.assertEqual(result.status, 'completed')
        self.assertEqual(score(result, case.expected), 1)
        self.assertTrue(result.verified)
        self.assertEqual(c.admission.counts(), {'coordinator': 1, 'worker': 3, 'verifier': 1})
        events = self.store.events(c.id)
        acquired = [e for e in events if e['event_type'] == 'SOLVER_SLOT_ACQUIRED']
        released = [e for e in events if e['event_type'] == 'SOLVER_SLOT_RELEASED']
        self.assertTrue(acquired)
        self.assertEqual(len(acquired), len(released))
        self.assertTrue(all(e['payload']['active'] == 1 for e in acquired))
        self.assertFalse(c.admission.active)
        self.assertFalse(c.admission.waiting)
        self.assertFalse(any(e['event_type'] == 'SPAWN_DECISION' for e in events))

    async def test_dashboard_worker_plan_matches_runtime_reservations(self):
        task = validate_request({'request_id': 'budget-plan-test', 'objective': 'Work',
            'mode': 'fixed', 'fixed_subtasks': ['A', 'B'], 'completion_reserve_percent': 40,
            'budget': {'max_external_cost': 1, 'max_tokens': 10000}})[2]
        c = self.controller(task)
        lead = c._new_agent(task.objective, role='lead')
        c.root_id = lead.id
        worker = c._new_agent('A', lead)
        plan = c._context(lead)['budget']['worker_plan']
        self.assertEqual(plan['suggested_tokens_per_worker'], 3000)
        self.assertEqual(plan['suggested_cost_per_worker'], .3)
        self.assertEqual(c.ledger.remaining(worker.id), (6000, .6))

    async def test_review_forecast_respects_workers_role_pool_and_spent_slots(self):
        org = OrganizationV2(population='fixed', workers=2, worker_slots=2, verifier_slots=2)
        task = Task('Work', organization=org, fixed_subtasks=('A','B'), features=Features(mode='fixed'),
                    budget=Budget(max_agents=8))
        c = self.controller(task)
        lead = c._new_agent('Lead', role='lead')
        c.root_id = lead.id
        self.assertEqual(c.admission.review_plan()['unstarted_fixed_workers'], 2)
        self.assertEqual(c.admission.review_plan()['additional_rechecks_after_next_review'], 1)
        reviewer = c._new_agent('Inspect', lead, role='verifier')
        reviewer.status = 'failed'
        c._new_agent('A', lead)
        self.assertEqual(c.admission.review_plan()['new_review_attempts_available'], 1)
        self.assertEqual(c.admission.review_plan()['additional_rechecks_after_next_review'], 0)

    async def test_model_and_tool_execution_share_the_solver_limit(self):
        for limit in (1, 2):
            occupancy = {'active': 0, 'peak': 0, 'tools': 0}
            async def work():
                occupancy['active'] += 1
                occupancy['peak'] = max(occupancy['peak'], occupancy['active'])
                try:
                    await asyncio.sleep(.01)
                finally:
                    occupancy['active'] -= 1
            async def tool():
                occupancy['tools'] += 1
                await work()
                return 'done'
            class Provider:
                def estimate(self, context, limit): return Usage(5, 5, .01)
                async def next(self, context, limit):
                    await work()
                    if context['agent']['role'] == 'worker':
                        if context['agent']['step'] == 0:
                            return Decision('call_tool', {'name': 'work', 'arguments': {}}, Usage(1, 1, .001))
                        return Decision('complete_agent', {'summary': 'Worked'}, Usage(1, 1, .001))
                    pending = [a['id'] for a in context['agents'] if a['role'] == 'worker' and a['status'] != 'completed']
                    return Decision('wait', {'agent_ids': pending}, Usage(1, 1, .001)) if pending else Decision('report_blocker', {'reason': 'Control finished'}, Usage(1, 1, .001))
            task = Task('Work', features=Features(mode='fixed', verification=False), require_verification=False,
                        fixed_subtasks=('A', 'B'), organization=OrganizationV2(population='fixed', workers=2,
                            verification='disabled', verifier_slots=0, max_active_solvers=limit))
            c = self.controller(task, Provider(), Registry([Tool('work', 'Explicit async test double', tool)]))
            await asyncio.wait_for(c.run(), 5)
            self.assertEqual(occupancy['tools'], 2)
            self.assertEqual(occupancy['peak'], limit)
            self.assertEqual(occupancy['active'], 0)
            self.assertFalse(c.admission.active)

    async def test_role_slots_are_lifetime_and_cannot_borrow_verifier_capacity(self):
        c = self.controller(Task('Work', organization=OrganizationV2(worker_slots=1, verifier_slots=2)))
        root = c._new_agent('Lead', role='lead'); c.root_id = root.id
        worker = c._new_agent('Worker', root)
        worker.status = 'completed'
        with self.assertRaisesRegex(PolicyDenied, 'Worker lifetime'):
            c._new_agent('Replacement', root, role='synthesizer')
        c._new_agent('Review 1', root, role='verifier')
        c._new_agent('Review 2', root, role='verifier')
        with self.assertRaisesRegex(PolicyDenied, 'Verifier lifetime'):
            c._new_agent('Review 3', root, role='verifier')
        self.assertEqual(len(c.agents), 4)  # A global fifth slot cannot bypass role pools.
        from aawf.repairs import RepairWorkflow
        planning = RepairWorkflow(SimpleNamespace(controller=c)).planning(root)
        self.assertEqual(planning['remaining_lifetime_slots'], 1)
        self.assertEqual(planning['suggested_review_slots'], 0)
        self.assertEqual(planning['suggested_new_worker_slots'], 0)

    async def test_incomplete_fixed_population_cannot_claim_completion(self):
        c = self.controller(Task('Work', features=Features(mode='fixed'), fixed_subtasks=('A', 'B'),
            organization=OrganizationV2(population='fixed', workers=2)))
        root = c._new_agent('Lead', role='lead'); c.root_id = root.id
        a = c._new_agent('A', root)
        a.status, a.turns_used = 'completed', 1
        with self.assertRaisesRegex(PolicyDenied, 'population incomplete'):
            c.admission.completion_check()
        b = c._new_agent('B', root)
        for status, turns in [('cancelled', 1), ('completed', 0)]:
            b.status, b.turns_used = status, turns
            with self.assertRaisesRegex(PolicyDenied, 'population incomplete'):
                c._completion_preflight(root, [], [])
        b.status, b.turns_used = 'completed', 1
        c.admission.completion_check()

    async def test_queued_cancellation_costs_no_model_turn_and_does_not_leak(self):
        c = self.controller(solo())
        holder = SimpleNamespace(id='holder', role='worker')
        await c.admission.acquire(holder)
        root = c._new_agent('Lead', role='lead'); c.root_id = root.id
        await asyncio.sleep(0)
        self.assertIn(root.id, c.admission.waiting)
        c._pause_requested = True
        c.runners[root.id].cancel()
        await asyncio.gather(c.runners[root.id], return_exceptions=True)
        self.assertEqual(root.turns_used, 0)
        self.assertEqual(c.ledger.totals(root.id)['external_cost'], 0)
        self.assertFalse(c.admission.waiting)
        c.admission.release(holder)
        await asyncio.wait_for(c.admission.acquire(holder), .5)
        c.admission.release(holder)
        self.assertFalse(c.admission.active)

    async def test_verifier_does_not_consume_solver_permit(self):
        c = self.controller(Task('Work', organization=OrganizationV2(max_active_solvers=1)))
        solver = SimpleNamespace(id='solver', role='worker')
        verifier = SimpleNamespace(id='reviewer', role='verifier')
        async with c.admission.turn(solver):
            await asyncio.wait_for(c.admission.acquire(verifier), .5)
            self.assertEqual(c.admission.active, {'solver'})
        self.assertFalse(c.admission.active)

    async def test_budget_reservation_wait_releases_solver_capacity(self):
        c = self.controller(replace(solo(), budget=Budget(max_external_cost=.02)))
        root = c._new_agent('Lead', role='lead'); c.root_id = root.id
        c.runners[root.id].cancel()
        await asyncio.gather(c.runners[root.id], return_exceptions=True)
        occupied = c.ledger.reserve(root.id, cost=.019)
        await c.admission.acquire(root)
        waiting = asyncio.create_task(c._prepare_model_call(root, None, []))
        await asyncio.sleep(.01)
        self.assertNotIn(root.id, c.admission.active)
        other = SimpleNamespace(id='other', role='worker')
        await asyncio.wait_for(c.admission.acquire(other), .5)
        c._settle(occupied, 0, .001)
        c.admission.release(other)
        _, _, reservation = await asyncio.wait_for(waiting, .5)
        self.assertIn(root.id, c.admission.active)
        c._settle(reservation, 0, 0)
        c.admission.release(root)
        self.assertEqual(root.turns_used, 0)

    async def test_pause_during_tool_resumes_without_replay_or_stale_permits(self):
        ready = asyncio.Event()
        calls = []
        async def read():
            calls.append('once'); ready.set()
            await asyncio.Future()
        registry = Registry([Tool('read_file', 'Explicit confined read test double', read)])
        actions = [('call_tool', {'name': 'read_file', 'arguments': {}}), ('report_blocker', {'reason': 'Done'})]
        task = solo()
        c = self.controller(task, SequenceProvider(actions), registry)
        running = asyncio.create_task(c.run())
        await asyncio.wait_for(ready.wait(), 1)
        c.request_pause()
        result = await asyncio.wait_for(running, 1)
        self.assertEqual(result.status, 'paused')
        self.assertFalse(c.admission.active)
        state = load_checkpoint(self.store, c.id)
        resumed = self.controller(task_from_dict(state['task']), SequenceProvider(actions), registry)
        restore_controller(resumed, state, task.budget)
        result = await asyncio.wait_for(resumed.run(), 1)
        self.assertEqual(result.status, 'blocked')
        self.assertEqual(calls, ['once'])
        self.assertEqual(result.cost['tool_calls'], 1)
        self.assertEqual(result.cost['uncertain_calls'], 0)
        self.assertFalse(resumed.admission.active)
        self.assertTrue(self.store.verify_integrity())

    async def test_provider_failure_releases_permit_and_preserves_accounting(self):
        class Broken(IdleProvider):
            async def next(self, context, limit):
                raise ProviderError('Controlled failure', usage=Usage(2, 2, .004))
        c = self.controller(solo(), Broken())
        result = await c.run()
        self.assertEqual(result.status, 'failed')
        self.assertAlmostEqual(result.cost['external_cost'], .004)
        self.assertFalse(c.admission.active)

    async def test_malformed_retry_reacquires_permit_without_duplicate_action(self):
        class Recovering(IdleProvider):
            async def next(self, context, limit):
                if context['agent']['step'] == 0:
                    raise ProviderError('Controlled malformed response', usage=Usage(2, 2, .004), retryable=True)
                return Decision('report_blocker', {'reason': 'Recovered once'}, Usage(2, 2, .003))
        c = self.controller(solo(), Recovering())
        result = await c.run()
        self.assertEqual(result.status, 'blocked')
        self.assertAlmostEqual(result.cost['external_cost'], .007)
        events = self.store.events(c.id)
        self.assertEqual(sum(e['event_type'] == 'SOLVER_SLOT_ACQUIRED' for e in events), 2)
        self.assertEqual(sum(e['event_type'] == 'ACTION_REQUESTED' for e in events), 1)
        self.assertFalse(c.admission.active)

    async def test_restore_rejects_over_capacity_roster(self):
        c = self.controller(solo())
        with self.assertRaisesRegex(ValueError, 'role capacity'):
            c.admission.check_roster([SimpleNamespace(role='lead'), SimpleNamespace(role='worker')])
