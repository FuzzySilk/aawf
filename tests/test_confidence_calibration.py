import unittest

from aawf.review_evaluation import confidence_summary


class CalibrationTests(unittest.TestCase):
    def test_boundaries_errors_and_abstentions(self):
        rows = [dict(confidence=p, classification=label) for p, label in [
            (1, 'correct_approval'), (.8, 'wrong_reason_rejection'), (.5, 'false_approval'),
            (0, 'correct_rejection'), (None, 'correct_rejection'), (True, 'false_approval'), (1, 'inconclusive')]]
        summary = confidence_summary(rows)
        self.assertEqual((summary['scored'], summary['excluded']), (4, 3))
        self.assertAlmostEqual(summary['brier'], (0 + .64 + .25 + 1)/4)
        self.assertEqual([b['count'] for b in summary['bins']], [1, 1, 2])
        self.assertIsNone(confidence_summary([])['brier'])
