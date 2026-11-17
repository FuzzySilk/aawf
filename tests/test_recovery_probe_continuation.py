import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aawf import Decision, Usage
from aawf.store import Store, canonical
from examples import lead_recovery_trial as trial
from examples import continue_recovery_probe as resume
from examples import swarm_schedule as schedule


class Source:
    def __init__(self): self.calls = 0
    def estimate(self, context, limit): return Usage(10, 10, .01)
    async def next(self, context, limit):
        self.calls += 1
        if self.calls == 2:
            s = next(s for s in context['lead_recovery']['sources'] if s['outcome'] == 'negative')
            return Decision('choose_recovery', {'worker_id':s['worker_id'],'state_token':s['state_token'],
                'choice':'lead_followup','reason':'Inspect failed seed','change':'Repair timing',
                'expected_result':'Checked schedule','max_actions':4}, Usage(1,1,.001))
        return Decision('read_workspace', {'query':'' if self.calls == 1 else 'several IDs as one query'}, Usage(1,1,.001))


class Continue:
    def __init__(self, unaffordable=False): self.calls = 0; self.unaffordable = unaffordable
    def estimate(self, context, limit): return Usage(10, 10, 1 if self.unaffordable else .01)
    async def next(self, context, limit):
        self.calls += 1
        assert context['agent']['role'] == 'lead'
        active = context['lead_recovery']['open_followup']
        if self.calls == 1:
            return Decision('read_artifacts', {'artifact_ids':[s['report_id'] for s in context['lead_recovery']['sources']]}, Usage(1,1,.001))
        if self.calls == 2:
            assert len(context['last_result']['artifacts']) == 2
            return Decision('submit_candidate', {'title':'Resumed repaired schedule',
                'content_json':json.dumps({'starts':schedule.REFERENCE,'summary':'Smoke moves to 12; inspection only.'}),
                'repair':None, 'evidence':[active['decision_id']]}, Usage(1,1,.001))
        assert context['last_result']['check']['passed']
        return Decision('finish_followup', {'decision_id':active['decision_id'],'outcome':'findings',
            'summary':'New candidate passed its check','evidence':[context['last_result']['artifact_id']]}, Usage(1,1,.001))


class ProbeContinuationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.path = Path(self.tmp.name)
        with contextlib.redirect_stdout(io.StringIO()):
            self.first = await trial.run(SimpleNamespace(live=True, simple_recovery=True,
                max_live_lead_calls=3, max_cost=.5, output=self.path), Source())

    async def asyncTearDown(self): self.tmp.cleanup()

    async def test_readonly_preflight_then_cumulative_continuation_without_restarting_workers(self):
        old_result = (self.path/'result.json').read_bytes()
        state, _, _, facts = resume.prepare(self.path)
        store = Store.readonly(self.path/'trace.sqlite')
        original_events = store.events(state['id']); store.close()
        with patch.object(resume, 'openai_settings', side_effect=AssertionError('credentials')), contextlib.redirect_stdout(io.StringIO()):
            ready = await resume.run(SimpleNamespace(directory=self.path, live=False, additional_lead_calls=3))
        self.assertEqual(ready['prior_live_lead_calls'], 3)
        self.assertEqual(ready['open_followup']['used_actions'], 1)
        self.assertEqual((self.path/'result.json').read_bytes(), old_result)
        self.assertEqual(canonical(resume.prepare(self.path)[0]), canonical(state))
        provider = Continue()
        with contextlib.redirect_stdout(io.StringIO()):
            result = await resume.run(SimpleNamespace(directory=self.path, live=True, additional_lead_calls=3), provider)
        self.assertEqual(provider.calls, 3)
        self.assertEqual(result['framework_status'], 'paused')
        self.assertEqual(result['focused_probe']['cumulative_live_lead_calls'], 6)
        self.assertEqual(result['focused_probe']['passing_lead_candidates'], 1)
        self.assertEqual(result['focused_probe']['closed_followups_with_findings'], 1)
        self.assertAlmostEqual(result['accounted_cost_usd'], .006)
        self.assertAlmostEqual(result['focused_probe']['session_cost_usd'], .003)
        self.assertFalse(result['final_accepted']); self.assertEqual(result['model_requests_by_role']['verifier'], 0)
        self.assertTrue(result['cost_reconciled'] and result['audit_intact'])
        store = Store.readonly(self.path/'trace.sqlite')
        events = store.events(state['id']); store.close()
        self.assertEqual(events[:len(original_events)], original_events)
        self.assertEqual(sum(e['event_type']=='AGENT_SPAWNED' for e in events), 2)
        self.assertEqual((self.path/'continuations/0001/before/result.json').read_bytes(), old_result)
        self.assertEqual(resume.prepare(self.path)[3]['worker_ids'], facts['worker_ids'])
        self.assertFalse((self.path/'lead_recovery_continuation.lock').exists())

    async def test_unauthorized_limit_reduction_and_locked_run_fail_before_calls(self):
        with self.assertRaises(ValueError): resume.prepare(self.path, .4)
        provider = Continue(); lock = self.path/'lead_recovery_continuation.lock'; lock.touch()
        with self.assertRaises(FileExistsError):
            await resume.run(SimpleNamespace(directory=self.path, live=True, additional_lead_calls=3), provider)
        self.assertEqual(provider.calls, 0); self.assertTrue(lock.exists())

    async def test_budget_reservation_refuses_call_without_charging_or_restarting(self):
        provider = Continue(unaffordable=True)
        with contextlib.redirect_stdout(io.StringIO()):
            result = await resume.run(SimpleNamespace(directory=self.path, live=True, additional_lead_calls=3), provider)
        self.assertEqual(provider.calls, 0)
        self.assertEqual(result['accounted_cost_usd'], self.first['accounted_cost_usd'])
        self.assertEqual(result['focused_probe']['session_live_lead_calls'], 0)

    async def test_unclean_trace_is_rejected(self):
        state = resume.prepare(self.path)[0]
        store = Store(self.path/'trace.sqlite'); store.event(state['id'], 'UNCLEAN_TEST', {}); store.close()
        with self.assertRaisesRegex(ValueError, 'cleanly'): resume.prepare(self.path)
