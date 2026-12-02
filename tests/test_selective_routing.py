import unittest
from examples.selective_routing import evaluate as route, reconcile


class RouteTests(unittest.TestCase):
    def test_revision_and_delivery_bounds(self):
        self.assertTrue(route('grouped',12)['accepted'])
        self.assertEqual(route('grouped',12)['lead_deliveries'],2)
        self.assertEqual(route('targeted',12)['irrelevant_reads'],0)
        self.assertFalse(route('broadcast',12)['accepted'])
        self.assertFalse(route('grouped',12,byte_limit=0)['accepted'])
        with self.assertRaisesRegex(ValueError,'Conflicting'):
            reconcile([('a','sales',1,2),('a','sales',1,5)])
