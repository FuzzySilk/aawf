import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from aawf.cli import main
from aawf.gui import ACTIVE, Dashboard, validate_request
from aawf.providers import Decision, Usage
from aawf.role_models import RoleProvider, model_routes
from tests.test_runtime import ReviewReservationProvider


class Verifier(ReviewReservationProvider):
    def estimate(self, context, limit):
        assert context['agent']['role'] == 'verifier'
        return Usage(2, 3, .03)

    async def next(self, context, limit):
        decision = await super().next(context, limit)
        return Decision(decision.action, decision.arguments, Usage(2, 3, .03))


class FailureAccountingTests(unittest.IsolatedAsyncioTestCase):
    async def test_uncertain_verifier_uses_its_own_reservation(self):
        from aawf import Controller
        from aawf.providers import ProviderError
        from aawf.run_manifest import run_manifest
        from aawf.store import Store
        class UnavailableVerifier(Verifier):
            async def next(self, context, limit):
                raise ProviderError('Fixture connection interrupted')
        task = validate_request({'objective':'Inspect', 'request_id':'role-usage-failure', 'preset':'flexible',
                                 'team':{'delegation':'disabled'}})[2]
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / 'trace.sqlite')
            try:
                router = RoleProvider(ReviewReservationProvider(), {'verifier':UnavailableVerifier()})
                c = Controller(task, router, store)
                result = await c.run()
                session = run_manifest({'integrity':store.verify_integrity(), 'events':store.events(c.id)})['sessions'][0]
                rows = session['model_usage_by_role']
                self.assertEqual(rows['verifier'], {'calls':1,'tokens':5,'cost':.03,'uncertain_calls':1})
                self.assertFalse(result.verified)
                self.assertAlmostEqual(rows['lead']['cost'] + rows['verifier']['cost'], result.cost['model_cost'])
            finally:
                store.close()


class RoleModelTests(unittest.TestCase):
    def test_gui_continuation_keeps_models_efforts_and_prices_after_env_change(self):
        base = {'model':'lead-a', 'input_price':2, 'output_price':8, 'api_key':'private-fixture',
                'reasoning_effort':'medium'}
        created = []
        called = []
        def factory(**config):
            created.append(config.copy())
            class Backend(ReviewReservationProvider):
                async def next(self, context, limit):
                    called.append((context['agent']['role'], config['model']))
                    return Decision('report_blocker', {'reason':'Stop at checkpoint'}, Usage(1,1,.002))
            return Backend()
        with tempfile.TemporaryDirectory() as tmp:
            dashboard = Dashboard(Path(tmp), settings_loader=lambda: base.copy(), live_factory=factory)
            try:
                id_ = dashboard.start({'objective':'Collect evidence','request_id':'pinned-route-start',
                    'preset':'flexible', 'team':{'delegation':'disabled','review':'optional'},
                    'role_models':{'verifier':{'model':'review-b','input_price':4,'output_price':10}}})
                def settled():
                    end = time.monotonic() + 8
                    while time.monotonic() < end:
                        snapshot = dashboard.snapshot(id_)
                        if snapshot['state'] not in ACTIVE:
                            return snapshot
                        time.sleep(.02)
                    self.fail('Run did not settle')
                first = settled()
                self.assertEqual(first['state'], 'blocked')
                first_configs = created.copy()
                self.assertIsNone(created[-1]['reasoning_effort'])
                base.update(model='different', input_price=10, output_price=20, reasoning_effort='low')
                dashboard.resume(id_, {'request_id':'pinned-route-resume'})
                second = settled()
                self.assertEqual(second['state'], 'blocked')
                self.assertCountEqual(created[len(first_configs):], first_configs)
                self.assertEqual(called, [('lead','lead-a'),('lead','lead-a')])
                self.assertNotIn('private-fixture', json.dumps(dashboard.report_data(id_)))
            finally:
                dashboard.close()

    def test_custom_verifier_prices_and_usage_reconcile_through_cli(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            code = main(['run', 'Inspect a fixture', '--preset', 'flexible', '--delegation', 'disabled',
                         '--artifact-only', '--provider', 'tests.test_runtime:ReviewReservationProvider',
                         '--role-provider', 'verifier', 'tests.test_role_models:Verifier', '--output', tmp])
            self.assertEqual(code, 0)
            result = json.loads((Path(tmp) / 'result.json').read_text())
            self.assertTrue(result['verified'])
            from aawf.store import Store
            from aawf.run_manifest import run_manifest
            store = Store(Path(tmp) / 'trace.sqlite')
            try:
                events = store.events(result['task_id'])
                session = run_manifest({'integrity': store.verify_integrity(), 'events': events})['sessions'][0]
            finally:
                store.close()
            self.assertEqual(session['runtime']['routes']['verifier']['adapter'], 'Verifier')
            by_role = session['model_usage_by_role']
            self.assertEqual(by_role['verifier'], {'calls':2, 'tokens':10, 'cost':.06, 'uncertain_calls':0})
            self.assertAlmostEqual(result['cost']['external_cost'], by_role['lead']['cost'] + .06)
            reviewer = result['verification_summary'][0]['author']
            estimates = [e['payload']['reserved_cost'] for e in events if e['event_type'] == 'MODEL_REQUESTED' and e['agent_id'] == reviewer]
            self.assertEqual(estimates, [.03,.03])

    def test_preview_and_dashboard_validate_the_same_priced_model(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), patch('aawf.cli.openai_settings', side_effect=AssertionError):
            self.assertEqual(main(['run','Work','--role-model','worker','sample', '2','8',
                                   '--role-effort','worker','low','--preview']), 0)
        routes = json.loads(stream.getvalue())['task']['context']['role_models']
        task = validate_request({'request_id':'test-role-routes','objective':'Work','role_models':routes})[2]
        self.assertEqual(task.context['role_models'], routes)
        for change in ({'input_price':0}, {'output_price':float('nan')}, {'api_key':'fixture'},
                       {'provider':'a.module:factory'}, {'model':'sk-private'}, {'reasoning_effort':'guess'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                model_routes({'worker': {**routes['worker'], **change}})
