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

    def test_blinded_human_scoring_checks_identity_evidence_and_abstentions(self):
        from examples.blind_review import compare
        entries = [dict(id=k, goal='Review source', human_verdict=None) for k in ('a','b')]
        answers = {k: dict(model='passed', confidence=.9, expected='failed') for k in ('a','b')}
        ballot = [dict(entries[1], human_verdict='uncertain'), dict(entries[0], human_verdict='failed')]
        result = compare(entries, answers, ballot)
        self.assertEqual((result['human_decisions'], result['human_oracle_agreements']), (1, 1))
        self.assertAlmostEqual(result['model_confidence_against_human_agreement']['brier'], .81)
        for invalid in (ballot[:1], [ballot[0],ballot[0]], [dict(ballot[0],goal='Changed'),ballot[1]], entries):
            with self.assertRaises(ValueError):
                compare(entries, answers, invalid)
