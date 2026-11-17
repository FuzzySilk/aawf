import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

from aawf import Decision, Usage
from aawf.budgets import BudgetExceeded
from aawf.providers import ProviderError
from aawf.store import Store, canonical
from examples import continue_recovery_probe as resume
from tests.test_lead_recovery_trial import TrialControl
from tests import test_recovery_probe_continuation as fixtures


class Finalize(TrialControl):
    def __init__(self, reject=False, omit_report=False):
        super().__init__(); self.reject = reject; self.omit_report = omit_report

    async def next(self, context, limit):
        if context['agent']['role'] == 'verifier' and isinstance(context['last_result'],dict) and context['last_result'].get('continuation'):
            context={**context,'last_result':context['last_result']['previous_result']}
        d = await super().next(context, limit)
        if context['agent']['role'] == 'lead' and d.action == 'publish_artifact':
            args = d.arguments
            evidence = args['evidence'][:1] if self.omit_report else args['evidence']
            return replace(d, action='submit_candidate', arguments={'title':args['title'],
                'content_json':json.dumps(args['content']), 'repair':None, 'evidence':evidence})
        if self.reject and d.action == 'verification_report':
            return replace(d, arguments={**d.arguments, 'verdict':'failed',
                'criterion_checks': [{**r, 'status':'failed'} for r in d.arguments['criterion_checks']]})
        return d


class FinalizationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await fixtures.ProbeContinuationTests.asyncSetUp(self)
        with contextlib.redirect_stdout(io.StringIO()):
            await resume.run(SimpleNamespace(directory=self.path, live=True, additional_lead_calls=3), fixtures.Continue())

    asyncTearDown = fixtures.ProbeContinuationTests.asyncTearDown

    async def invoke(self, provider, count=8):
        with contextlib.redirect_stdout(io.StringIO()):
            return await asyncio.wait_for(resume.run(SimpleNamespace(directory=self.path, live=True,
                finalize=True, max_live_calls=count), provider), 20)

    async def test_readonly_preflight_and_exact_final_review_preserve_workers_and_costs(self):
        before = resume.prepare(self.path)[0]
        with patch.object(resume, 'openai_settings', side_effect=AssertionError('credentials')), contextlib.redirect_stdout(io.StringIO()):
            ready = await resume.run(SimpleNamespace(directory=self.path, live=False, finalize=True, max_live_calls=8))
        self.assertTrue(ready['paid_verifier_enabled']); self.assertEqual(ready['session_live_call_cap'], 8)
        self.assertEqual(canonical(before), canonical(resume.prepare(self.path)[0]))
        provider = Finalize(); result = await self.invoke(provider)
        self.assertTrue(result['final_accepted'] and result['independent_review_passed'] and result['recovery_evidence_retained'])
        self.assertEqual(result['finalization']['session_live_calls_by_role']['verifier'], 2)
        self.assertLessEqual(provider.calls, 8)
        self.assertAlmostEqual(result['accounted_cost_usd'], .006 + .001 * provider.calls)
        self.assertTrue(result['cost_reconciled'] and result['audit_intact'])
        s = Store.readonly(self.path/'trace.sqlite')
        agents=s.records(before['id'],'agent'); reports=s.records(before['id'],'verification')
        events=s.events(before['id']); s.close()
        final=json.loads((self.path/'result.json').read_text())['evidence'][0]
        self.assertEqual(reports[-1]['artifact_id'], final)
        self.assertEqual(sum(a['role']=='worker' for a in agents),2)
        self.assertNotEqual(reports[-1]['author'], before['root_id'])
        self.assertEqual(sum(e['event_type']=='RECOVERY_CANDIDATE_SUBMITTED' for e in events),2)
        self.assertTrue((self.path/'continuations/0002/before/result.json').exists())

    async def test_one_call_boundary_pauses_then_resumes_without_duplicate_publication(self):
        first = await self.invoke(Finalize(), 1)
        self.assertEqual(first['framework_status'], 'paused')
        self.assertEqual(first['finalization']['session_live_calls'],1)
        self.assertFalse(first['final_accepted']); self.assertEqual(first['uncertain_calls'],0)
        second = await self.invoke(Finalize(), 8)
        self.assertTrue(second['final_accepted']); self.assertTrue(second['cost_reconciled'])

    async def test_rejected_review_cannot_become_acceptance(self):
        result = await self.invoke(Finalize(reject=True))
        self.assertFalse(result['final_accepted']); self.assertFalse(result['independent_review_passed'])
        self.assertLessEqual(result['finalization']['session_live_calls'],8)
        self.assertTrue(result['cost_reconciled'] and result['audit_intact'])

    async def test_mid_review_pause_resumes_same_verifier_and_keeps_evidence(self):
        first=await self.invoke(Finalize(),3)
        self.assertFalse(first['final_accepted']); self.assertEqual(first['finalization']['session_live_calls'],3)
        state=resume.prepare(self.path)[0]
        reviewers=[a for a in state['agents'] if a['role']=='verifier']
        self.assertEqual(len(reviewers),1)
        second=await self.invoke(Finalize(),8)
        self.assertTrue(second['final_accepted'])
        s=Store.readonly(self.path/'trace.sqlite')
        agents=s.records(state['id'],'agent'); s.close()
        self.assertEqual([a['id'] for a in agents if a['role']=='verifier'],[reviewers[0]['id']])

    async def test_missing_worker_evidence_fails_even_with_positive_review(self):
        result = await self.invoke(Finalize(omit_report=True))
        self.assertFalse(result['final_accepted'])
        self.assertTrue(result['cost_reconciled'] and result['audit_intact'])

    async def test_provider_failure_usage_is_charged_without_retry(self):
        class Failure(Finalize):
            async def next(self, context, limit):
                self.calls += 1
                raise ProviderError('fixture', usage=Usage(2,2,.001), code='invalid_action', retryable=True)
        provider=Failure(); result=await self.invoke(provider)
        self.assertEqual(provider.calls,1); self.assertEqual(result['framework_status'],'failed')
        self.assertAlmostEqual(result['accounted_cost_usd'],.007)
        self.assertEqual(result['uncertain_calls'],0); self.assertTrue(result['cost_reconciled'])

    async def test_explicit_cap_and_closed_checked_recovery_required(self):
        with self.assertRaises(ValueError):
            await resume.run(SimpleNamespace(directory=self.path, live=False, finalize=True))
        with self.assertRaises(ValueError):
            await resume.run(SimpleNamespace(directory=self.path, live=False, finalize=False, max_live_calls=8, additional_lead_calls=3))
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            path=Path(folder)
            await resume.trial.run(SimpleNamespace(live=True,simple_recovery=True,max_live_lead_calls=3,
                max_cost=.5,output=path), fixtures.Source())
            with self.assertRaisesRegex(ValueError,'closed follow-up'): resume.prepare(path,finalize=True)


class SharedCallLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_roles_cannot_exceed_one_shared_slot(self):
        class Selected:
            calls=0
            def estimate(self, context, limit): return Usage(1,1,.01)
            async def next(self, context, limit):
                self.calls+=1; await asyncio.sleep(0)
                return Decision('read_workspace',{},Usage(1,1,.001))
        selected=Selected(); router=resume.FinalizationProvider(selected,1)
        router.controller=SimpleNamespace(agents={'a':object(),'b':object()},emit=lambda *args:None)
        contexts=[{'agent':{'role':role,'id':id_}} for role,id_ in [('lead','a'),('verifier','b')]]
        for c in contexts: router.estimate(c,10)
        decisions=await asyncio.gather(*(router.next(c,10) for c in contexts))
        self.assertEqual(selected.calls,1); self.assertEqual(router.total_calls,1)
        self.assertEqual(decisions[1].usage,Usage())
        for c in contexts:
            with self.assertRaises(BudgetExceeded): router.estimate(c,10)
        with self.assertRaises(BudgetExceeded):
            resume.FinalizationProvider(selected,2).estimate({'agent':{'role':'worker'}},10)
