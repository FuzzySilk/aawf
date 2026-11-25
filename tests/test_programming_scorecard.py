import hashlib
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from aawf.sandbox import source_snapshot
from aawf.store import Store
from examples.programming_scorecard import scorecard


class ProgrammingScorecardTests(unittest.TestCase):
    def test_receipts_exact_versions_retention_and_settled_costs(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            folder = directory / 'files'
            folder.mkdir()
            (folder / 'app.py').write_bytes(b'final')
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
                put('file_handoff', {'id':'w','from':'w','to':'lead','files':{'app.py':content_hash},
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
            self.assertEqual(worker['evidence'][0]['delivered_to'], ['Lead'])
            self.assertEqual(worker['evidence'][0]['read_by'], ['Worker 2'])
            self.assertEqual(card['peer_delivered'], 0)
            self.assertEqual(card['accounts'][1]['model_usd'], .25)
            self.assertEqual(card['accounts'][1]['tokens'], 12)
            self.assertEqual(card['coordination_actions'], {'wait':{'decisions':1, 'model_usd':.03}})
            (folder / 'app.py').write_bytes(b'later change')
            self.assertEqual(scorecard(directory)['workers'][0]['files']['app.py'], 'unconfirmed')
