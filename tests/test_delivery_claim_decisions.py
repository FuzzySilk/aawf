import unittest
from examples.delivery_claim_decisions import adjudicate
from examples.correct_packing_vote import witness


class ClaimTests(unittest.TestCase):
    def test_claim_decision_requires_exact_observation(self):
        fact={'output':'0.5'}
        self.assertTrue(adjudicate('{"disposition":"revise","observed_output":"0.5"}','revise',fact))
        for value in (None, {'disposition':'keep','observed_output':'0.5'},
                      {'disposition':'revise','observed_output':'-0.5'},
                      {'disposition':'revise','observed_output':'0.5','claim':'untested'}):
            self.assertFalse(adjudicate(value,'revise',fact))
        self.assertTrue(witness([0,2,4]))
        self.assertFalse(witness([0,2,2]))
        self.assertFalse(witness([0,2,4,6]))
