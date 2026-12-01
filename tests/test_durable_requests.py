import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from aawf.gui import Dashboard
from aawf.request_journal import RequestConflict


class RestartTests(unittest.TestCase):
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
