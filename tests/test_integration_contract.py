import unittest

from aawf.integration_contract import settled_result


class ContractTests(unittest.TestCase):
    def test_settled_outcomes_carry_evidence_usage_and_unresolved_work(self):
        record = dict(task_id='task', answer_or_artifact={'summary':'Progress', 'artifacts':[]},
                      verified=False, verification_summary=[], evidence=[], cost={'uncertain_calls':1},
                      elapsed_time=3, agents_used=1, open_questions=['Missing input'])
        acceptance = dict(id='assessment', status='failed', source_snapshot_sha256='example')
        for status in ('paused', 'failed', 'cancelled', 'blocked', 'partial'):
            with self.subTest(status=status):
                events = [dict(event_type='HOST_ACCEPTANCE_RECORDED', event_id='check',
                               payload={'record':acceptance}),
                          dict(event_type='TASK_COMPLETED', event_id='final',
                               payload={'kind':'result', 'record':dict(record, status=status)}),
                          dict(event_type='CHECKPOINT_SAVED')]
                result = settled_result(dict(id='run', task_id='task', integrity=True, events=events))
                self.assertEqual(result['status'], status)
                self.assertEqual(result['host_acceptance'], [dict(event_id='check', record=acceptance)])
                self.assertEqual(result['usage'], {'uncertain_calls':1})
                self.assertEqual(result['open_questions'], ['Missing input'])
