from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from aawf.gui import Dashboard
from aawf import Decision, Usage
import asyncio
from unittest.mock import patch


CHILD = """
import asyncio, os, sys, time
from aawf import Decision, Usage
from aawf.gui import Dashboard
from aawf.tools import Registry
import json
request = json.loads(sys.argv[2])
peer_names = {'Worker ' + str(n) for n in range(2,len(request['fixed_subtasks'])+1)}
arrived = set()
pending = asyncio.Event()
invoke = Registry.invoke
async def crash(self, name, arguments):
    result = await invoke(self, name, arguments)
    if name == 'edit_file': os._exit(77)
    return result
if request.get('private_source_files'):
    from aawf.private_sources import PrivateSources
    private_invoke = PrivateSources.invoke
    async def private_crash(self, agent, name, arguments):
        result = await private_invoke(self, agent, name, arguments)
        if name == 'edit_file': os._exit(77)
        return result
    PrivateSources.invoke = private_crash
else:
    Registry.invoke = crash
class Team:
    def estimate(self, *args): return Usage(10, 12, .023)
    async def next(self, context, limit):
        who = context['agent']['display_name']
        if who in peer_names:
            arrived.add(who)
            if arrived == peer_names: pending.set()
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


class Continued:
    def __init__(self):
        self.inspected = False
        self.edit_sent = False
        self.edit_acknowledged = asyncio.Event()
        self.peer_seen = asyncio.Event()
    def estimate(self,*args): return Usage(10,12,.023)
    async def next(self,c,limit):
        who = c['agent']['display_name']
        if who=='Worker 1' and not self.inspected:
            self.inspected = True
            return Decision('query_agents',{},Usage(1,1,.001))
        if who=='Worker 1' and not self.edit_sent:
            self.edit_sent = True
            return Decision('call_tool',{'name':'edit_file','arguments':{'path':'notes.py','old_text':'value = 1',
                'new_text':'value = 1 + 1'}},Usage(1,1,.001))
        if who=='Worker 1' and (c.get('last_result') or {}).get('already_applied'):
            self.edit_acknowledged.set()
        if who=='Worker 2': self.peer_seen.set()
        if who=='Lead':
            await asyncio.wait_for(self.edit_acknowledged.wait(),8)
            await asyncio.wait_for(self.peer_seen.wait(),4)
        return Decision('report_blocker',{'reason':'Reached the fixture stopping point'},Usage(1,1,.001))


class WorkerInterruptionTests(unittest.TestCase):
    def test_private_edit_preserves_unrelated_worker_reservation(self):
        from dataclasses import asdict
        from aawf import OrganizationV3
        from aawf.store import Store
        request = dict(objective='Review private files', request_id='private-worker-interruption',
                       fixed_subtasks=['Edit','Inspect'], private_source_files={'notes.py':'value = 1'},
                       organization=asdict(OrganizationV3(population='fixed',workers=2,communication='isolated')))
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable,'-c',CHILD,tmp,json.dumps(request)],timeout=25)
            self.assertEqual(result.returncode,77)
            directory, = Path(tmp).glob('gui_*')
            with closing(Dashboard(tmp)) as d:
                snap = d.snapshot(directory.name)
                self.assertTrue(snap['can_settle'])
                pending, = snap['pending_requests']
                self.assertEqual(pending['display_name'],'Worker 2')
                self.assertTrue(d.settle_request(directory.name,pending['request_event_id'],{'mode':'reservation'}))
                self.assertFalse(d.settle_request(directory.name,pending['request_event_id'],{'mode':'reservation'}))
            continued = Continued()
            with closing(Dashboard(tmp,settings_loader=lambda:{},live_factory=lambda **_:continued)) as d:
                d.resume(directory.name,{'request_id':'resume-private-team'})
                d.runs[directory.name].future.result(timeout=20)
            with closing(Store.readonly(directory/'trace.sqlite')) as store:
                events = store.events()
                self.assertEqual(sum(e['event_type']=='PRIVATE_FILE_WRITTEN' for e in events),1)
                self.assertEqual(sum(e['event_type']=='RECOVERED_ACTION_ACKNOWLEDGED' for e in events),1)
                self.assertTrue(store.verify_integrity())
            self.assertTrue(continued.peer_seen.is_set())
            self.assertFalse((directory/'files'/'notes.py').exists())

    def test_full_reservation_and_atomic_rollback(self):
        request = dict(objective='Recovery control',request_id='worker-settle-control',mode='fixed',
                       python_sandbox=True,fixed_subtasks=['Edit','Inspect'],fixed_file_assignments=[['notes.py'],[]],
                       project_files={'notes.py':'value = 1\n'})
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(subprocess.run([sys.executable,'-c',CHILD,folder,json.dumps(request)],timeout=25).returncode,77)
            with closing(Dashboard(folder)) as dashboard:
                run, = dashboard.runs
                before = dashboard.snapshot(run)
                row, = before['pending_requests']
                event = row['request_event_id']
                with patch('aawf.store.Store.put',side_effect=RuntimeError('interrupted transaction')), self.assertRaises(RuntimeError):
                    dashboard.settle_request(run,event,{'mode':'reservation'})
                self.assertEqual(dashboard.snapshot(run)['metrics']['tokens'],before['metrics']['tokens'])
                self.assertEqual(dashboard.snapshot(run)['pending_requests'],[row])
                self.assertTrue(dashboard.settle_request(run,event,{'mode':'reservation'}))
                after = dashboard.snapshot(run)
                self.assertTrue(after['can_resume'])
                self.assertEqual(after['metrics']['uncertain_calls'],1)
                self.assertAlmostEqual(after['metrics']['cost']-before['metrics']['cost'],.023)
                self.assertEqual(after['metrics']['tokens']-before['metrics']['tokens'],22)
                self.assertFalse(dashboard.settle_request(run,event,{'mode':'reservation'}))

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
            event_id = request_row['request_event_id']
            prior_cost = snap['metrics']['cost']
            prior_tokens = snap['metrics']['tokens']
            usage = {'mode':'reported','tokens':7,'cost':.005,'reference':'fixture-usage-row'}
            with closing(Dashboard(folder)) as dashboard:
                source.write_bytes(b'outside change')
                with self.assertRaisesRegex(ValueError,'changed'):
                    dashboard.settle_request(directory.name,event_id,usage)
                source.write_bytes(b'value = 1 + 1\n')
                timestamp = source.stat().st_mtime_ns
                self.assertTrue(dashboard.settle_request(directory.name,event_id,usage))
                self.assertFalse(dashboard.settle_request(directory.name,event_id,usage))
                with self.assertRaisesRegex(ValueError,'different'):
                    dashboard.settle_request(directory.name,event_id,{'mode':'reservation'})
            with closing(Dashboard(folder,settings_loader=lambda:{},live_factory=lambda **_:Continued(),
                    sandbox_probe=lambda **_:dict(ready=True,image_id='sha256:'+'a'*64))) as dashboard:
                before = dashboard.snapshot(directory.name)
                self.assertIn('peer call was settled', before['error'])
                self.assertTrue(before['can_resume'])
                self.assertEqual(before['metrics']['requests_in_flight'],0)
                self.assertEqual(before['metrics']['tokens'], prior_tokens+7)
                self.assertAlmostEqual(before['metrics']['cost'],prior_cost+.005)
                dashboard.resume(directory.name,{'request_id':'same-run-continuation'})
                dashboard.runs[directory.name].future.result(timeout=15)
                after = dashboard.snapshot(directory.name,full_events=True)
                self.assertEqual(after['task_id'],snap['task_id'])
                self.assertTrue(after['integrity'])
                self.assertEqual(after['metrics']['tool_calls'],1)
                self.assertEqual(source.read_bytes(),b'value = 1 + 1\n')
                self.assertEqual(source.stat().st_mtime_ns,timestamp)
                kinds = [e['event_type'] for e in after['events']]
                self.assertEqual(kinds.count('RECOVERED_ACTION_ACKNOWLEDGED'),1, kinds)
                self.assertEqual(kinds.count('TASK_RESUMED'),1)
                self.assertEqual(sum(e['payload'].get('settled_request_id')==event_id for e in after['events']),1)
                self.assertFalse(dashboard.settle_request(directory.name,event_id,usage))

    def test_three_workers_settle_in_either_order_across_restarts(self):
        for order in [('Worker 2','Worker 3'),('Worker 3','Worker 2')]:
            with self.subTest(order=order), tempfile.TemporaryDirectory() as folder:
                request = dict(objective='Three-worker recovery',request_id='three-worker-recovery',
                    mode='fixed',python_sandbox=True,fixed_subtasks=['Edit','Inspect','Check'],
                    fixed_file_assignments=[['notes.py'],[],[]],project_files={'notes.py':'value = 1\\n'},
                    budget={'max_agents':6})
                self.assertEqual(subprocess.run([sys.executable,'-c',CHILD,folder,json.dumps(request)],timeout=25).returncode,77)
                directory, = Path(folder).glob('gui_*')
                run = directory.name
                source = directory/'files'/'notes.py'
                modified = source.stat().st_mtime_ns
                usages = {'Worker 2':{'mode':'reported','tokens':7,'cost':.005,'reference':'provider-row'},
                          'Worker 3':{'mode':'reservation'}}
                with closing(Dashboard(folder)) as host:
                    before = host.snapshot(run)
                    ids = {r['display_name']:r['request_event_id'] for r in before['pending_requests']}
                    self.assertEqual(set(ids),set(order))
                    from aawf.store import Store
                    original = Store._event
                    def interrupt_marker(store,task_id,kind,*args,**kwargs):
                        if kind=='PEER_SETTLEMENT_PENDING':
                            raise RuntimeError('interrupted partial settlement')
                        return original(store,task_id,kind,*args,**kwargs)
                    with patch.object(Store,'_event',interrupt_marker), self.assertRaises(RuntimeError):
                        host.settle_request(run,ids[order[0]],usages[order[0]])
                    rolled_back = host.snapshot(run)
                    self.assertEqual(rolled_back['pending_requests'],before['pending_requests'])
                    self.assertEqual(rolled_back['metrics']['cost'],before['metrics']['cost'])
                    self.assertTrue(host.settle_request(run,ids[order[0]],usages[order[0]]))
                with closing(Dashboard(folder)) as host:
                    middle = host.snapshot(run)
                    self.assertTrue(middle['can_settle'])
                    self.assertFalse(middle['can_resume'])
                    with self.assertRaisesRegex(ValueError,'remaining provider requests'):
                        host.resume(run,{'request_id':'premature-resume'})
                    self.assertEqual([r['display_name'] for r in middle['pending_requests']],[order[1]])
                    self.assertEqual(middle['metrics']['reserved_tokens'],22)
                    self.assertAlmostEqual(middle['metrics']['reserved_cost'],.023)
                    self.assertFalse(host.settle_request(run,ids[order[0]],usages[order[0]]))
                    self.assertTrue(host.settle_request(run,ids[order[1]],usages[order[1]]))
                with closing(Dashboard(folder, settings_loader=lambda:{},live_factory=lambda **_:Continued(),
                        sandbox_probe=lambda **_:dict(ready=True,image_id='sha256:'+'a'*64))) as host:
                    snapshot = host.snapshot(run)
                    self.assertTrue(snapshot['can_resume'])
                    self.assertEqual(snapshot['metrics']['uncertain_calls'],1)
                    self.assertEqual(snapshot['metrics']['tokens']-before['metrics']['tokens'],29)
                    self.assertAlmostEqual(snapshot['metrics']['cost']-before['metrics']['cost'],.028)
                    for name in order:
                        self.assertFalse(host.settle_request(run,ids[name],usages[name]))
                    host.resume(run,{'request_id':'same-three-workers'})
                    host.runs[run].future.result(timeout=18)
                    after = host.snapshot(run,full_events=True)
                    self.assertTrue(after['integrity'])
                    self.assertEqual(after['task_id'],before['task_id'])
                    self.assertEqual({a['id'] for a in after['agents']},{a['id'] for a in before['agents']})
                    self.assertEqual(after['metrics']['tool_calls'],1)
                    self.assertEqual(source.read_bytes(),b'value = 1 + 1\\n')
                    self.assertEqual(source.stat().st_mtime_ns,modified)
                    self.assertEqual(sum(e['event_type']=='RECOVERED_ACTION_ACKNOWLEDGED' for e in after['events']),1)
                    self.assertCountEqual([e['payload']['settled_request_id'] for e in after['events']
                        if 'settled_request_id' in e['payload']],ids.values())
