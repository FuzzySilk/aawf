import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aawf import Decision, Usage
from aawf.budgets import BudgetExceeded
from aawf.store import Store
from examples import live_worker_recovery as trial
from tests.test_lead_recovery_trial import TrialControl


class MixedControl(TrialControl):
    def __init__(self, outcomes=('negative','partial'), omit=False, wrong_final=False, unaccounted=False):
        super().__init__(); self.outcomes=outcomes; self.omit=omit
        self.wrong_final=wrong_final; self.unaccounted=unaccounted

    async def next(self, context, limit):
        role=context['agent']['role']; last=context['last_result']; step=context['agent']['step']
        if role=='verifier': return await super().next(context,limit)
        self.calls+=1
        if role=='worker':
            index=context['exploration']['assignment']['approach_index']; outcome=self.outcomes[index]
            if self.unaccounted and index==1: return Decision('report_blocker',{'reason':'Unfinished investigation'})
            plan=outcome in ('candidate','negative'); note=outcome=='partial'
            if step==0 and (plan or note):
                content={'starts':trial.trial.schedule.REFERENCE if outcome=='candidate' else trial.trial.probe.seed_starts(),
                         'summary':'Scripted local control, not live work.'} if plan else 'Untrusted partial hypothesis: smoke at 11 may be safe. Must check dependencies.'
                return Decision('publish_artifact',{'type':'deployment_plan' if plan else 'observation',
                    'title':'Worker evidence','content':content},Usage(1,1,.001))
            if plan and step==1: return Decision('check_candidate',{'artifact_id':last['id']},Usage(1,1,.001))
            if step==(2 if plan else 1 if note else 0):
                refs=[last['artifact_id']] if plan else [last['id']] if note else []
                return Decision('publish_artifact',{'type':'investigation_report','title':'Worker account',
                    'content':{'outcome':outcome,'work_performed':'Scripted investigation of assigned approach.',
                        'findings':['Checked result retained; partial claims remain hypotheses.'],
                        'limitations':['This branch may not solve the whole task.'],'next_steps':['Inspect evidence and decide whether further work is needed.']},
                    'evidence':refs},Usage(1,1,.001))
            return Decision('complete_agent',{'summary':'Investigation accounted','artifacts':[last['id']]},Usage(1,1,.001))
        active_workers=[a['id'] for a in context['agents'] if a['role']=='worker' and a['status'] in ('running','pending')]
        if active_workers: return Decision('wait',{'agent_ids':active_workers},Usage(1,1,.001))
        state=context['lead_recovery']; active=state['open_followup']; artifacts=context['artifact_index']
        if any(not s['report_id'] for s in state['sources']):
            return Decision('complete_agent',{'summary':'Cannot erase missing report','artifacts':[]},Usage(1,1,.001))
        reports=[s['report_id'] for s in state['sources']]
        decision=next((a for a in artifacts if a['type']=='recovery_decision'),None)
        closure=next((a for a in artifacts if a['type']=='recovery_result'),None)
        final=next((a for a in artifacts if a['title']=='Final mixed schedule'),None)
        if not decision:
            source=next((s for s in state['sources'] if s['outcome']=='candidate'),state['sources'][0])
            reuse=source['outcome']=='candidate'
            return Decision('choose_recovery',{'worker_id':source['worker_id'],'state_token':source['state_token'],
                'choice':'reuse_evidence' if reuse else 'lead_followup','reason':'Inspect contributions, not outcome labels as truth',
                'change':'Reuse checked evidence' if reuse else 'Check a valid schedule despite incomplete branches',
                'expected_result':'Checked lead synthesis','max_actions':0 if reuse else 4},Usage(1,1,.001))
        if active and active['used_actions']:
            draft=next(a for a in artifacts if a['title']=='Follow-up mixed schedule')
            return Decision('finish_followup',{'decision_id':active['decision_id'],'outcome':'findings',
                'summary':'Checked revised schedule rejects unsupported smoke-at-11 hypothesis.','evidence':[draft['id']]},Usage(1,1,.001))
        if active or not final:
            refs=[decision['id']] if active else [reports[0]] if self.omit else reports
            if closure: refs=[*refs,closure['id']]
            starts=trial.trial.probe.seed_starts() if self.wrong_final and not active else trial.trial.schedule.REFERENCE
            return Decision('submit_candidate',{'title':'Follow-up mixed schedule' if active else 'Final mixed schedule',
                'content_json':json.dumps({'starts':starts,'summary':'Smoke moves to 12; reject unsupported earlier hypothesis. Inspection only.'}),
                'repair':None,'evidence':refs},Usage(1,1,.001))
        status=next(r['status'] for r in context['verification_status'] if r['artifact_id']==final['id'])
        action,args=('request_verification',{'artifact_id':final['id']}) if status=='unreviewed' else (
            ('complete_agent',{'summary':'Mixed outcomes retained and reviewed','artifacts':[final['id']]}) if status=='passed' else ('wait',{}))
        return Decision(action,args,Usage(1,1,.001))


