import tempfile
import unittest
from pathlib import Path

from examples.partitioned_scale import justified, trial


class ScaleTests(unittest.IsolatedAsyncioTestCase):
    async def test_sixteen_concurrent_shards_check_every_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = await trial(16, 0, Path(tmp), None, 0)
        self.assertEqual((row['status'], row['correct_shards'], row['calls']), ('completed',16,16))
        self.assertTrue(row['audit'])
        self.assertGreater(row['peak'],1)

    def test_both_matched_repeats_must_clear_the_gate(self):
        rows=[dict(size=n,repeat=r,status='completed',correct_shards=n,audit=True,uncertain=0,
                   seconds=10 if n==4 else 7,charged=n*.01) for n in (4,8) for r in (0,1)]
        self.assertTrue(justified(rows,4,8))
        for change in (dict(seconds=9), dict(uncertain=1), dict(charged=1), dict(correct_shards=7)):
            self.assertFalse(justified([*rows[:-1],dict(rows[-1],**change)],4,8))
