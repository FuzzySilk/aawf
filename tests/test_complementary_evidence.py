import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from aawf import Decision, Usage
from examples import complementary_evidence as peer
from examples import live_worker_recovery as runner
from tests.test_live_worker_recovery import MixedControl
from tests.validation_fixtures import inspection_checks


def chain_fixture():
    finding={'id':'finding','author':'auditor','type':'constraint_finding','evidence':[],
        'content':{'rule':'maintenance','job':'smoke','related_job':None,'explanation':'Smoke overlaps [12,13).'}}
    before={'id':'before','author':'builder','type':'deployment_plan','evidence':[],
        'content':{'starts':peer.schedule.REFERENCE,'summary':'Proposal misses maintenance'}}
    after={'id':'after','author':'builder','type':'deployment_plan','evidence':['finding'],
        'content':{'starts':peer.REFERENCE,'summary':'Smoke moves to 13 for app maintenance'}}
    final={'id':'final','author':'lead','type':'deployment_plan','content':after['content'],'evidence':['after']}
    specs=[('ARTIFACT_CREATED','builder',{'record':before}),('ARTIFACT_CREATED','auditor',{'record':finding}),
        ('CANDIDATE_CHECK_COMPLETED','auditor',{'record':{'artifact_id':'finding','author':'auditor','passed':True}}),
        ('MESSAGE_SENT','auditor',{'record':{'id':'message','from':'auditor','to':'builder','artifact_refs':['finding']}}),
        ('MESSAGES_DELIVERED','builder',{'ids':['message']}),('PEER_EVIDENCE_READ','builder',{'artifact_ids':['finding']}),
        ('ARTIFACT_CREATED','builder',{'record':after}),
        ('CANDIDATE_CHECK_COMPLETED','builder',{'record':{'artifact_id':'after','author':'builder','passed':True}}),
        ('ARTIFACT_CREATED','lead',{'record':final})]
    events=[{'event_id':str(i),'event_type':kind,'agent_id':agent,'payload':payload} for i,(kind,agent,payload) in enumerate(specs)]
    return events,[{'id':id_,'role':'worker'} for id_ in ('builder','auditor')],[before,finding,after,final],['final']


class PeerMetricsTests(unittest.TestCase):
    def test_checked_retained_revision_and_confirmation_are_distinct(self):
        data=chain_fixture(); rows=peer.peer_chains(*data)
        self.assertEqual(rows[0]['observed_relation'],'revision_addresses_finding')
        data[2][0]['content']['starts']=peer.REFERENCE
        self.assertEqual(peer.peer_chains(*data)[0]['observed_relation'],'confirmation_or_other_change')

    def test_every_stage_is_required_and_ordered(self):
        for index in range(8):
            if index==0: continue # A previous proposal is optional; classification changes.
            data=chain_fixture(); del data[0][index]
            with self.subTest(index=index): self.assertEqual(peer.peer_chains(*data),[])
        data=chain_fixture(); data[0][4],data[0][5]=data[0][5],data[0][4]
        self.assertEqual(peer.peer_chains(*data),[])
        data=chain_fixture(); data[0][2],data[0][3]=data[0][3],data[0][2]
        self.assertEqual(peer.peer_chains(*data),[])

    def test_false_claims_unchecked_invalid_uncited_and_unretained_plans_do_not_count(self):
        for kind in ('false_finding','failed_finding','failed_plan','invalid_plan','no_citation','no_final','wrong_recipient'):
            data=chain_fixture(); events,agents,artifacts,finals=data
            if kind=='false_finding': artifacts[1]['content']['job']='warm'
            elif kind=='failed_finding': events[2]['payload']['record']['passed']=False
            elif kind=='failed_plan': events[7]['payload']['record']['passed']=False
            elif kind=='invalid_plan': artifacts[2]['content']['starts']=peer.schedule.REFERENCE
            elif kind=='no_citation': artifacts[2]['evidence']=[]
            elif kind=='no_final': finals.clear()
            else: events[3]['payload']['record']['to']='lead'
            with self.subTest(kind=kind): self.assertEqual(peer.peer_chains(*data),[])

    def test_constraint_contract_detects_maintenance_without_rejecting_touching_boundary(self):
        self.assertTrue(peer.preflight()['maintenance_omission_rejected'])
        self.assertEqual(peer.check('deployment_plan',{'starts':peer.REFERENCE,'summary':'Good'},peer.INPUTS),[])
        for starts in ({**peer.REFERENCE,'smoke':12},{**peer.REFERENCE,'cutover':16},{**peer.REFERENCE,'backup':True}):
            self.assertTrue(peer.check('deployment_plan',{'starts':starts,'summary':'Bad'},peer.INPUTS))


