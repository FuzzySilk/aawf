from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from aawf import Decision, Usage
from aawf.gui import Dashboard
from aawf.request_journal import RequestJournal
from aawf.store import Store


CRASH = """
import os, sys, time
from pathlib import Path
from aawf import Decision, Usage
from aawf.gui import Dashboard
from aawf.tools import Registry
from aawf.runtime import Controller
case = sys.argv[2]
invoke = Registry.invoke
async def interrupted(self, name, arguments):
    if case in ('completed', 'edit_completed'):
        return await invoke(self, name, arguments)
    if case not in ('before', 'absent', 'edit_before'):
        await invoke(self, name, arguments)
    os._exit(75)
Registry.invoke = interrupted
tool = Controller._tool
async def crash_after_completion(self, agent, name, arguments):
    await tool(self, agent, name, arguments)
    os._exit(75)
Controller._tool = crash_after_completion
class Writer:
    def estimate(self,*args): return Usage(10,10,.01)
    async def next(self,*args):
        if case not in ('missing', 'absent'):
            files, = Path(sys.argv[1]).glob('gui_*/files')
            (files/'notes.txt').write_bytes(b'original')
        if case.startswith('edit'):
            return Decision('call_tool', {'name':'edit_file','arguments':
                {'path':'notes.txt','old_text':'original','new_text':'original!'}}, Usage(4,3,.002))
        return Decision('call_tool', {'name':'write_file','arguments':
            {'path':'notes.txt','content':'hello\\r\\n'}}, Usage(4,3,.002))
d = Dashboard(sys.argv[1], settings_loader=lambda:{}, live_factory=lambda **_: Writer())
d.start({'objective':'Write notes','request_id':'write-recovery'})
time.sleep(15)
"""


