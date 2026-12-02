"""Kill the private workspace host before, during and after its SQLite commit."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from unittest.mock import patch

from aawf import Decision, Usage
from aawf.gui import Dashboard
from aawf.store import Store


CRASH = """
import os, sys, time
from dataclasses import asdict
from aawf import Decision, Usage, OrganizationV3
from aawf.gui import Dashboard
from aawf.private_sources import PrivateSources
from aawf.runtime import Controller
from aawf.store import Store
stage, tool = sys.argv[2:4]
seed_files = {'notes.txt': 'seed'}
if sys.argv[4:] == ['absent']:
    seed_files = {'another.txt': 'keep'}
elif sys.argv[4:] == ['matching']:
    seed_files = {'notes.txt': 'seed!'}
original_invoke = PrivateSources.invoke
async def crash(self, agent, name, arguments):
    if stage == 'before':
        os._exit(73)
    result = await original_invoke(self, agent, name, arguments)
    if stage == 'after':
        os._exit(73)
    return result
PrivateSources.invoke = crash
record = Store._event
def crash_in_transaction(self, task, kind, *args, **kwargs):
    if stage == 'uncommitted' and kind == 'PRIVATE_FILE_WRITTEN':
        os._exit(73)
    return record(self, task, kind, *args, **kwargs)
Store._event = crash_in_transaction
original_tool = Controller._tool
async def after_completion(self, *args, **kwargs):
    await original_tool(self, *args, **kwargs)
    os._exit(73)
Controller._tool = after_completion
class Writer:
    def estimate(self,*args): return Usage(10,10,.01)
    async def next(self,*args):
        params = {'content':'seed!'} if tool == 'write_file' else {'old_text':'seed','new_text':'seed!'}
        return Decision('call_tool',dict(name=tool,arguments=dict(path='notes.txt',**params)),Usage(4,3,.002))
d=Dashboard(sys.argv[1],settings_loader=lambda:{},live_factory=lambda **_:Writer())
d.start(dict(organization=asdict(OrganizationV3()), objective='Write a private note',request_id='private-recovery',
             private_source_files=seed_files))
time.sleep(12)
"""


class PrivateRecoveryTests(unittest.TestCase):
    def test_creation_and_already_matching_bytes_across_restarts(self):
        for initial in ('absent', 'matching'):
            for stage in ('before', 'after', 'completed'):
                with self.subTest(initial=initial, stage=stage), tempfile.TemporaryDirectory() as tmp:
                    command = [sys.executable, '-c', CRASH, tmp, stage, 'write_file', initial]
                    self.assertEqual(subprocess.run(command, timeout=20).returncode, 73)
                    directory, = Path(tmp).glob('gui_*')
                    for _ in range(2):
                        with closing(Dashboard(tmp)) as dashboard:
                            self.assertEqual(dashboard.snapshot(directory.name)['state'], 'paused')
                        with closing(Store.readonly(directory / 'trace.sqlite')) as store:
                            events = store.events()
                            calls = [e for e in events if e['event_type'] == 'TOOL_CALLED']
                            self.assertEqual(len(calls), 1)
                            call, = calls
                            state, = store.records(call['task_id'], 'checkpoint')
                            receipt = state['reconciled_write']
                            self.assertEqual(receipt['call_id'], call['event_id'])
                            self.assertEqual(receipt['retried'], initial == 'absent' and stage == 'before')
                            writes = [e for e in events if e['event_type'] == 'PRIVATE_FILE_WRITTEN']
                            self.assertEqual(len(writes), int(initial == 'absent'))
                            if writes:
                                self.assertEqual(writes[0]['payload']['record']['content'], 'seed!')
                            self.assertTrue(store.verify_integrity())

    def test_recovery_commit_is_atomic(self):
        with tempfile.TemporaryDirectory() as tmp:
            child = subprocess.run([sys.executable,'-c',CRASH,tmp,'before','write_file'], timeout=20)
            self.assertEqual(child.returncode, 73)
            directory, = Path(tmp).glob('gui_*')
            original = Store._put_record
            def fail_checkpoint(store, task, kind, *args, **kwargs):
                if kind == 'checkpoint':
                    raise ValueError('Simulated receipt failure')
                return original(store, task, kind, *args, **kwargs)
            with patch.object(Store,'_put_record',fail_checkpoint), closing(Dashboard(tmp)) as d:
                self.assertEqual(d.snapshot(directory.name)['state'], 'interrupted')
            with closing(Store.readonly(directory/'trace.sqlite')) as db:
                self.assertFalse(any(e['event_type']=='PRIVATE_FILE_WRITTEN' for e in db.events()))
            with closing(Dashboard(tmp)) as d:
                self.assertEqual(d.snapshot(directory.name)['state'], 'paused')

    def test_corrupt_checkpoint_refuses_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            child = subprocess.run([sys.executable,'-c',CRASH,tmp,'before','write_file'], timeout=20)
            self.assertEqual(child.returncode, 73)
            directory, = Path(tmp).glob('gui_*')
            with closing(sqlite3.connect(directory/'trace.sqlite')) as db, db:
                db.execute("UPDATE write_recovery SET state='{}'")
            with closing(Dashboard(tmp)) as d:
                self.assertEqual(d.snapshot(directory.name)['state'], 'interrupted')
            with closing(Store.readonly(directory/'trace.sqlite')) as db:
                self.assertFalse(any(e['event_type']=='PRIVATE_FILE_WRITTEN' for e in db.events()))

    def test_killed_writer_recovers_once(self):
        for name in ('write_file','edit_file'):
            for stage in ('before','uncommitted','after','completed'):
                with self.subTest(name=name,stage=stage), tempfile.TemporaryDirectory() as tmp:
                    child=subprocess.run([sys.executable,'-c',CRASH,tmp,stage,name],timeout=20)
                    self.assertEqual(child.returncode,73)
                    directory,=Path(tmp).glob('gui_*')
                    # Private recovery must not depend on an empty shared files directory.
                    (directory / 'files').rmdir()
                    calls=[]
                    class Continue:
                        def estimate(self,*args): return Usage(10,10,.01)
                        async def next(self,ctx,limit):
                            calls.append(ctx['last_result'])
                            if len(calls)==1:
                                params={'content':'seed!'} if name=='write_file' else {'old_text':'seed','new_text':'seed!'}
                                return Decision('call_tool',dict(name=name,arguments=dict(path='notes.txt',**params)))
                            return Decision('report_blocker',dict(reason='Fixture complete'))
                    for restart in range(2):
                        with closing(Dashboard(tmp,settings_loader=lambda:{},live_factory=lambda **_:Continue())) as d:
                            snap=d.snapshot(directory.name)
                            self.assertEqual(snap['state'],'paused',snap.get('error'))
                            if restart:
                                d.resume(directory.name,dict(request_id='continue-private'))
                                d.runs[directory.name].future.result(timeout=10)
                    with closing(Store.readonly(directory/'trace.sqlite')) as db:
                        events=db.events()
                        self.assertTrue(db.verify_integrity())
                    written=[e for e in events if e['event_type']=='PRIVATE_FILE_WRITTEN']
                    self.assertEqual(len(written),1)
                    self.assertEqual(written[0]['payload']['record']['content'],'seed!')
                    self.assertEqual(sum(e['event_type']=='TOOL_CALLED' for e in events),1)
                    self.assertEqual(calls[0]['previous_result']['reconciled_write']['retried'],stage in ('before','uncommitted'))
                    self.assertTrue(calls[1]['already_applied'])
                    self.assertFalse((directory/'files'/'notes.txt').exists())
