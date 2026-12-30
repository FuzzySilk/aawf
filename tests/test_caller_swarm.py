import secrets
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from aawf import Budget
from aawf.caller_host import CallerDashboard, CallerGrant, caller_server
from aawf.gui import Dashboard, validate_request
from aawf.local_client import LocalClient
from tests.test_gui import SETTINGS, WaitingProvider


class CallerSwarmTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.models = dict(first=dict(provider='anthropic', model='claude-test', input_price=3, output_price=15),
                           second=dict(provider='xai', model='grok-test', input_price=5, output_price=25),
                           third=dict(provider='openai', model='gpt-test', input_price=2, output_price=10))
        self.grant = CallerGrant(Budget(max_agents=6), allow_swarm=True, worker_catalog=self.models,
                                 role_catalog={'lead': {'strong': dict(model='lead-test', input_price=4, output_price=9)},
                                               'verifier': {'review': dict(model='review-test', input_price=3, output_price=8)}})
        self.task = dict(objective='Compare warehouse records', request_id='caller-swarm-001',
                         preset='collaborative_swarm', team=dict(approaches=['Wire','Calibration','Alarm']),
                         swarm_exchange='autonomous', swarm_completion='accounted',
                         evidence_packets=['wire record','calibration record','alarm record'],
                         relay_evidence=True, review_packets=True,
                         role_models={'lead':'strong', 'verifier':'review'},
                         worker_models={'1':'first','2':'second','3':'third'})

    def test_host_resolves_routes_and_dashboard_validates(self):
        dashboard = CallerDashboard(self.folder.name, self.grant)
        self.addCleanup(dashboard.close)
        self.models['first']['input_price'] = 0
        with patch.object(Dashboard, 'start', side_effect=validate_request):
            task = dashboard.start(self.task)[2]
            self.assertEqual(task.context['role_models']['lead']['model'], 'lead-test')
            self.assertEqual(task.context['role_models']['verifier']['model'], 'review-test')
            self.assertEqual(task.context['worker_models']['1']['input_price'], 3)
            self.assertEqual(task.context['worker_models']['2']['provider'], 'xai')
            self.assertEqual(task.context['worker_models']['3']['provider'], 'openai')
            self.assertEqual(task.context['swarm_completion'], 'accounted')
            self.assertTrue(task.context['artifact_only'] and task.require_verification)
            self.assertTrue(task.context['review_packets'] and task.context['relay_evidence'])
            scheduled = dashboard.start(dict(self.task, swarm_completion='strict', swarm_exchange='scheduled',
                                             relay_evidence=False, review_packets=False))[2]
            self.assertEqual(scheduled.context['swarm_exchange'], 'scheduled')
            for changes in [dict(worker_models={'1':'unknown'}), dict(worker_models={'4':'first'}),
                            dict(worker_models={'1':self.models['second']}), dict(role_models={'lead':'review'}),
                            dict(artifact_only=False), dict(preset='solo'), dict(preset='flexible'),
                            dict(swarm_exchange='scheduled'), dict(python_sandbox=True),
                            dict(budget={'max_agents':7}), dict(budget={'max_agents':5})]:
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    dashboard.start(dict(self.task, **changes))

    def test_no_implicit_grant_or_revoked_routes(self):
        dashboard = CallerDashboard(self.folder.name, CallerGrant(Budget()))
        self.addCleanup(dashboard.close)
        with self.assertRaises(ValueError):
            dashboard.start(self.task)
        saved = dict(task_context=dict(artifact_only=True, worker_models=self.grant.resolve_workers({'1':'first'})),
                     budget={})
        with patch.object(dashboard, 'snapshot', return_value=saved):
            with self.assertRaisesRegex(ValueError, 'no longer granted'):
                dashboard.resume('example', {'request_id':'resume-001'})
        with self.assertRaises(ValueError):
            CallerGrant(Budget(), allow_swarm=True, worker_catalog={'key':dict(self.models['first'], api_key='no')})

    def test_role_revocation_and_repricing(self):
        dashboard = CallerDashboard(self.folder.name, self.grant, settings_loader=lambda: SETTINGS)
        self.addCleanup(dashboard.close)
        changed = dict(self.grant.role_catalog['lead']['strong'], input_price=1)
        saved = dict(task_context=dict(artifact_only=True, role_models={'lead':changed}), budget={})
        with patch.object(dashboard, 'snapshot', return_value=saved):
            with self.assertRaisesRegex(ValueError, 'role model is no longer granted'):
                dashboard.resume('example', {'request_id':'resume-002'})

    def test_http_swarm_submission_retry_and_pause(self):
        token = secrets.token_urlsafe(32)
        def simulated_backends(routes, *_):
            return {number: WaitingProvider() for number in routes}

        with patch('aawf.gui.worker_models.backends', side_effect=simulated_backends) as backends, caller_server(
                           self.folder.name, 'caller', token, self.grant,
                           settings_loader=lambda: SETTINGS, live_factory=lambda **_: WaitingProvider()) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval':.02})
            thread.start()
            try:
                client = LocalClient(server.server_port, token)
                task = self.task
                run = client.submit(task)
                self.assertEqual(client.submit(task), run)
                with self.assertRaises(ValueError):
                    client.submit(dict(task, worker_models={}))
                for _ in range(100):
                    if client.status(run)['status'] == 'running':
                        break
                    time.sleep(.02)
                client.control(run, 'pause', 'pause-swarm')
                for _ in range(100):
                    if client.status(run)['status'] == 'paused':
                        break
                    time.sleep(.02)
                self.assertEqual(client.status(run)['status'], 'paused')
                client.control(run, 'resume', 'resume-swarm')
                for _ in range(100):
                    if client.status(run)['status'] == 'running':
                        break
                    time.sleep(.02)
                self.assertEqual(client.status(run)['status'], 'running')
                client.control(run, 'cancel', 'cancel-swarm')
                self.assertEqual(backends.call_count, 2)
                for call in backends.call_args_list:
                    self.assertEqual(call.args[0], self.grant.resolve_workers(task['worker_models']))
            finally:
                server.shutdown()
                thread.join()