class LiveWorkerControls(unittest.IsolatedAsyncioTestCase):
    async def invoke(self, provider, count=30, cap=1):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            path=Path(folder)/'trial'
            result=await asyncio.wait_for(trial.run(SimpleNamespace(live=True,max_cost=cap,max_live_calls=count,output=path),provider),30)
            s=Store.readonly(path/'trace.sqlite'); events=s.events(json.loads((path/'result.json').read_text())['task_id']); s.close()
            return result,events

    async def test_varied_outcomes_recover_without_every_worker_solving(self):
        for outcomes in [('negative','partial'),('inconclusive','blocked'),('partial','partial')]:
            with self.subTest(outcomes=outcomes):
                result,events=await self.invoke(MixedControl(outcomes))
                self.assertTrue(result['final_accepted'] and result['worker_evidence_retained'])
                self.assertCountEqual([a['outcome'] for a in result['worker_outcomes']],outcomes)
                self.assertEqual(result['closed_followup_outcomes'],['findings'])
                self.assertTrue(result['cost_reconciled'] and result['audit_intact'])
                self.assertEqual(result['worker_peer_messages'],0) # No invented influence.
                self.assertGreater(result['model_requests_by_role']['worker'],0)
                self.assertEqual(sum(e['event_type']=='AGENT_SPAWNED' for e in events),3)

    async def test_candidate_plus_negative_can_reuse_without_forced_followup(self):
        result,_=await self.invoke(MixedControl(('candidate','negative')))
        self.assertTrue(result['final_accepted']); self.assertEqual(result['recovery_choices'],['reuse_evidence'])
        self.assertEqual(result['closed_followup_outcomes'],[])

    async def test_omitted_report_and_invalid_final_cannot_pass(self):
        for changes in ({'omit':True},{'wrong_final':True},{'unaccounted':True}):
            with self.subTest(changes=changes):
                result,_=await self.invoke(MixedControl(**changes))
                self.assertFalse(result['final_accepted'])
                self.assertTrue(result['audit_intact'] and result['cost_reconciled'])

    async def test_call_and_dollar_limits_stop_before_extra_provider_calls(self):
        provider=MixedControl(); result,_=await self.invoke(provider,count=2)
        self.assertEqual(provider.calls,2); self.assertEqual(result['model_calls'],2)
        self.assertEqual(result['framework_status'],'paused'); self.assertEqual(result['uncertain_calls'],0)
        provider=MixedControl(); result,_=await self.invoke(provider,cap=.001)
        self.assertEqual(provider.calls,0); self.assertEqual(result['accounted_cost_usd'],0)

    async def test_preflight_needs_no_key_and_output_cannot_be_reused(self):
        with patch.object(trial,'openai_settings',side_effect=AssertionError('credentials')), contextlib.redirect_stdout(io.StringIO()):
            r=await trial.run(SimpleNamespace(live=False))
            self.assertEqual(r['api_calls'],0); self.assertFalse(r['forced_worker_outcomes'])
            with tempfile.TemporaryDirectory() as folder:
                with self.assertRaises(ValueError):
                    await trial.run(SimpleNamespace(live=True,max_cost=1,max_live_calls=30,output=Path(folder)))

    async def test_last_call_slot_is_shared_across_workers(self):
        class Selected:
            calls=0
            def estimate(self,*args): return Usage(1,1,.01)
            async def next(self,*args): self.calls+=1; await asyncio.sleep(0); return Decision('read_workspace')
        selected=Selected(); router=trial.BoundedProvider(selected,1)
        router.controller=SimpleNamespace(agents={'a':object(),'b':object()},emit=lambda *a:None)
        contexts=[{'agent':{'id':id_,'role':'worker'}} for id_ in ('a','b')]
        for c in contexts: router.estimate(c,100)
        result=await asyncio.gather(*(router.next(c,100) for c in contexts))
        self.assertEqual(selected.calls,1); self.assertEqual(result[1].usage,Usage())
        with self.assertRaises(BudgetExceeded): router.estimate(contexts[0],100)