class ExchangeControl(MixedControl):
    async def next(self, context, limit):
        role=context['agent']['role']; step=context['agent']['step']; last=context['last_result']
        if role=='lead':
            d=await super().next(context,limit)
            if d.action=='submit_candidate':
                content={'starts':peer.REFERENCE,'summary':'Smoke 11 to 13 and cutover 14 to 15 accommodate maintenance. Audit confirms constraint; no causal benefit claimed.'}
                return replace(d,arguments={**d.arguments,'content_json':json.dumps(content)})
            return d
        if role=='verifier':
            self.calls+=1
            if step==0:
                assert not peer.check('deployment_plan',context['snapshot']['artifact']['content'],peer.INPUTS)
                return Decision('publish_artifact',{'type':'review_evidence','title':'Window inspection',
                    'content':'Recalculated app outage, dependencies, resources and deadline16.'},Usage(1,1,.001))
            return Decision('verification_report',{'verdict':'passed','findings':['Schedule and retained contributions inspected'],
                'evidence':[last['id']],'criterion_checks':inspection_checks(context['validation_requirements'],[last['id']])},Usage(1,1,.001))
        self.calls+=1
        index=context['exploration']['assignment']['approach_index']
        if index==1:
            if step==0:
                return Decision('publish_artifact',{'type':'constraint_finding','title':'App window counterexample',
                    'content':{'rule':'maintenance','job':'smoke','related_job':None,'explanation':'Baseline smoke [11,13) overlaps app outage [12,13).'}},Usage(1,1,.001))
            if step==1: return Decision('check_candidate',{'artifact_id':last['id']},Usage(1,1,.001))
            finding=next(a['id'] for a in context['artifact_index'] if a['type']=='constraint_finding')
            if step==2:
                recipient=next(a['id'] for a in context['agents'] if a['role']=='worker' and a['id']!=context['agent']['id'])
                return Decision('message_agent',{'agent_id':recipient,'message':'Checked maintenance counterexample; inspect before finalizing.','artifact_refs':[finding]},Usage(1,1,.001))
            report_step=3; outcome='partial'; evidence=[finding]
        else:
            if step in (0,4):
                refs=[] if step==0 else [next(a['id'] for a in context['artifact_index'] if a['type']=='constraint_finding')]
                return Decision('publish_artifact',{'type':'deployment_plan','title':'Initial proposal' if step==0 else 'Audit-confirmed proposal',
                    'content':{'starts':peer.REFERENCE,'summary':'Checked audit confirms existing maintenance handling; no invented revision.'},'evidence':refs},Usage(1,1,.001))
            if step in (1,5): return Decision('check_candidate',{'artifact_id':last['id']},Usage(1,1,.001))
            if step==2:
                return Decision('wait',{'agent_ids':[a['id'] for a in context['agents'] if a['role']=='worker' and a['id']!=context['agent']['id']]},Usage(1,1,.001))
            if step==3:
                return Decision('read_artifacts',{'artifact_ids':[a['id'] for a in context['artifact_index'] if a['type']=='constraint_finding']},Usage(1,1,.001))
            report_step=6; outcome='candidate'; evidence=[last['artifact_id']] if step==6 else []
        if step==report_step:
            return Decision('publish_artifact',{'type':'investigation_report','title':'Accounted contribution',
                'content':{'outcome':outcome,'work_performed':'Scripted complementary test.','findings':['Checked contribution retained.'],
                    'limitations':['Inspection only.'],'next_steps':['Lead synthesis.']},'evidence':evidence},Usage(1,1,.001))
        return Decision('complete_agent',{'summary':'Contribution accounted','artifacts':[last['id']]},Usage(1,1,.001))


class ComplementaryRunTests(unittest.IsolatedAsyncioTestCase):
    async def test_exchange_retained_through_independent_final_acceptance(self):
        with tempfile.TemporaryDirectory() as folder,contextlib.redirect_stdout(io.StringIO()):
            path=Path(folder)/'trial'
            result=await asyncio.wait_for(runner.run(SimpleNamespace(live=True,profile='complementary',max_cost=1,
                max_live_calls=35,output=path),ExchangeControl()),30)
        self.assertTrue(result['final_accepted'] and result['worker_evidence_retained'])
        self.assertTrue(result['peer_evidence_chain_observed'])
        self.assertFalse(result['causal_peer_benefit_established'])
        self.assertEqual(result['peer_evidence_chains'][0]['observed_relation'],'confirmation_or_other_change')
        self.assertCountEqual([r['outcome'] for r in result['worker_outcomes']],['candidate','partial'])
        self.assertTrue(result['audit_intact'] and result['cost_reconciled'])
