import unittest
from aawf.budgets import BudgetExceeded, Ledger
from aawf.models import Budget


class BudgetTests(unittest.TestCase):
    def test_worker_pool_includes_descendants_and_preserves_review_capacity(self):
        ledger = Ledger(Budget(max_tokens=100, max_external_cost=1), 40)
        ledger.add('lead')
        for worker in ('a', 'b'):
            ledger.add(worker, 'lead')
            ledger.accounts[worker].worker_branch = True
        ledger.add('nested', 'a')
        reservation = ledger.reserve('nested', 50, .5)
        self.assertTrue(ledger.blocked_by_reservations('b', 20, .2))
        ledger.settle(reservation, 40, .4)
        ledger.settle(ledger.reserve('b', 20, .2), 20, .2)
        with self.assertRaisesRegex(BudgetExceeded, 'protecting 40%'):
            ledger.reserve('a', 1, .01)
        self.assertFalse(ledger.blocked_by_reservations('a', 1, .01))
        ledger.add('review', 'lead')
        ledger.settle(ledger.reserve('review', 40, .4), 38, .38)
        self.assertEqual(ledger.totals('lead')['total_tokens'], 98)

    def test_admission_diagnostics_distinguish_limits_without_charging(self):
        for tokens, cost, blocked in [(101, .5, ['tokens']), (50, 1.1, ['cost']), (101, 1.1, ['tokens', 'cost'])]:
            ledger = Ledger(Budget(max_tokens=100, max_external_cost=1))
            ledger.add('root')
            before = ledger.totals('root')
            with self.assertRaises(BudgetExceeded) as caught:
                ledger.reserve('root', tokens, cost)
            diag = caught.exception.diagnostics
            self.assertEqual(diag['blocking_limits'], blocked)
            self.assertEqual(diag['requested_tokens'], tokens)
            self.assertEqual(diag['available_tokens'], 100)
            self.assertEqual(diag['available_cost'], 1)
            self.assertEqual(diag['token_shortfall'], max(0, tokens - 100))
            self.assertAlmostEqual(diag['cost_shortfall'], max(0, cost - 1))
            self.assertEqual(ledger.totals('root'), before)
            self.assertEqual(ledger.accounts['root'].reserved_tokens, 0)
            self.assertEqual(ledger.accounts['root'].reserved_cost, 0)
            self.assertIn('not an additional charge', str(caught.exception))

    def test_diagnostics_identify_child_and_shared_reservations(self):
        ledger = Ledger(Budget(max_tokens=100, max_external_cost=1))
        ledger.add('root')
        ledger.add('child', 'root', tokens=40)
        with self.assertRaises(BudgetExceeded) as caught:
            ledger.reserve('child', 50, .1)
        self.assertEqual([a['agent_id'] for a in caught.exception.diagnostics['limiting_accounts']], ['child'])
        ledger.add('sibling', 'root')
        reservation = ledger.reserve('sibling', 80, .8)
        with self.assertRaises(BudgetExceeded) as caught:
            ledger.reserve('child', 30, .3)
        diag = caught.exception.diagnostics
        self.assertEqual(diag['available_tokens'], 20)
        self.assertEqual([a['agent_id'] for a in diag['limiting_accounts']], ['root'])
        self.assertEqual(diag['limiting_accounts'][0]['reserved_tokens'], 80)
        self.assertTrue(ledger.blocked_by_reservations('child', 30, .3))
        ledger.settle(reservation, 10, .1)
        ledger.reserve('child', 30, .3)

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
