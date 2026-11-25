"""Lossless contract references and exact action results; no external API calls."""
import copy
import json
import unittest

from aawf.context import artifact_transport_context
from aawf.providers import OpenAIProvider
from aawf.store import canonical
from tests.test_swarm_efficiency import fixture_context


def contract_fixture():
    context = fixture_context()
    context['task']['acceptance_criteria'] = ['Exact acceptance. ' * 40]
    context['task']['constraints'] = ['Unicode constraint: café 字. ' * 25]
    context['snapshot']['task'] = context['task']['objective']
    context['validation_requirements'] = [
        {'id':'objective','text':context['task']['objective']},
        {'id':'acceptance_1','text':context['task']['acceptance_criteria'][0]},
        {'id':'constraint_1','text':context['task']['constraints'][0]}]
    review = {'id':'review', 'verdict':'failed', 'findings':['Do not discard this counterexample.'],
              'evidence':['artifact_evidence'], 'criterion_checks':[
                  {'criterion_id':'objective','criterion':context['task']['objective'],
                   'status':'failed','method':'inspection','rationale':'A concrete failure',
                   'evidence':['artifact_evidence'],'tool_event_ids':[]}]}
    context['verification_status'] = [
        {'artifact_id':'candidate','status':'failed','reports':[review],
         'active_verifier_ids':[],'paused_verifier_ids':[],
         'next_action':{'action':'publish_artifact','instruction':'Repair a new revision'}},
        {'artifact_id':'draft','status':'unreviewed','reports':[], 'active_verifier_ids':[],
         'paused_verifier_ids':[], 'review_evidence_for':None,
         'next_action':{'action':'request_verification','artifact_id':'draft'}},
        {'artifact_id':'review_notes','status':'unreviewed','reports':[],
         'review_evidence_for':'candidate','next_action':{'action':'read_workspace','query':'candidate'}}]
    return context


def resolve(context, path):
    parts = path.split('.')
    assert parts[0] == 'task'
    value = context['task']
    for part in parts[1:]:
        if '[' in part:
            field, index = part[:-1].split('[')
            value = value[field][int(index)]
        else:
            value = value[part]
    return value


