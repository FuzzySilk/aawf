from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from aawf.gui import Dashboard
from aawf.request_journal import RequestConflict


class RestartTests(unittest.TestCase):
    def test_crash_after_model_reservation_never_replays_the_call(self):
        script = """
import os, sys, time
from aawf import Usage
from aawf.gui import Dashboard
class Fixture:
    def estimate(self, context, limit): return Usage(5,5,.01)
    async def next(self, context, limit): os._exit(74)
d = Dashboard(sys.argv[1], settings_loader=lambda:{}, live_factory=lambda **_: Fixture())
d.start({'objective':'A potentially in-flight operation','request_id':'pending-provider'})
time.sleep(10)
"""
        with tempfile.TemporaryDirectory() as directory:
            child = subprocess.run([sys.executable, '-c', script, directory], timeout=20)
            self.assertEqual(child.returncode, 74)
            dashboard = Dashboard(directory, settings_loader=lambda: self.fail('Retry reached the provider'))
            try:
                run = dashboard.start({'request_id':'pending-provider','objective':'A potentially in-flight operation'})
                snapshot = dashboard.snapshot(run)
                self.assertEqual(snapshot['state'], 'interrupted')
                self.assertFalse(snapshot['can_resume'])
                self.assertEqual(snapshot['metrics']['requests_in_flight'], 1)
                self.assertEqual(snapshot['metrics']['reserved_cost'], .01)
                self.assertTrue(snapshot['integrity'])
                self.assertEqual(sum(e['event_type']=='MODEL_REQUESTED' for e in snapshot['events']), 1)
            finally:
                dashboard.close()

    def test_process_death_between_receipt_and_launch(self):
        script = """
import os, sys, time
from aawf.gui import Dashboard
d = Dashboard(sys.argv[1])
async def crash(*args, **kwargs): os._exit(73)
d._execute = crash
d.start({'kind':'demo','request_id':'interrupted-submit'})
time.sleep(10)
"""
        request = {'kind': 'demo', 'request_id': 'interrupted-submit'}
        with tempfile.TemporaryDirectory() as directory:
            child = subprocess.run([sys.executable, '-c', script, directory], timeout=20)
            self.assertEqual(child.returncode, 73)
            dashboard = Dashboard(directory, demo_delay=0)
            try:
                original, = dashboard.runs
                self.assertEqual(dashboard.start(request), original)
                dashboard.runs[original].future.result(10)
                self.assertEqual(dashboard.snapshot(original)['state'], 'completed')
            finally:
                dashboard.close()
            dashboard = Dashboard(directory)
            try:
                self.assertEqual(dashboard.start(request), original)
                self.assertIsNone(dashboard.runs[original].future)
                self.assertEqual(len(dashboard.history()), 1)
                with self.assertRaises(RequestConflict):
                    dashboard.start(dict(request, kind='live', objective='Different payload'))
                self.assertEqual(len(list(Path(directory).glob('gui_*'))), 1)
            finally:
                dashboard.close()
