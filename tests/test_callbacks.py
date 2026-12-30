import json
import queue
from contextlib import closing
import threading
import time
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from aawf.callbacks import load_target, verify_callback, _outcome
from aawf.store import Store
from aawf.service import load
from examples.callback_receiver import Receiver, accept
from tests.test_service import ServiceFixture


class CallbackTests(ServiceFixture):
    def configure(self, live=False, failures=0):
        self.command('--init', '--port', str(self.port), *(['--live'] if live else []))
        self.events = queue.Queue()
        self.failures = failures

        class Handler(Receiver):
            def send_response(handler, code, *args):
                if code == 204 and self.failures:
                    self.failures -= 1
                    code = 503
                super().send_response(code, *args)

        self.inbox = self.root / 'inbox.sqlite'
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.addCleanup(server.server_close)
        self.args[0] = 'callbacks'
        self.command('--init', '--port', str(server.server_port))
        self.args[0] = 'serve'
        server.key = self.key = (self.root / 'callback.key').read_bytes().strip()
        server.inbox = self.inbox

        def capture(inbox, key, body, headers):
            result = accept(inbox, key, body, headers)
            self.events.put((body, headers, result))
            return result

        mock = patch('examples.callback_receiver.accept', capture)
        mock.start()
        self.addCleanup(mock.stop)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

    def stats(self):
        self.args[0] = 'callbacks'
        try:
            return json.loads(self.command())
        finally:
            self.args[0] = 'serve'

    def test_lost_ack_and_duplicate_submission(self):
        self.configure(failures=1)
        client = self.start()
        run = client.demo(request_id='demo-callback-one')
        self.assertTrue(run.wait(10, poll=.05).verified)
        body, headers, event = self.events.get(timeout=6)
        self.assertEqual(event['run_id'], run.run_id)
        self.assertEqual(event['event_type'], 'run.completed')
        self.assertTrue(event['verified'])
        self.assertEqual(event['usage']['external_cost'], 0)
        self.assertNotIn('Authorization', headers)
        self.assertNotIn(self.key, body)
        self.assertNotIn((self.root / 'caller.key').read_bytes().strip(), body)
        self.assertEqual(client.demo(request_id=run.request_id).run_id, run.run_id)
        retry, _, duplicate = self.events.get(timeout=6)
        self.assertEqual(retry, body)
        self.assertIsNone(duplicate)
        self.stop()
        self.assertEqual(self.stats()['delivered'], 1)
        for bad_key, bad_body in [(b'incorrect', body), (self.key, body + b' ')]:
            with self.assertRaises(ValueError):
                verify_callback(bad_key, bad_body, headers)
        with patch('aawf.callbacks.time.time', return_value=time.time() + 310):
            with self.assertRaises(ValueError):
                verify_callback(self.key, body, headers)

    def test_pause_on_shutdown_then_resume(self):
        self.configure(live=True)
        client = self.start(live=True)
        run = client.submit('private application goal', request_id='pause-for-callback')
        deadline = time.monotonic() + 10
        while run.status()['usage'].get('requests_in_flight') != 1:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.05)
        self.stop()
        client = self.start(live=True)
        saved = client.attach(run.run_id)
        saved.resume()
        self.assertEqual(saved.wait(10, poll=.05).status, 'blocked')
        events = [self.events.get(timeout=6)[2] for _ in range(2)]
        self.assertEqual({e['run_id'] for e in events}, {run.run_id})
        self.assertEqual(len({e['event_id'] for e in events}), 2)
        self.assertEqual(len({e['result_event_id'] for e in events}), 2)
        by_status = {e['status']: e for e in events}
        self.assertFalse(by_status['paused']['budget_pause'])
        self.assertEqual(by_status['paused']['usage']['uncertain_calls'], 1)
        self.assertEqual(by_status['blocked']['usage']['total_tokens'], 12)
        self.assertNotIn('private application goal', json.dumps(events))
        self.stop()

    def test_failure_exhaustion_survives_restart(self):
        self.configure(live=True, failures=10)
        path = self.root / 'callbacks.json'
        path.write_text(json.dumps(dict(json.loads(path.read_text()), max_attempts=2)))
        client = self.start(live=True)
        run = client.submit('Simulate provider failure', request_id='fixture-failure')
        self.assertEqual(run.wait(10, poll=.05).status, 'failed')
        body, _, event = self.events.get(timeout=6)
        self.assertEqual(event['status'], 'failed')
        self.assertNotIn(b'Fixture failure', body)
        self.stop()
        self.start(live=True)
        self.assertEqual(self.events.get(timeout=6)[0], body)
        self.assertEqual(self.stats()['exhausted'], 1)
        self.stop()
        self.assertTrue(self.events.empty())

    def test_unstarted_receipt_can_finish_after_restart(self):
        import hashlib
        from aawf.caller_host import CallerDashboard
        from aawf.callbacks import Outbox
        from aawf.gui import Dashboard

        self.configure()
        root, token, port, mode, grant = load(self.root)
        key = 'receipt-before-crash'
        target = load_target(root, port, token)
        # Leave a real launch receipt, but never create the run directory.
        directory = root.path('runs/caller_' + hashlib.sha256(mode.encode()).hexdigest())
        with patch.object(Dashboard, '_execute', return_value=None):
            dashboard = CallerDashboard(directory, grant, demo_only=True)
            dashboard.callbacks = Outbox(dashboard, target)
            try:
                run_id = dashboard.start(dict(kind='demo', request_id=key))
            finally:
                dashboard.close()
                dashboard.callbacks.close()
        client = self.start()
        self.assertEqual(self.stats()['waiting'], 1)
        saved = client.demo(request_id=key)
        self.assertEqual(saved.run_id, run_id)
        self.assertTrue(saved.wait(10, poll=.05).verified)
        self.assertEqual(self.events.get(timeout=6)[2]['status'], 'completed')
        self.stop()
        self.assertEqual(self.stats()['delivered'], 1)

    def test_budget_pause_is_scoped_to_current_launch(self):
        with closing(Store(self.root / 'events.sqlite')) as store:
            for reason, expected in [('lead', True), ('worker', False), ('wall time', True)]:
                head = store.db.execute('SELECT hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
                anchor = head[0] if head else '0' * 64
                if reason == 'wall time':
                    store.event('test', 'BUDGET_EXHAUSTED', dict(reason=reason))
                else:
                    store.put('test', 'agent', dict(id='a', role=reason), 'BUDGET_EXHAUSTED')
                store.put('test', 'result', dict(id='test', status='paused', cost={}, verified=False),
                          'TASK_COMPLETED')
                self.assertEqual(_outcome(store.db, anchor, None)['budget_pause'], expected)
                with self.assertRaises(ValueError):
                    _outcome(store.db, 'missing', None)

    def test_changed_receiver_does_not_inherit_events(self):
        self.configure(failures=10)
        client = self.start()
        client.demo().wait(10, poll=.05)
        self.events.get(timeout=6)
        self.stop()
        (self.root / 'callback.key').write_text('X' * 43)
        self.start()
        stats = self.stats()
        self.assertEqual(stats['other_destination'], 1)
        self.assertEqual(stats['pending'], 0)
        self.stop()
        self.assertTrue(self.events.empty())

    def test_config_rejects_overrides_and_reused_key(self):
        self.configure()
        root, token, port, *_ = load(self.root)
        path = self.root / 'callbacks.json'
        data = json.loads(path.read_text())
        for extra in [dict(url='http://example.org'), dict(port=port), dict(max_attempts=7),
                      dict(port=True), dict(enabled='true')]:
            path.write_text(json.dumps(dict(data, **extra)))
            with self.assertRaises(ValueError):
                load_target(root, port, token)
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            load_target(root, port, self.key.decode())
        path.write_text(json.dumps(dict(data, enabled=False)))
        self.assertIsNone(load_target(root, port, token))
