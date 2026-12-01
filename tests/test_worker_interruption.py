from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from aawf.gui import Dashboard


CHILD = """
import asyncio, os, sys, time
from aawf import Decision, Usage
from aawf.gui import Dashboard
from aawf.tools import Registry
import json
pending = asyncio.Event()
invoke = Registry.invoke
async def crash(self, name, arguments):
    result = await invoke(self, name, arguments)
    if name == 'edit_file': os._exit(77)
    return result
Registry.invoke = crash
class Team:
    def estimate(self, *args): return Usage(10, 12, .023)
    async def next(self, context, limit):
        who = context['agent']['display_name']
        if who == 'Worker 2':
            pending.set()
            await asyncio.Event().wait()
        if who == 'Worker 1':
            await asyncio.wait_for(pending.wait(),5)
            return Decision('call_tool',{'name':'edit_file','arguments':{'path':'notes.py',
                'old_text':'value = 1','new_text':'value = 1 + 1'}},Usage(1,2,.001))
        return Decision('wait', {}, Usage(1,2,.001))
d=Dashboard(sys.argv[1],settings_loader=lambda:{},live_factory=lambda **_:Team(),
    sandbox_probe=lambda **_:dict(ready=True,image_id='sha256:'+'a'*64))
run=d.start(json.loads(sys.argv[2]))
d.runs[run].future.result(timeout=15)
"""


class WorkerInterruptionTests(unittest.TestCase):
    def test_edit_is_observed_once_and_peer_reservation_survives(self):
        request = dict(objective='Inspect and edit',request_id='worker-interruption',mode='fixed',
                       python_sandbox=True, fixed_subtasks=['Edit notes','Inspect evidence'],
                       fixed_file_assignments=[['notes.py'],[]],project_files={'notes.py':'value = 1\n'})
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([sys.executable,'-c',CHILD,folder,json.dumps(request)],timeout=25)
            self.assertEqual(result.returncode,77)
            directory, = Path(folder).glob('gui_*')
            source = directory/'files'/'notes.py'
            timestamp = source.stat().st_mtime_ns
            for _ in range(2):
                with closing(Dashboard(folder, settings_loader=lambda:self.fail('unexpected provider access'))) as dashboard:
                    self.assertEqual(dashboard.start(request), directory.name)
                    snap = dashboard.snapshot(directory.name, full_events=True)
                    self.assertEqual(source.read_bytes(), b'value = 1 + 1\n')
                    self.assertEqual(source.stat().st_mtime_ns, timestamp)
                    self.assertTrue(snap['integrity'])
                    self.assertEqual(snap['state'],'interrupted')
                    self.assertFalse(snap['can_resume'])
                    self.assertEqual(snap['metrics']['tool_calls'],1)
                    self.assertEqual(snap['metrics']['requests_in_flight'],1)
                    self.assertEqual(snap['metrics']['reserved_tokens'],22)
                    self.assertAlmostEqual(snap['metrics']['reserved_cost'],.023)
                    observed, = [e for e in snap['events'] if e['event_type']=='FILE_EFFECT_OBSERVED']
                    self.assertEqual(observed['payload']['outcome'],'expected_bytes_present')
                    names = {a['display_name']:a['id'] for a in snap['agents']}
                    self.assertEqual(observed['agent_id'],names['Worker 1'])
                    request_row, = snap['pending_requests']
                    self.assertEqual(request_row['agent_id'], names['Worker 2'])
                    self.assertIn('Worker 2', snap['continuation_guidance'])
                    self.assertEqual(request_row['reserved_tokens'],22)
                    calls = [e['event_type'] for e in snap['events'] if e['agent_id']==names['Worker 2'] and e['event_type'].startswith('MODEL_')]
                    self.assertEqual(calls,['MODEL_REQUESTED'])
