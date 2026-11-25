import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aawf import Controller, Decision, Usage
from aawf.budgets import BudgetExceeded
from aawf.continuation import restore_controller, task_from_dict
from aawf.diagnostics import CompletionDenied
from aawf.providers import ProviderError
from aawf.recovery_finalization import require, requirements, validate
from aawf.store import Store, canonical
from examples import continue_worker_trial as continuation
from examples import live_worker_recovery as runner
from tests.test_failed_approach import InvestigationControl
from tests import test_lead_recovery as helpers
from tests.test_lead_recovery import choice, task


class FinalizationGateTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = helpers.LeadRecoveryTests.asyncSetUp
    asyncTearDown = helpers.LeadRecoveryTests.asyncTearDown
    controller = helpers.LeadRecoveryTests.controller
    actors = helpers.LeadRecoveryTests.actors
    publish_report = helpers.LeadRecoveryTests.publish_report
    account = helpers.LeadRecoveryTests.account
    publish = helpers.LeadRecoveryTests.publish
    close = helpers.LeadRecoveryTests.close

    async def setup_closed(self):
        base = task()
        c, lead, workers = await self.actors(replace(base, context={**base.context, 'recovery_finalization': {'version': 1}}))
        sources = [await self.account(c, w) for w in workers]
        decision = await self.publish(c, lead, choice(sources[0]), [sources[0]['report_id']])
        draft = c._publish(lead, 'answer', 'Follow-up draft', 'Evidence', evidence=[s['report_id'] for s in sources])
        closure = await self.close(c, lead, decision, [draft['id']], 'findings')
        return c, lead, draft, closure

    async def test_review_and_completion_reject_old_draft_before_spawning(self):
        c, lead, draft, closure = await self.setup_closed()
        before = len(c.agents)
        with self.assertRaisesRegex(CompletionDenied, 'separate lead final'):
            await c._verify(lead, draft['id'])
        with self.assertRaisesRegex(CompletionDenied, 'separate lead final'):
            await c._complete(lead, 'Claim completion', [draft['id']])
        self.assertEqual(len(c.agents), before)
        self.assertIsNone(c.final)
        self.assertEqual(requirements(c)['required_closure_ids'], [closure['id']])

    async def test_missing_closure_fails_transitive_retention_passes_and_needs_review(self):
        c, lead, draft, closure = await self.setup_closed()
        bad = c._publish(lead, 'answer', 'Missing closure', 'New', evidence=[draft['id']])
        with self.assertRaises(CompletionDenied): require(c, lead, [bad['id']])
        note = c._publish(lead, 'note', 'Provenance', 'Retain closure', evidence=[closure['id']])
        final = c._publish(lead, 'answer', 'Final', 'New', evidence=[note['id']])
        require(c, lead, [final['id']])
        self.assertFalse(c._verified(final['id']))
        self.assertTrue(c._verify(lead, final['id'])['agent_id'])

    async def test_all_closed_results_required_and_no_forced_duplicate_for_reuse(self):
        c, lead, draft, closure = await self.setup_closed()
        source = c.lead_recovery.source(next(a.id for a in c.agents.values() if a.role == 'worker'))
        decision = await self.publish(c, lead, {**choice(source), 'reason': 'A different bounded investigation'}, [source['report_id']])
        second = await self.close(c, lead, decision)
        incomplete = c._publish(lead, 'answer', 'Incomplete history', 'New', evidence=[closure['id']])
        with self.assertRaises(CompletionDenied): require(c, lead, [incomplete['id']])
        good = c._publish(lead, 'answer', 'Both closures', 'New', evidence=[closure['id'], second['id']])
        require(c, lead, [good['id']])
        c.task.context.pop('recovery_finalization')
        require(c, lead, [draft['id']])  # Historical opt-out behavior is preserved.
        base = task()
        c2, lead2, _ = await self.actors(replace(base, context={**base.context, 'recovery_finalization': {'version': 1}}))
        plain = c2._publish(lead2, 'answer', 'Ordinary candidate', 'No follow-up')
        require(c2, lead2, [plain['id']])

    async def test_invalid_policy_and_continuation_cannot_remove_it(self):
        for value in (True, {}, {'version': True}, {'version': 2}, {'version': 1, 'extra': 1}):
            with self.subTest(value=value), self.assertRaises(ValueError): validate(value)
        c, _, _, _ = await self.setup_closed()
        from dataclasses import asdict
        state = {'task': asdict(c.task)}
        changed = task_from_dict(state['task']); changed.context.pop('recovery_finalization')
        new = Controller(changed, None, c.store)
        with self.assertRaisesRegex(ValueError, 'same recovery finalization'):
            restore_controller(new, state, changed.budget)


class LegacyInterrupted(InvestigationControl):
    failed = False

    def estimate(self, context, limit):
        if self.failed: raise BudgetExceeded('Saved test boundary')
        return super().estimate(context, limit)

    async def next(self, context, limit):
        role = context['agent']['role']
        if role == 'verifier' and context['agent']['step'] == 1:
            self.failed = True
            raise ProviderError('Test unknown transport', code='transport')
        if role == 'lead' and any(a['type'] == 'recovery_result' for a in context['artifact_index']):
            draft = next(a for a in context['artifact_index'] if a['title'] == 'Follow-up mixed schedule')
            status = next(r['status'] for r in context['verification_status'] if r['artifact_id'] == draft['id'])
            return Decision('request_verification', {'artifact_id': draft['id']}, Usage(1, 1, .001)) if status == 'unreviewed' else Decision('wait', {}, Usage(1, 1, .001))
        result = await super().next(context, limit)
        if role == 'lead' and result.action == 'submit_candidate':
            result.arguments['evidence'] += [s['report_id'] for s in context['lead_recovery']['sources']]
        return result


