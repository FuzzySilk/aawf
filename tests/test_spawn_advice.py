import unittest
from aawf.spawn_advice import heuristic, prediction, validate
from examples.train_spawn_adviser import collect, evaluate


class AdviserTests(unittest.IsolatedAsyncioTestCase):
    async def test_adviser_is_trained_only_on_separate_families(self):
        rows=await collect(None)
        model,results=evaluate(rows)
        self.assertEqual(validate(model),model)
        self.assertEqual(results['heuristic']['tasks'],6)
        self.assertLess(prediction(model,rows[0]['metadata']),0)
        self.assertGreater(heuristic(rows[1]['metadata']),0)
        rows[-1]['spawn']['utility']=-4
        self.assertEqual(evaluate(rows)[0],model)
        with self.assertRaises(ValueError):
            validate({**model,'above':float('nan')})
        rows[-1]['family']=rows[0]['family']
        with self.assertRaisesRegex(ValueError,'disjoint'):
            evaluate(rows)
