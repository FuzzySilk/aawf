import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from aawf import AAWF, LocalAPIError
from aawf.service import initialize, load


# Exercise the actual service launcher and HTTP listener with no remote calls.
FIXTURE = """
from aawf.cli import main
from aawf.providers import OpenAIProvider
from examples.local_lifecycle import FixtureProvider
OpenAIProvider.estimate = FixtureProvider.estimate
OpenAIProvider.next = FixtureProvider.next
raise SystemExit(main())
"""


class ServiceFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            self.port = sock.getsockname()[1]
        self.args = ['serve', '--service-dir', str(self.root)]
        self.env = {k:v for k,v in os.environ.items() if not k.startswith(('AAWF_', 'OPENAI_'))}
        self.env.update(OPENAI_API_KEY='fake-key-for-service-test', AAWF_MODEL='fixture',
                        AAWF_INPUT_PRICE='1', AAWF_OUTPUT_PRICE='2')
        self.settings = self.root / 'empty.env'
        self.settings.touch()
        self.process = None
        self.addCleanup(self.cleanup_service)

    def cleanup_service(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.kill()
            self.process.communicate(timeout=10)

    def command(self, *flags, code=0):
        result = subprocess.run([sys.executable, '-m', 'aawf', *self.args, *flags],
                                env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn('fake-key-for-service-test', result.stdout + result.stderr)
        return result.stdout

    def start(self, live=False):
        token = (self.root / 'caller.key').read_text().strip()
        client = AAWF(token, self.port, request_timeout=2)
        self.process = subprocess.Popen(
            [sys.executable, *(['-c', FIXTURE] if live else ['-m', 'aawf']),
             *self.args, '--env-file', str(self.settings)], env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.fail(self.process.communicate()[0])
            try:
                if client.health()['ready']:
                    return client
            except OSError:
                time.sleep(.05)
        self.fail('Service failed to start')

    def stop(self):
        self.command('--stop')
        output = self.process.communicate(timeout=25)[0]
        self.assertEqual(self.process.returncode, 0, output)
        self.assertIn('Service stopped', output)
        self.assertNotIn(self.env['OPENAI_API_KEY'], output)
        self.assertNotIn((self.root / 'caller.key').read_text().strip(), output)
        self.process = None


class ServiceTests(ServiceFixture):
    def test_real_cli_demo_health_and_restart(self):
        self.command('--init', '--port', str(self.port))
        original = (self.root / 'caller.key').read_bytes()
        self.command('--init', code=2)
        self.assertEqual((self.root / 'caller.key').read_bytes(), original)
        client = self.start()
        info = json.loads(self.command('--check'))
        self.assertEqual((info['mode'], info['ready'], info['busy']), ('demo', True, False))
        with self.assertRaises(LocalAPIError) as failure:
            AAWF('wrong', self.port).health()
        self.assertEqual(failure.exception.status, 403)
        self.command(code=2)  # duplicate service in this directory
        for path in ('/', '/api/config', '/api/history'):
            conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
            try:
                conn.request('GET', path, headers={'X-AAWF-Token': original.decode().strip()})
                self.assertEqual(conn.getresponse().status, 404)
            finally:
                conn.close()
        with self.assertRaises(LocalAPIError):
            client.submit('Do not call a provider')
        run = client.demo(request_id='service-test-demo')
        result = run.wait(15, poll=.05)
        self.assertTrue(result.verified)
        self.assertEqual(result.cost, 0)
        self.stop()
        client = self.start()
        self.assertNotEqual(client.health()['instance'], info['instance'])
        self.assertEqual(client.demo(request_id=run.request_id).run_id, run.run_id)
        self.assertEqual(client.attach(run.run_id).result(), result)
        self.stop()

    def test_shutdown_pauses_and_preserves_usage(self):
        self.command('--init', '--port', str(self.port), '--live')
        client = self.start(live=True)
        with self.assertRaises(LocalAPIError):
            client.demo()
        run = client.submit('Wait for a decision', request_id='work-before-shutdown')
        deadline = time.monotonic() + 10
        while run.status()['usage'].get('requests_in_flight') != 1:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.03)
        self.assertTrue(client.health()['busy'])
        self.stop()
        client = self.start(live=True)
        saved = client.attach(run.run_id)
        result = saved.result()
        self.assertEqual(result.status, 'paused')
        self.assertEqual(result.usage['uncertain_calls'], 1)
        with self.assertRaises(LocalAPIError):
            client.submit('Exceeds lifetime allowance')
        saved.resume()
        result = saved.wait(10, poll=.05)
        self.assertEqual(result.status, 'blocked')
        self.assertEqual(result.usage['total_tokens'], 12)
        self.stop()

    def test_live_preflight_requires_provider_settings(self):
        self.command('--init', '--live', '--port', str(self.port))
        self.env.pop('OPENAI_API_KEY')
        self.command('--env-file', str(self.settings), code=2)

    def test_invalid_settings_are_rejected(self):
        initialize(self.root, self.port, True)
        config = self.root / 'service.json'
        original = json.loads(config.read_text())
        for replacement in [dict(port=0), dict(port=True), dict(mode='invalid'), dict(host='0.0.0.0'),
                            dict(grant={}), dict(grant=dict(original['grant'], allow_python=True))]:
            config.write_text(json.dumps(dict(original, **replacement)))
            with self.assertRaises(ValueError):
                load(self.root)
        config.write_text('{"mode":"live","mode":"demo"}')
        with self.assertRaises(ValueError):
            load(self.root)
