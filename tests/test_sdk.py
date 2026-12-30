import json
from pathlib import Path
import secrets
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

from aawf import AAWF, Budget, LocalAPIError, RunResult, UnsettledRun
from aawf.caller_host import CallerGrant
from aawf.gui import Dashboard, make_server
from aawf.sandbox import source_snapshot
from examples.local_lifecycle import FixtureProvider


class SDKTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dashboard = Dashboard(self.root, settings_loader=lambda: {},
                                   live_factory=lambda **_: FixtureProvider(), demo_delay=0)
        self.addCleanup(self.dashboard.close)
        self.token = secrets.token_urlsafe(32)
        server = make_server(self.dashboard, 0, caller_token=self.token)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .02})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.client = AAWF(self.token, server.server_port)

    def test_submit_retry_attach_and_exports(self):
        run = self.client.demo(request_id='sdk-demo-001')
        self.assertEqual(self.client.demo(request_id=run.request_id).run_id, run.run_id)
        self.assertNotIn(self.token, repr(run))
        attached = self.client.attach(run.run_id)
        result = attached.wait(10, poll=.02)
        self.assertIsInstance(result, RunResult)
        self.assertEqual(result.status, 'completed')
        self.assertTrue(result.verified)
        self.assertEqual(result.cost, 0)
        self.assertEqual(result, run.result())
        paths = result.export_artifacts(self.root / 'records')
        self.assertEqual([json.loads(p.read_bytes()) for p in paths], list(result.artifacts))
        item = result.artifacts[0]
        single = run.export_artifact(item['id'], self.root / 'one.json')
        self.assertEqual(json.loads(single.read_bytes()), item)
        report = run.export_report(self.root / 'summary.md')
        self.assertIn('Agent contributions', report.read_text(encoding='utf8'))
        with self.assertRaises(FileExistsError):
            run.export_report(single)
        with self.assertRaises(FileExistsError):
            result.export_artifacts(self.root / 'records')
        with self.assertRaises(LocalAPIError) as error:
            run.export_project(self.root / 'unavailable.zip')
        self.assertEqual(error.exception.status, 409)
        self.assertFalse((self.root / 'unavailable.zip').exists())

    def test_timeout_pause_resume_and_cancel(self):
        for action in ('pause', 'cancel'):
            run = self.client.submit('Wait for a decision')
            deadline = time.monotonic() + 8
            while run.status()['usage'].get('requests_in_flight') != 1:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.02)
            with self.assertRaises(TimeoutError):
                run.wait(0)
            with self.assertRaises(UnsettledRun):
                run.result()
            self.assertEqual(run.status()['status'], 'running')
            if action == 'pause':
                run.pause()
                self.assertEqual(run.wait(8, poll=.03).status, 'paused')
                run.resume(budget={'max_steps_per_agent':65})
                outcome = run.wait(8, poll=.03)
                self.assertEqual(outcome.status, 'blocked')
                self.assertTrue(outcome.open_questions)
            else:
                run.cancel()
                outcome = run.wait(8, poll=.03)
                self.assertEqual(outcome.status, 'cancelled')
            self.assertFalse(outcome.verified)
            self.assertEqual(outcome.usage['uncertain_calls'], 1)

    def test_failed_and_interrupted_are_distinct(self):
        outcome = self.client.submit('Simulate provider failure').wait(10, poll=.02)
        self.assertEqual(outcome.status, 'failed')
        self.assertTrue(outcome.open_questions)
        handle = self.client.attach(outcome.run_id)
        with patch.object(self.dashboard, 'snapshot', return_value=dict(
                state='interrupted', id=outcome.run_id, task_id=outcome.task_id, metrics={},
                can_resume=False, pending_requests=[], error=None, events=[], integrity=True)):
            with self.assertRaises(UnsettledRun) as exc:
                handle.wait(1)
            self.assertEqual(exc.exception.status, 'interrupted')

    def test_swarm_validation_and_errors(self):
        run = self.client.swarm('Simulate provider failure', ['A', 'B'], completion='accounted')
        run.wait(10, poll=.03)
        context = self.dashboard.snapshot(run.run_id)['task_context']
        self.assertEqual(context['swarm_exchange'], 'autonomous')
        self.assertEqual(context['swarm_completion'], 'accounted')
        with self.assertRaises(LocalAPIError) as exc:
            self.client.swarm('Invalid', ['A','B'], exchange='scheduled', completion='accounted')
        self.assertEqual(exc.exception.status, 400)
        with self.assertRaises(ValueError):
            self.client.attach('../other')
        with self.assertRaises(ValueError):
            run.wait(poll=0)

    def test_verified_zip_rejects_changed_files_and_revoked_grant(self):
        run = self.client.demo()
        result = run.wait(10, poll=.02)
        files = self.root / run.run_id / 'files'
        files.mkdir(exist_ok=True)
        source = files / 'main.py'
        source.write_text('print(42)')
        digest = source_snapshot(files)[2]
        program = dict(type='program', id='artifact_final', content=dict(source_snapshot_sha256=digest))
        record = dict(task_id=result.task_id, status='completed', verified=True, evidence=[program['id']],
                      answer_or_artifact={'artifacts':[program]}, verification_summary=[], cost={},
                      elapsed_time=1, agents_used=2, open_questions=[])
        event = dict(event_type='TASK_COMPLETED', event_id='final', payload=dict(kind='result', record=record))
        snapshot = dict(state='completed', id=result.run_id, task_id=result.task_id,
                        integrity=True, task_context={}, events=[event])
        with patch.object(self.dashboard, 'snapshot', return_value=snapshot):
            path = run.export_project(self.root / 'project.zip')
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(archive.read('main.py'), b'print(42)')
            with patch.object(self.dashboard, 'grant', CallerGrant(Budget()), create=True):
                with self.assertRaises(LocalAPIError):
                    run.export_project(self.root / 'denied.zip')
            for key in ('verified', 'evidence'):
                with patch.dict(record, {key: False if key == 'verified' else []}):
                    with self.assertRaises(LocalAPIError):
                        run.export_project(self.root / 'denied.zip')
            source.write_text('print(99)')
            with self.assertRaises(LocalAPIError):
                run.export_project(self.root / 'denied.zip')
            self.assertFalse((self.root / 'denied.zip').exists())