class FinishWithNewFinal(InvestigationControl):
    def __init__(self, old_reviewer, block_new=False):
        super().__init__(); self.old_reviewer = old_reviewer; self.seen = []; self.block_new = block_new

    async def next(self, context, limit):
        self.seen.append((context['agent']['id'], context['agent']['role']))
        assert context['agent']['role'] != 'worker'
        if self.block_new and context['agent']['role'] == 'verifier' and context['agent']['id'] != self.old_reviewer:
            return Decision('report_blocker', {'reason': 'New independent review could not finish'}, Usage(1, 1, .001))
        if context['last_result'] and context['last_result'].get('continuation'):
            context = {**context, 'last_result': context['last_result']['previous_result']}
        if context['agent']['role'] == 'lead':
            reviewer = next(a for a in context['agents'] if a['id'] == self.old_reviewer)
            if reviewer['status'] != 'completed': return Decision('wait', {'agent_ids': [self.old_reviewer]}, Usage(1, 1, .001))
        return await super().next(context, limit)


class RecoveryContinuationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.path = Path(self.tmp.name)/'trial'
        self.quiet = contextlib.redirect_stdout(io.StringIO()); self.quiet.__enter__()
        def legacy_replace(base, **changes):
            value = replace(base, **changes)
            if hasattr(value, 'context'): value.context.pop('recovery_finalization', None)
            return value
        with patch.object(runner, 'replace', side_effect=legacy_replace):
            self.before = await asyncio.wait_for(runner.run(SimpleNamespace(live=True, profile='failed-approach',
                max_cost=1, max_live_calls=30, output=self.path), LegacyInterrupted()), 30)
        self.state, _, _, self.facts = continuation.prepare(self.path, 1.5)
        self.args = SimpleNamespace(directory=self.path, live=True, max_cost=1.5, request_timeout=90, max_live_calls=10)

    async def asyncTearDown(self):
        self.quiet.__exit__(None, None, None); self.tmp.cleanup()

    def events(self):
        s = Store.readonly(self.path/'trace.sqlite')
        try: return s.events(self.facts['task_id'])
        finally: s.close()

    async def test_saved_review_preserved_new_exact_review_and_no_worker_rerun(self):
        self.assertTrue(self.facts['requires_new_final'])
        before = self.events(); provider = FinishWithNewFinal(self.facts['reviewer_id'])
        result = await asyncio.wait_for(continuation.run(self.args, provider), 30)
        self.assertTrue(result['final_accepted'] and result['audit_intact'] and result['cost_reconciled'])
        self.assertEqual(result['uncertain_calls'], self.before['uncertain_calls'])
        self.assertEqual(self.events()[:len(before)], before)
        self.assertEqual(result['model_requests_by_role']['worker'], self.before['model_requests_by_role']['worker'])
        s = Store.readonly(self.path/'trace.sqlite')
        try:
            reviews = s.records(self.facts['task_id'], 'verification')
            saved = s.records(self.facts['task_id'], 'checkpoint')[-1]
            workers = [a for a in saved['agents'] if a['role'] == 'worker']
            old_workers = [a for a in self.state['agents'] if a['role'] == 'worker']
            self.assertEqual(workers, old_workers)
            self.assertEqual(len(reviews), 2)
            self.assertEqual(reviews[0]['artifact_id'], self.facts['target_id'])
            self.assertNotEqual(reviews[1]['artifact_id'], self.facts['target_id'])
            self.assertNotEqual(reviews[0]['author'], reviews[1]['author'])
        finally: s.close()
        self.assertTrue((self.path/'continuations/0001/before/assessment.json').exists())
        self.assertEqual(sum(e['event_type'] == 'RECOVERY_FINALIZATION_ENABLED' for e in self.events()), 1)

    async def test_preflight_readonly_cap_zero_extra_calls_and_preserved_policy(self):
        before = canonical(self.events())
        with patch.object(continuation, 'openai_settings', side_effect=AssertionError('credentials')):
            await continuation.run(SimpleNamespace(**(vars(self.args) | {'live': False})))
        self.assertEqual(canonical(self.events()), before)
        self.args.max_live_calls = 1
        result = await continuation.run(self.args, FinishWithNewFinal(self.facts['reviewer_id']))
        self.assertLessEqual(sum(result['finalization']['session_calls_by_role'].values()), 1)
        self.assertFalse(result['final_accepted'])
        from aawf.continuation import load_checkpoint
        s = Store.readonly(self.path/'trace.sqlite')
        try: state = load_checkpoint(s, self.facts['task_id'])
        finally: s.close()
        self.assertEqual(state['task']['context']['recovery_finalization'], {'version': 1})
        _, _, _, facts = continuation.prepare(self.path, 1.5)
        self.assertEqual(facts['prior_calls_by_role']['worker'], self.facts['prior_calls_by_role']['worker'])

    async def test_old_passing_review_cannot_approve_new_unreviewed_final(self):
        result = await asyncio.wait_for(continuation.run(self.args,
            FinishWithNewFinal(self.facts['reviewer_id'], block_new=True)), 30)
        self.assertFalse(result['final_accepted'])
        s = Store.readonly(self.path/'trace.sqlite')
        try: reviews = s.records(self.facts['task_id'], 'verification')
        finally: s.close()
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]['verdict'], 'passed')
        self.assertEqual(reviews[0]['artifact_id'], self.facts['target_id'])
