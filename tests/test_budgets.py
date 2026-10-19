import unittest
from aawf.budgets import BudgetExceeded, Ledger
from aawf.models import Budget


class BudgetTests(unittest.TestCase):
    def test_siblings_share_ancestor_reservations(self):
        ledger = Ledger(Budget(max_tokens=100, max_external_cost=1))
        ledger.add("root")
        ledger.add("a", "root", tokens=80)
        ledger.add("b", "root", tokens=80)
        reservation = ledger.reserve("a", 60, .6)
        with self.assertRaises(BudgetExceeded):
            ledger.reserve("b", 50, .5)
        ledger.settle(reservation, 20, .2)
        other = ledger.reserve("b", 70, .7)
        ledger.settle(other, 70, .7)
        self.assertEqual(ledger.totals("root")["total_tokens"], 90)
        self.assertAlmostEqual(ledger.totals("root")["external_cost"], .9)

    def test_child_cannot_escape_parent(self):
        ledger = Ledger(Budget(max_tokens=100))
        ledger.add("root")
        ledger.add("a", "root", tokens=40)
        with self.assertRaises(BudgetExceeded):
            ledger.add("b", "a", tokens=41)
        ledger.add("b", "a", tokens=40)
        r = ledger.reserve("b", 40)
        ledger.settle(r, 40, 0)
        with self.assertRaises(BudgetExceeded):
            ledger.reserve("a", 1)

    def test_overrun_records_actual_usage_and_halts(self):
        ledger = Ledger(Budget(max_tokens=100))
        ledger.add("root")
        r = ledger.reserve("root", 20)
        with self.assertRaises(BudgetExceeded):
            ledger.settle(r, 21, 0)
        self.assertEqual(ledger.totals("root")["total_tokens"], 21)
        with self.assertRaises(BudgetExceeded):
            ledger.reserve("root", 1)

    def test_invalid_limits(self):
        for kwargs in ({"max_tokens": -1}, {"max_wall_time": float("nan")}, {"max_agents": 1.5}, {"max_tokens": True}):
            with self.assertRaises(ValueError):
                Budget(**kwargs)
