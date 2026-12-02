import unittest
import tempfile
from pathlib import Path

from examples.recruitment_replay import replay
from examples.swarm_decisions import integer_answer, measures, optimum, recruit, trial


class DecisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_recruitment_on_disagreement_and_false_consensus(self):
        with tempfile.TemporaryDirectory() as folder:
            for n, (values, final, accepted) in enumerate([([1,2,3,3,3],34,True), ([32,32],32,False)]):
                row = dict(proposals=values, final=final, maximum_solvers=5, capacity=17,
                           policy='isolated', recruitment='bounded majority')
                result = await replay(row, Path(folder)/f'replay_{n}.sqlite')
                self.assertTrue(result['audit_intact'])
                self.assertEqual(result['completed_workers'], len(values))
                self.assertEqual(result['status']=='completed', accepted)

    def test_frozen_oracle_and_answer_shape(self):
        self.assertEqual(optimum(17), 34)
        for answer in (34, '34', ' 34 '):
            self.assertEqual(integer_answer(answer), 34)
        for answer in (True, None, [34], 'I guess 34', '34 or 35'):
            self.assertIsNone(integer_answer(answer))

    def test_recruitment_and_convergence_counterexamples(self):
        self.assertFalse(recruit([3, 3], 5))
        self.assertTrue(recruit([3, 4], 5))
        self.assertTrue(recruit([None, None], 5))
        self.assertFalse(recruit([1, 2, 3], 3))
        self.assertTrue(measures([1, 1], None, 1, 2)['unanimous_wrong'])
        self.assertTrue(measures([2, 1, 1], 2, 2, 2)['correct_minority_retained'])
        self.assertTrue(measures([1, 2], 1, 1, 2)['correct_answer_lost_after_exchange'])
        self.assertFalse(measures([1, 2], None, 1, 2)['correct_answer_lost_after_exchange'])
        self.assertFalse(measures([2, None], 2, 2, 2)['corrected_after_receipt'])

    async def test_matched_allocations_and_actual_inbox(self):
        for size, policy, hops in [(1,'isolated',0),(2,'isolated',0),(2,'direct_peer',1),(2,'coordinator_mediated',2)]:
            calls = []
            async def decide(role, capacity, evidence):
                calls.append((role, evidence))
                return len(calls)
            row = await trial(decide, 17, size, policy, equal_total=True)
            self.assertEqual(len(calls), 4)
            self.assertEqual(len(row['messages']), hops)
            self.assertEqual([e for role,e in calls if role=='reconsider'], [[2,1]] if hops else [])
            self.assertEqual(calls[-1][0], 'synthesis')