class FileRecoveryTests(unittest.TestCase):
    def test_unrecognized_external_effect_stays_interrupted(self):
        # Simulate an opaque external service that accepted the call before process death.
        script = """
import os,sys,time
from pathlib import Path
from aawf import Decision, Usage
from aawf.gui import Dashboard
from aawf.tools import Registry
async def external(self, name, arguments):
    with (Path(sys.argv[1])/'external-receipts.txt').open('a') as stream:
        stream.write('accepted')
    os._exit(76)
Registry.invoke = external
class Producer:
    def estimate(self,*args): return Usage(8,8,.02)
    async def next(self,*args): return Decision('call_tool',dict(name='list_files',arguments={}))
d=Dashboard(sys.argv[1],settings_loader=lambda:{},live_factory=lambda **_:Producer())
d.start(dict(request_id='unknown-effect',objective='Read remote records'))
time.sleep(10)
"""
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable,'-c',script,tmp],timeout=20)
            self.assertEqual(result.returncode,76)
            for _ in range(2):
                with closing(Dashboard(tmp)) as d:
                    run, = d.runs
                    snap = d.snapshot(run)
                    self.assertEqual(snap['state'],'interrupted')
                    self.assertFalse(snap['can_resume'])
                    self.assertFalse(snap['can_settle'])
                    self.assertIn('completion receipt',snap['error'])
            self.assertEqual((Path(tmp)/'external-receipts.txt').read_text(),'accepted')

    def test_restart_checks_bytes_before_any_continuation(self):
        for case in ('before', 'absent', 'after', 'completed', 'missing', 'conflict', 'corrupt', 'edit_before', 'edit_after', 'edit_completed'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                child = subprocess.run([sys.executable, '-c', CRASH, folder, case], timeout=25)
                self.assertEqual(child.returncode, 75)
                directory, = Path(folder).glob('gui_*')
                path = directory / 'files' / 'notes.txt'
                if case == 'conflict':
                    path.write_bytes(b'newer work')
                if case == 'corrupt':
                    with closing(sqlite3.connect(directory/'trace.sqlite')) as db, db:
                        db.execute("UPDATE write_recovery SET state='{}'")
                if case.startswith('edit'):
                    self.assertEqual(path.read_bytes(), b'original' if case == 'edit_before' else b'original!')
                original = path.read_bytes() if path.exists() else None
                stamp = path.stat().st_mtime_ns if path.exists() else None
                messages = []
                class Continue:
                    def estimate(self, *args): return Usage(10,10,.01)
                    async def next(self, context, limit):
                        messages.append(context['last_result'])
                        if case in ('edit_after', 'edit_completed') and len(messages) == 1:
                            return Decision('call_tool', {'name':'edit_file','arguments':
                                dict(path='notes.txt',old_text='original',new_text='original!')}, Usage(2,1,.001))
                        if case == 'absent' and len(messages) == 1:
                            return Decision('call_tool', {'name':'write_file','arguments':
                                {'path':'notes.txt','content':'revised decision'}}, Usage(2,1,.001))
                        return Decision('report_blocker', {'reason':'Fixture finished'}, Usage(2,1,.001))
                if case == 'after':
                    with closing(RequestJournal(folder).lease()), closing(Dashboard(folder)) as other:
                        self.assertEqual(other.snapshot(directory.name)['state'], 'interrupted')
                for restart in range(2):
                    with closing(Dashboard(folder, settings_loader=lambda:{}, live_factory=lambda **_:Continue())) as dashboard:
                        run = dashboard.start({'objective':'Write notes','request_id':'write-recovery'})
                        self.assertEqual(run, directory.name)
                        self.assertIsNone(dashboard.runs[run].future)
                        snap = dashboard.snapshot(run)
                        self.assertTrue(snap['integrity'])
                        self.assertEqual(snap['metrics']['tokens'], 7)
                        self.assertEqual(path.read_bytes() if path.exists() else None, original)
                        self.assertEqual(path.stat().st_mtime_ns if path.exists() else None, stamp)
                        if case in ('conflict','corrupt'):
                            self.assertEqual(snap['state'], 'interrupted')
                            self.assertFalse(snap['can_resume'])
                        else:
                            self.assertEqual(snap['state'], 'paused')
                            self.assertTrue(snap['can_resume'])
                            with closing(Store.readonly(directory/'trace.sqlite')) as store:
                                checkpoints = [e for e in store.events() if e['event_type']=='CHECKPOINT_SAVED']
                            checkpoint, = checkpoints
                            state = checkpoint['payload']['record']
                            expected = 'original_state_present' if case in ('before','absent','edit_before') else 'expected_bytes_present'
                            self.assertEqual(state['reconciled_write']['outcome'], expected)
                            self.assertEqual(state['tool_calls'], 1)
                            if restart:
                                if case == 'after':
                                    path.write_bytes(b'changed while paused')
                                    with self.assertRaisesRegex(ValueError, 'changed after reconciliation'):
                                        dashboard.resume(run, {'request_id':'continue-write'})
                                    self.assertEqual(path.read_bytes(), b'changed while paused')
                                    self.assertFalse(messages)
                                    path.write_bytes(original)
                                dashboard.resume(run, {'request_id':'continue-write'})
                                dashboard.runs[run].future.result(timeout=10)
                                metrics = dashboard.snapshot(run)['metrics']
                                self.assertEqual(metrics['tokens'], 13 if case in ('absent','edit_after','edit_completed') else 10)
                                self.assertEqual(metrics['tool_calls'], 2 if case == 'absent' else 1)
                                self.assertEqual(messages[0]['previous_result']['reconciled_write']['outcome'], expected)
                                if case in ('edit_after','edit_completed'):
                                    self.assertTrue(messages[1]['already_applied'])
                                if case.startswith('edit'):
                                    self.assertEqual(path.read_bytes(), original)
                                    self.assertEqual(path.stat().st_mtime_ns, stamp)
                                if case == 'absent':
                                    self.assertEqual(path.read_bytes(), b'revised decision')
