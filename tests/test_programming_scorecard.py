import hashlib
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from aawf.gui import Dashboard
from aawf.programming_scorecard import edits_after_delivery
from aawf.sandbox import source_snapshot
from aawf.store import Store
from aawf.trace import export_trace
from examples.programming_scorecard import scorecard


class ProgrammingScorecardTests(unittest.TestCase):
    def test_overlap_requires_the_same_path_bytes_and_worker_role(self):
        from aawf.programming_scorecard import version_readers
        events = []
        for actor, path, body in [('a','x','1'),('a','x','1'),('b','x','1'),('reviewer','x','1'),
                                  ('a','x','2'),('b','y','1'),('b','x',None)]:
            events.append(dict(event_type='TOOL_CALLED',agent_id=actor,payload=dict(tool='read_file',arguments={'path':path})))
            events.append(dict(event_type='TOOL_FAILED' if body is None else 'TOOL_COMPLETED',agent_id=actor,
                               payload=dict(tool='read_file',result=body)))
        _, counts = version_readers(events,{}, {'a','b'})
        self.assertEqual(counts,dict(successful_reads=5,distinct_file_versions=3,same_worker_rereads=1,
                                     additional_worker_first_reads=1))

    def test_receipt_is_paired_once_with_a_change_decided_after_delivery(self):
        events = []
        def event(kind, actor, **payload):
            events.append(dict(event_type=kind, agent_id=actor, payload=payload))
        def write(changed, digest=None):
            event('TOOL_CALLED', 'w', tool='edit_file')
            event('TOOL_COMPLETED', 'w', tool='edit_file', result=dict(path='main.py', changed=changed, sha256=digest))
        event('MESSAGE_SENT', 'peer', record={'id':'m', 'from':'peer', 'to':'w', 'message':'Customer layout'})
        event('MESSAGES_DELIVERED', 'other', ids=['m'])
        event('MODEL_REQUESTED', 'w')
        event('MESSAGES_DELIVERED', 'w', ids=['m'])
        write(True)  # The request for this change was already in flight.
        event('MODEL_REQUESTED', 'w')
        write(False)
        event('MODEL_REQUESTED', 'w')
        write(True, 'version-one')
        event('MESSAGES_DELIVERED', 'w', ids=['m'])
        event('MODEL_REQUESTED', 'w')
        write(True)
        rows = edits_after_delivery(events, {'w':'Worker 1', 'peer':'Worker 2'})
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['delivered'], rows[0]['request'], rows[0]['write']), (4, 10, 12))
        self.assertEqual(rows[0]['excerpt'], 'Customer layout')
        self.assertEqual(rows[0]['edit_sha256'], 'version-one')
        self.assertEqual(rows[0]['final_file_version'], 'unconfirmed')
        for final, status in [({'main.py': 'version-one'}, 'retained exactly'),
                              ({'main.py': 'later-version'}, 'changed after edit'), ({}, 'absent from final')]:
            self.assertEqual(edits_after_delivery(events, {}, final)[0]['final_file_version'], status)
        events[11]['payload']['result'].pop('sha256')
        self.assertEqual(edits_after_delivery(events, {}, {'main.py': 'later-version'})[0]['final_file_version'], 'unconfirmed')

    def test_dashboard_and_offline_exports_select_the_whole_task_from_a_shared_database(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / 'shared'
            with closing(Store(directory / 'trace.sqlite')) as store:
                for task, python in [('selected', True), ('unrelated', False)]:
                    store.event(task, 'TASK_STARTED', dict(objective=task, context={'python_sandbox':python}))
                    store.put(task, 'agent', dict(id='worker', role='worker', objective='Code', status='blocked',
                              summary='Waiting'), 'AGENT_SPAWNED', 'worker')
                    store.put(task, 'file_handoff', {'id':'worker','from':'worker','to':'lead',
                              'files':{task + '.py':'digest'}}, 'FILE_HANDOFF_RECORDED', 'worker')
                    for _ in range(201):
                        store.event(task, 'PROGRESS_UPDATED', {}, 'worker')
                    store.put(task, 'result', dict(id='result', status='blocked', verified=False, cost={'external_cost':0},
                              elapsed_time=1, answer_or_artifact=None), 'TASK_COMPLETED')
                output = export_trace(store, 'selected', directory / 'offline.html')
            dashboard = Dashboard(Path(temp))
            try:
                choices = {r['objective']: r['id'] for r in dashboard.history()}
                run = choices['selected']
                markdown = dashboard.report(run, markdown=True)
                self.assertIn('## Programming scorecard', markdown)
                self.assertIn('selected.py` — unconfirmed', markdown)
                self.assertNotIn('unrelated.py', markdown)
                self.assertEqual(markdown, output.with_name('offline-report.md').read_text(encoding='utf-8'))
                self.assertEqual(dashboard.report(run), output.with_name('offline-report.html').read_text(encoding='utf-8'))
                self.assertIn('href="#programming-scorecard"', dashboard.report(run))
                self.assertIn('Programming scorecard', output.read_text(encoding='utf-8'))
                self.assertNotIn('Programming scorecard', dashboard.report(choices['unrelated']))
            finally:
                dashboard.close()

    def test_receipts_exact_versions_retention_and_settled_costs(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            folder = directory / 'files'
            folder.mkdir()
            (folder / 'app.py').write_bytes(b'final')
            (folder / 'notes.txt').write_bytes(b'integrated revision')
            content_hash = hashlib.sha256(b'final').hexdigest()
            final_digest = source_snapshot(folder)[2]
            with closing(Store(directory / 'trace.sqlite')) as s:
                def event(kind, actor, **payload):
                    s.event('trial', kind, payload, actor)
                def put(kind, value, event_name):
                    s.put('trial', kind, value, event_name)
                def read(actor, text):
                    event('TOOL_CALLED', actor, tool='read_file', arguments={'path':'app.py'})
                    event('TOOL_COMPLETED', actor, tool='read_file', result=text)
                event('TASK_STARTED', None, context={'python_sandbox':True})
                for agent, role in [('lead','lead'), ('w','worker'), ('peer','worker')]:
                    put('agent', dict(id=agent, role=role, status='completed', objective='test'), 'AGENT_STARTED')
                read('lead', 'final')  # Same bytes before the worker's write.
                event('TOOL_COMPLETED', 'w', tool='write_file', result={'path':'app.py', 'sha256':content_hash, 'changed':True})
                read('peer', 'final')
                read('lead', 'old')
                event('MESSAGE_SENT', 'w', record={'id':'m','from':'w','to':'lead','artifact_refs':['note']})
                event('MESSAGES_DELIVERED', 'peer', ids=['m'])
                event('MESSAGES_DELIVERED', 'lead', ids=['m'])
                event('ARTIFACTS_READ', 'peer', artifact_ids=['note'])
                put('file_handoff', {'id':'w','from':'w','to':'lead','files':{
                                     'app.py':content_hash, 'notes.txt':content_hash, 'old.txt':content_hash},
                                     'artifact_ids':['note']}, 'FILE_HANDOFF_RECORDED')
                event('MODEL_REQUESTED', 'w')
                s.event('trial','MODEL_FAILED',{'usage_uncertain':True},'w',token_cost=12,tool_cost=.25)
                event('MODEL_REQUESTED', 'lead')
                event('MODEL_COMPLETED', 'lead', action='wait', cost=.03)
                put('result', dict(id='r', status='completed', verified=True, cost={'external_cost':.28},
                    elapsed_time=7, answer_or_artifact={'artifacts':[{'type':'program','content':{
                        'source_snapshot_sha256':final_digest}}]}), 'TASK_COMPLETED')
            card = scorecard(directory)
            worker = card['workers'][0]
            self.assertEqual(worker['file_readers']['app.py'], ['Worker 2'])
            self.assertEqual(worker['files']['app.py'], 'retained exactly')
            self.assertEqual(worker['files']['notes.txt'], 'changed after handoff')
            self.assertEqual(worker['files']['old.txt'], 'absent from final')
            self.assertEqual(worker['evidence'][0]['delivered_to'], ['Lead'])
            self.assertEqual(worker['evidence'][0]['read_by'], ['Worker 2'])
            self.assertEqual(card['peer_delivered'], 0)
            self.assertEqual(card['accounts'][1]['model_usd'], .25)
            self.assertEqual(card['accounts'][1]['tokens'], 12)
            self.assertEqual(card['coordination_actions'], {'wait':{'decisions':1, 'model_usd':.03}})
            (folder / 'app.py').write_bytes(b'later change')
            self.assertEqual(scorecard(directory)['workers'][0]['files']['app.py'], 'unconfirmed')
            (folder / 'app.py').write_bytes(b'\xff')
            self.assertEqual(scorecard(directory)['workers'][0]['files']['app.py'], 'unconfirmed')
