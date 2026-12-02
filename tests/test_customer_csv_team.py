import json
import unittest
from types import SimpleNamespace

from aawf.gui import validate_request
from examples import customer_csv_team as trial


class CustomerCsvTests(unittest.TestCase):
    def test_brief_visibility_and_host_observer_chain(self):
        config = trial.request(1.75)
        task = validate_request(config)[2]
        self.assertEqual(task.fixed_subtasks, tuple(config['fixed_subtasks']))
        self.assertEqual(config.pop('worker_briefs'), [{'worker': 2, 'text': trial.BRIEF, 'share_with_verifiers': True}])
        for label, _ in trial.CUSTOMER_CSV_COLUMNS:
            self.assertNotIn(label, json.dumps(config) + trial.SEED + trial.SMOKE)
        seen = []
        controller = SimpleNamespace(context_provider=lambda a: {'mode':'program'},
            action_observer=lambda *args: 'original feedback', emit=lambda kind, payload, agent: seen.append((kind,payload)))
        trial.enable(controller)
        agent = SimpleNamespace(role='worker', objective=trial.INVESTIGATE)
        self.assertEqual(controller.action_observer(agent, 'call_tool',
            {'name':'read_file','arguments':{'path':'test_layout.py'}}, trial.BRIEF), 'original feedback')
        self.assertEqual(seen[0][1]['path'], 'test_layout.py')
        self.assertFalse(trial.has_labels(seen))

    def test_delivery_and_write_request_order(self):
        def event(kind, actor, **p):
            return dict(event_type=kind, agent_id=actor, payload=p)
        agents = [dict(id='a', role='worker', display_name='Worker 1'), dict(id='b', role='worker', display_name='Worker 2')]
        rows = trial.routes([event('MESSAGE_SENT','b',record=dict(id='msg', message=trial.BRIEF,
            **{'from':'b','to':'a'})), event('MODEL_REQUESTED','a'), event('MESSAGES_DELIVERED','b',ids=['msg']),
            event('MESSAGES_DELIVERED','a',ids=['msg']), event('TOOL_COMPLETED','a',tool='edit_file',
            result={'path':'task_csv.py','changed':True,'sha256':'final'})], agents, 'final')
        self.assertEqual([r['seq'] for r in rows],[4,5])
        self.assertTrue(rows[0]['labels_in_body'])
        self.assertEqual(rows[1]['request'], 2)
        self.assertTrue(rows[1]['matches_settled_source'])

    def test_worker_replay_requires_retained_bytes_and_discriminating_assertions(self):
        replay = {label: {'outcome': 'assertion failed' if error else 'passed'}
                  for label, _, error in trial.layouts()}
        handoff = {'worker': 'worker_1', 'files': {'test_layout.py': True}}
        assessment = dict(integrity=True, handoffs=[handoff], regression_replay=replay)
        self.assertIn('3 of 3', trial.worker_regression_evidence(assessment))
        replay['generic layout']['outcome'] = 'passed'
        self.assertIn('2 of 3', trial.worker_regression_evidence(assessment))
        replay['generic layout']['outcome'] = 'inconclusive'
        self.assertIn('inconclusive', trial.worker_regression_evidence(assessment))
        handoff['files']['test_layout.py'] = False
        self.assertIn('unconfirmed', trial.worker_regression_evidence(assessment))