class TransportTests(unittest.TestCase):
    def test_resumed_history_reuses_exact_metadata_and_wait_only(self):
        context = contract_fixture()
        objective = context['task']['objective']
        artifact = {'id': 'a', 'evidence': [], 'content': {'objective': objective}, 'objective': objective}
        wait = {'findings': 'pending evidence ' * 90}
        context['recent_history'] = [{'action': 'submit_candidate', 'result': {'artifact': artifact}},
                                     {'action': 'wait', 'result': wait}]
        context['last_result'] = {'continuation': True, 'previous_result': copy.deepcopy(wait)}
        original = copy.deepcopy(context)
        wire = artifact_transport_context(context)
        self.assertEqual(context, original)
        transported = wire['recent_history'][0]['result']['artifact']
        self.assertEqual(transported['objective_reference'], 'task.objective')
        self.assertEqual(transported['content'], artifact['content'])
        self.assertEqual(wire['last_result']['previous_result_reference'], 'recent_history[1].result')
        self.assertEqual(wire['recent_history'][1]['result'], wait)
        context['last_result']['previous_result']['findings'] += ' revised'
        self.assertIn('previous_result', artifact_transport_context(context)['last_result'])

    def test_small_requests_do_not_grow(self):
        context = {'task':{'objective':'Small','context':{'artifact_only':True}},
                   'agent':{'objective':'Small'}, 'verification_status':[
                       {'artifact_id':'draft','status':'unreviewed','reports':[],
                        'active_verifier_ids':[],'paused_verifier_ids':[],'review_evidence_for':None}]}
        self.assertIs(artifact_transport_context(context),context)

    def test_references_resolve_exactly_and_input_is_unchanged(self):
        context = contract_fixture()
        before = copy.deepcopy(context)
        wire = artifact_transport_context(context)
        self.assertEqual(context,before)
        self.assertEqual(wire['task'],context['task'])
        self.assertEqual(resolve(wire,wire['agent']['objective_reference']),context['agent']['objective'])
        self.assertEqual(resolve(wire,wire['snapshot']['task_reference']),context['snapshot']['task'])
        for old, new in zip(context['validation_requirements'],wire['validation_requirements']):
            self.assertEqual(old['id'],new['id'])
            self.assertEqual(old['text'].encode(),resolve(wire,new['text_reference']).encode())
        old = context['verification_status'][0]['reports'][0]
        new = wire['verification_status'][0]['reports'][0]
        self.assertEqual(old['findings'],new['findings'])
        self.assertEqual(old['evidence'],new['evidence'])
        self.assertEqual(old['criterion_checks'][0]['criterion'],resolve(wire,new['criterion_checks'][0]['criterion_reference']))
        for key in ('rationale','evidence','tool_event_ids','status','method','criterion_id'):
            self.assertEqual(old['criterion_checks'][0][key],new['criterion_checks'][0][key])
        self.assertLess(len(canonical(wire).encode()),len(canonical(context).encode()))

    def test_current_evidence_messages_errors_and_readiness_retained(self):
        context = contract_fixture()
        context['candidate_checks'] = {'synthesis_readiness':{'ready':False,'missing_artifact_ids':['missing']}}
        wire = artifact_transport_context(context)
        for key in ('last_result','recent_history','messages','recent_messages','candidate_checks'):
            self.assertEqual(context[key],wire[key])
        self.assertEqual(context['snapshot']['artifact'],wire['snapshot']['artifact'])
        self.assertEqual(context['recent_history'][-2]['result'],wire['recent_history'][-2]['result'])

    def test_only_exact_metadata_matches_not_body_or_similar_requirements(self):
        context = contract_fixture()
        context['agent']['objective'] += ' Different assignment.'
        context['validation_requirements'][0]['text'] += ' Additional requirement.'
        context['snapshot']['artifact']['content'] = context['task']['objective']
        wire = artifact_transport_context(context)
        self.assertEqual(wire['agent']['objective'],context['agent']['objective'])
        self.assertEqual(wire['validation_requirements'][0]['text'],context['validation_requirements'][0]['text'])
        self.assertEqual(wire['snapshot']['artifact']['content'],context['task']['objective'])

    def test_non_artifact_workflows_and_existing_reference_fields_unchanged(self):
        context = contract_fixture()
        context['agent']['objective_reference'] = 'preexisting metadata'
        wire = artifact_transport_context(context)
        self.assertEqual(wire['agent'],context['agent'])
        context['task']['context']['artifact_only'] = False
        self.assertIs(artifact_transport_context(context),context)

    def test_empty_fields_do_not_hide_review_state_or_note_relationship(self):
        context = contract_fixture()
        wire = artifact_transport_context(context)
        self.assertEqual(wire['verification_status'][0]['active_verifier_ids'],[])
        self.assertNotIn('reports',wire['verification_status'][1])
        self.assertEqual(wire['verification_status'][1]['next_action'],context['verification_status'][1]['next_action'])
        self.assertEqual(wire['verification_status'][2]['review_evidence_for'],'candidate')
        for state in ('passed','pending','paused','failed','unresolved'):
            with self.subTest(state=state):
                context['verification_status'][1]['status'] = state
                self.assertEqual(artifact_transport_context(context)['verification_status'][1],context['verification_status'][1])

    def test_native_result_and_schema_contract_stay_exact_and_reservation_covers_payload(self):
        context = contract_fixture()
        provider = OpenAIProvider(api_key='offline',model='offline',input_price=1,output_price=1)
        before = copy.deepcopy(context)
        payload = provider._payload(context,1024)
        self.assertEqual(context,before)
        self.assertEqual(json.loads(payload['input'][2]['output']),context['last_result'])
        user = json.loads(payload['input'][0]['content'])
        self.assertEqual(user['last_result']['result_reference'],'function_call_output')
        self.assertEqual(resolve(user,user['agent']['objective_reference']),context['agent']['objective'])
        self.assertEqual(provider.estimate(context,1024).input_tokens,len(canonical(payload).encode())+1024)
        context['agent']['role'] = 'verifier'
        context['artifact_index'].append({'id':'artifact_review','author':context['agent']['id']})
        review = next(f for f in provider._payload(context,1024)['tools'] if f['name']=='aawf_verification_report')
        ids = review['parameters']['properties']['criterion_checks']['items']['anyOf'][0]['properties']['criterion_id']['enum']
        self.assertEqual(ids,[r['id'] for r in context['validation_requirements']])

    def test_continuation_keeps_historical_result_without_fake_native_reference(self):
        context = contract_fixture()
        context['last_result'] = {'continuation':True,'previous_result':context['last_result']}
        provider = OpenAIProvider(api_key='offline',model='offline',input_price=1,output_price=1)
        payload = provider._payload(context,1024)
        self.assertIsInstance(payload['input'],str)
        wire = json.loads(payload['input'])
        self.assertEqual(wire['last_result'],context['last_result'])
        self.assertNotIn('result_reference',wire['last_result'])
