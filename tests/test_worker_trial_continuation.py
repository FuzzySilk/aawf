import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aawf import Decision, Usage
from aawf.budgets import BudgetExceeded
from aawf.providers import ProviderError
from aawf.store import Store
from examples import continue_worker_trial as continuation
from examples import live_worker_recovery as trial
from tests.test_complementary_evidence import ExchangeControl
from tests.validation_fixtures import inspection_checks


class Interrupted(ExchangeControl):
    failed = False

    def estimate(self, context, limit):
        if self.failed: raise BudgetExceeded('Save after uncertain transport')
        return super().estimate(context, limit)

    async def next(self, context, limit):
        if context['agent']['role'] == 'verifier' and context['agent']['step'] == 1:
            self.failed = True
            raise ProviderError('Transport failure', code='transport')
        return await super().next(context, limit)


class Finish(ExchangeControl):
    def __init__(self, fail=False):
        super().__init__(); self.fail = fail; self.seen = []

    async def next(self, context, limit):
        self.seen.append((context['agent']['id'], context['agent']['role']))
        assert context['agent']['role'] != 'worker'
        if context['agent']['role'] == 'verifier':
            if self.fail: raise ProviderError('Transport failure', code='transport')
            last = context['last_result']
            if last.get('continuation'): last = last['previous_result']
            refs = [last['id']]
            return Decision('verification_report', {'verdict': 'passed', 'findings': ['Independent inspection retained'],
                'evidence': refs, 'criterion_checks': inspection_checks(context['validation_requirements'], refs)}, Usage(1, 1, .001))
        return await super().next(context, limit)


class ContinuationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.path = Path(self.tmp.name) / 'trial'
        self.quiet = contextlib.redirect_stdout(io.StringIO()); self.quiet.__enter__()
        self.before = await asyncio.wait_for(trial.run(SimpleNamespace(live=True, profile='complementary',
            max_cost=1, max_live_calls=35, output=self.path), Interrupted()), 30)
        self.assertEqual(self.before['uncertain_calls'], 1)
        self.args = SimpleNamespace(directory=self.path, live=True, max_cost=1.5, request_timeout=90, max_live_calls=8)

    async def asyncTearDown(self):
        self.quiet.__exit__(None, None, None); self.tmp.cleanup()

    def events(self):
        s = Store.readonly(self.path / 'trace.sqlite')
        try:
            task_id = json.loads((self.path / 'result.json').read_text())['task_id']
            return s.events(task_id)
        finally: s.close()

    async def test_resume_same_reviewer_without_workers_or_duplicate_draft(self):
        old = self.events(); state, _, _, facts = continuation.prepare(self.path, 1.5, 90)
        provider = Finish()
        result = await asyncio.wait_for(continuation.run(self.args, provider), 30)
        self.assertTrue(result['final_accepted'] and result['audit_intact'] and result['cost_reconciled'])
        self.assertEqual(result['uncertain_calls'], 1)
        self.assertEqual(result['model_requests_by_role']['worker'], self.before['model_requests_by_role']['worker'])
        new = self.events(); self.assertEqual(new[:len(old)], old)
        delta = new[len(old):]
        self.assertFalse(any(e['event_type'] == 'AGENT_SPAWNED' for e in delta))
        self.assertFalse(any(e['event_type'] == 'ARTIFACT_CREATED' for e in delta))
        self.assertEqual({id_ for id_, role in provider.seen if role == 'verifier'}, {facts['reviewer_id']})
        self.assertAlmostEqual(result['accounted_cost_usd'], self.before['accounted_cost_usd'] +
                               result['finalization']['session_cost_usd'])
        self.assertTrue((self.path / 'continuations/0001/before/assessment.json').exists())
        self.assertFalse((self.path / 'live_worker_continuation.lock').exists())
        with self.assertRaisesRegex(ValueError, 'already completed'): continuation.prepare(self.path)

    async def test_preflight_readonly_and_lock_not_stolen(self):
        # SQLite may create transient WAL coordination sidecars even in mode=ro.
        def snapshot():
            return {p.name: p.read_bytes() for p in self.path.iterdir()
                    if p.is_file() and p.suffix in ('.sqlite', '.json', '.md', '.html')}
        original = snapshot()
        self.args.live = False
        with patch.object(continuation, 'openai_settings', side_effect=AssertionError('credentials')):
            facts = await continuation.run(self.args)
        self.assertEqual(facts['api_calls'], 0); self.assertEqual(facts['request_timeout_seconds'], 90)
        self.assertEqual(original, snapshot())
        lock = self.path / 'live_worker_continuation.lock'; lock.write_text('another session')
        self.args.live = True
        with self.assertRaises(FileExistsError): await continuation.run(self.args, Finish())
        self.assertEqual(lock.read_text(), 'another session')

    async def test_failed_transport_stays_charged_and_shared_call_limit_holds(self):
        self.args.max_live_calls = 2
        result = await asyncio.wait_for(continuation.run(self.args, Finish(fail=True)), 30)
        self.assertFalse(result['final_accepted'])
        self.assertEqual(result['uncertain_calls'], 2)
        self.assertTrue(result['cost_reconciled'] and result['audit_intact'])
        self.assertLessEqual(sum(result['finalization']['session_calls_by_role'].values()), 2)
        self.assertGreaterEqual(result['finalization']['session_cost_usd'], .01)
        self.assertEqual(continuation.prepare(self.path, 1.5)[3]['previous_timeout_seconds'], 90)

    async def test_reject_changed_contract_unclean_trace_and_reduced_budget(self):
        with self.assertRaisesRegex(ValueError, 'cannot be reduced'): continuation.prepare(self.path, .5)
        manifest = self.path / 'experiment.json'; original = manifest.read_text()
        data = json.loads(original); data['contract']['name'] = 'changed'; manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'contract'): continuation.prepare(self.path)
        manifest.write_text(original)
        s = Store(self.path / 'trace.sqlite')
        task_id = json.loads((self.path / 'result.json').read_text())['task_id']
        s.event(task_id, 'UNCLEAN_TEST', {}); s.close()
        with self.assertRaisesRegex(ValueError, 'stop cleanly'): continuation.prepare(self.path)

    async def test_call_guard_refuses_workers_and_racing_last_slot(self):
        provider = Finish(); router = continuation.FinalizationProvider(provider, 1)
        with self.assertRaises(BudgetExceeded): router.estimate({'agent': {'role': 'worker'}}, 100)
        router.calls['lead'] = 1
        d = await router.next({'agent': {'role': 'verifier'}}, 100)
        self.assertEqual(d.usage.cost, 0); self.assertEqual(provider.seen, [])
