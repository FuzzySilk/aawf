import unittest

from aawf.research_inspection import quotation_check


class QuotationChecks(unittest.TestCase):
    def test_checks_only_complete_individual_passages(self):
        claim = 'The log says "arrived late" and "two bags".'
        for sources, complete, missing in [
            (['arrived  late with two bags'],True,[]),
            (['arrived', 'late with two bags'], True, ['arrived late']),
            (['arrived late'],False,[]),
            (['arrived late with three bags'],True,['two bags'])]:
            with self.subTest(sources=sources):
                result = quotation_check(claim,sources,complete)['quotation_check']
                self.assertEqual(result['unmatched_after_complete_read'],missing)
                self.assertEqual(result['coverage_complete'],complete)
        result = quotation_check('The report says “nine crates”.',['six crates'],True)
        self.assertEqual(result['quotation_check']['unmatched_after_complete_read'],['nine crates'])
        self.assertEqual(quotation_check('Paraphrased claim',[],True),{})
