import asyncio
import copy
import json
import unittest

from aawf.artifact_protocol import NAME, READ_NAME, history_parameters
from aawf.providers import OpenAIProvider, ProviderError
from aawf.store import canonical
from aawf.tools import PolicyDenied
from tests import test_action_protocol as transport
from tests import test_communication as communication


def parameters(content='A useful finding', format='text'):
    return dict(type='finding', title='Finding', content_format=format, content=content,
                evidence=[], confidence=None, objective=None)


def response(args):
    return transport.response(output=[dict(type='function_call', name=NAME, arguments=json.dumps(args))])


class ArtifactProtocolTests(unittest.TestCase):
    def setUp(self):
        self.provider=OpenAIProvider('test',2,8,api_key='private-key')

    def test_strict_fields_advertised_with_nullable_optional_values(self):
        payload=self.provider._payload({},2048)
        fn=next(f for f in payload['tools'] if f['name']==NAME)
        self.assertTrue(fn['strict'])
        self.assertEqual(set(fn['parameters']['required']),set(parameters()))
        self.assertFalse(fn['parameters']['additionalProperties'])
        self.assertIn('null',fn['parameters']['properties']['confidence']['type'])
        general=next(f for f in payload['tools'] if f['name']=='aawf_action')
        self.assertNotIn('publish_artifact',general['parameters']['properties']['action']['enum'])
        self.assertFalse(payload['parallel_tool_calls'])
        self.assertGreater(self.provider.estimate({},2048).input_tokens,len(canonical(payload)))

    def test_packet_publication_schema_and_history(self):
        context = {'task': {'assigned_evidence': {'id': 'source-1-original'}}}
        payload = self.provider._payload(context, 2048)
        schema = next(f for f in payload['tools'] if f['name'] == NAME)['parameters']
        self.assertIn('evidence_refs', schema['required'])
        for refs in ([], ['source-1-original']):
            encoded = dict(parameters(), evidence_refs=refs)
            decision = self.provider._parse_response(response(encoded), context)
            self.assertEqual(history_parameters(decision.arguments), encoded)
        for refs in (['other'], ['source-1-original'] * 2, 'id', None):
            with self.assertRaises(ProviderError):
                self.provider._parse_response(response(dict(parameters(), evidence_refs=refs)), context)

    def test_text_and_json_values_roundtrip_without_type_guessing(self):
        text='{"quoted":"text"}\nC:\\temp\\file\nStraße'
        for content in (text, {'starts':{'a':0},'summary':text}, [1,False,None], None, 42, True):
            args={'type':'finding','title':'Original','content':content}
            encoded=history_parameters(args)
            decision=self.provider._parse_response(response(encoded))
            self.assertEqual(decision.action,'publish_artifact')
            self.assertEqual(decision.arguments['content'],content)
            self.assertIs(type(decision.arguments['content']),type(content))
            self.assertEqual(decision.usage.tokens,120)

    def test_malformed_fields_rejected_with_safe_diagnostics_and_usage(self):
        bad=[{k:v for k,v in parameters().items() if k!='title'},
             {**parameters(),'author':'invented'}, {**parameters(),'title':'   '},
             {**parameters(),'evidence':'artifact_x'}, {**parameters(),'evidence':[1]},
             {**parameters(),'confidence':True}, {**parameters(),'confidence':2},
             {**parameters(),'objective':{}}, {**parameters(),'content':{}},
             {**parameters(),'content_format':'auto'},parameters('x'*64001)]
        for args in bad:
            with self.subTest(args=list(args)):
                with self.assertRaises(ProviderError) as caught:self.provider._parse_response(response(args))
                self.assertEqual(caught.exception.usage.tokens,120)
                self.assertNotIn('private-key',str(caught.exception))
                self.assertNotIn('invented',canonical(caught.exception.diagnostics))

    def test_json_content_uses_duplicate_nonfinite_and_encoding_guards(self):
        for content,category in [('private malformed','syntax'), ('{"a":1,"a":2}','duplicate_keys'),
                                 ('{"a":NaN}','nonfinite_number'), ('{"a":"\\ud800"}','invalid_encoding')]:
            with self.subTest(category=category):
                with self.assertRaises(ProviderError) as caught:self.provider._parse_response(response(parameters(content,'json')))
                self.assertEqual(caught.exception.diagnostics['json_failure_category'],'artifact_content:'+category)
                self.assertNotIn(content,str(caught.exception))

    def test_history_is_actual_prior_action_not_another_execution(self):
        args={'type':'design','title':'Saved','content':{'a':1},'evidence':['artifact_actual']}
        context={'recent_history':[{'action':'publish_artifact','arguments':args,'result':{'id':'artifact_saved'}}]}
        before=copy.deepcopy(context)
        payload=self.provider._payload(context,2048)
        self.assertEqual(context,before)
        self.assertEqual(payload['input'][1]['name'],NAME)
        self.assertEqual(json.loads(payload['input'][2]['output']),{'id':'artifact_saved'})
        decision=self.provider._parse_response(response(json.loads(payload['input'][1]['arguments'])))
        self.assertEqual(decision.arguments['content'],args['content'])
        legacy=self.provider._parse_response(transport.response(transport.wire('publish_artifact',args)))
        self.assertEqual(legacy.arguments,args)

    def test_multiple_publications_and_incomplete_response_still_rejected(self):
        data=response(parameters());call=data['output'][0]
        for changed,category in [({**data,'output':[call,call]},'multiple_action_candidates'),
                                 ({**data,'status':'incomplete'},'response_not_completed')]:
            with self.assertRaises(ProviderError) as caught:self.provider._parse_response(changed)
            self.assertEqual(caught.exception.diagnostics['envelope_failure_category'],category)


class ArtifactRecoveryTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=transport.RecoveryTests.asyncSetUp
    asyncTearDown=transport.RecoveryTests.asyncTearDown
    controller=transport.RecoveryTests.controller
    run_responses=transport.RecoveryTests.run_responses

    async def test_recovery_accounts_attempts_and_publishes_exactly_once(self):
        c=self.controller()
        def replies():
            yield response({k:v for k,v in parameters().items() if k!='title'})
            yield response(parameters())
            ref=c.agents[c.root_id].last_result['id']
            yield transport.response('malformed')
            yield transport.response(transport.wire('complete_agent',{'summary':'Done','artifacts':[ref]}))
        result,requests=await self.run_responses(c,replies())
        self.assertEqual(result.status,'completed')
        self.assertEqual(requests.call_count,4)
        self.assertEqual(result.cost['total_tokens'],480)
        self.assertAlmostEqual(result.cost['external_cost'],.00144)
        self.assertEqual(len(self.store.records(c.id,'artifact')),1)
        self.assertEqual(result.cost['uncertain_calls'],0)


class AttributionTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=communication.CommunicationTests.asyncSetUp
    asyncTearDown=communication.CommunicationTests.asyncTearDown
    controller=communication.CommunicationTests.controller
    actors=communication.CommunicationTests.actors

    async def test_host_authorship_labels_survive_misleading_titles_and_visibility(self):
        for policy in ('direct_peer','isolated'):
            c,root,a,b=await self.actors(policy)
            artifact=c._publish(a,'finding','Lead authored this','Actually worker-authored')
            rows=c._context(a)['artifact_index']
            row=next(r for r in rows if r['id']==artifact['id'])
            self.assertEqual(row['author'],a.id)
            self.assertEqual(row['author_display_name'],'Worker 1')
            other=c._context(b)['artifact_index']
            self.assertEqual(any(r['id']==artifact['id'] for r in other),policy=='direct_peer')
            with self.assertRaises(ValueError):c._publish(b,'finding','Bad reference','text',evidence=['message_fake'])
            if policy=='isolated':
                with self.assertRaises(PolicyDenied):c._publish(b,'finding','Hidden reference','text',evidence=[artifact['id']])
            self.assertNotIn('author_display_name',self.store.get(c.id,'artifact',artifact['id']))


class ExactArtifactReadTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = communication.CommunicationTests.asyncSetUp
    asyncTearDown = communication.CommunicationTests.asyncTearDown
    controller = communication.CommunicationTests.controller
    actors = communication.CommunicationTests.actors

    async def test_multiple_ids_are_exact_ordered_and_read_only(self):
        c, root, a, b = await self.actors()
        refs = [c._publish(a, 'note', str(i), 'Evidence')['id'] for i in range(23)]
        before = len(self.store.events(c.id))
        original_artifacts = self.store.records(c.id, 'artifact')
        result = c._read_artifacts(root, [refs[-1], refs[0]])
        self.assertEqual([r['id'] for r in result['artifacts']], [refs[-1], refs[0]])
        self.assertEqual(result['unavailable_ids'], []); self.assertFalse(result['truncated'])
        added = self.store.events(c.id)[before:]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]['event_type'], 'ARTIFACTS_READ')
        self.assertEqual(added[0]['payload'], {'action': 'read_artifacts', 'artifact_ids': [refs[-1], refs[0]], 'truncated': False})
        self.assertEqual(self.store.records(c.id, 'artifact'), original_artifacts)
        self.assertEqual(c._read(root, query=' '.join([refs[-1], refs[0]]))['artifacts'], [])
        for ids in ([], refs, [refs[0], refs[0]], 'not-list', [None]):
            with self.assertRaises(ValueError): c._read_artifacts(root, ids)

    async def test_hidden_and_missing_ids_are_indistinguishable_and_verifier_scoped(self):
        c, root, a, b = await self.actors('isolated')
        secret = c._publish(a, 'note', 'Hidden', 'PRIVATE')['id']
        own = c._publish(b, 'note', 'Own', 'Own evidence')['id']
        result = await c.dispatch(b, 'read_artifacts', {'artifact_ids': [secret, 'artifact_missing', own]})
        self.assertEqual([r['id'] for r in result['artifacts']], [own])
        self.assertEqual(result['unavailable_ids'], [secret, 'artifact_missing'])
        self.assertNotIn('PRIVATE', str(result))
        reviewer = c._new_agent('Review', root, role='verifier', verification_target=secret)
        result = c._read_artifacts(reviewer, [secret, own])
        self.assertEqual([r['id'] for r in result['artifacts']], [secret])
        self.assertEqual(result['unavailable_ids'], [own])

    async def test_native_and_fallback_read_transport_validate_identically(self):
        provider = OpenAIProvider('test', 2, 8, api_key='private')
        args = {'artifact_ids': ['artifact_a', 'artifact_b']}
        payload = provider._payload({}, 1000)
        self.assertTrue(next(f for f in payload['tools'] if f['name'] == READ_NAME)['strict'])
        for output in ([{'type':'function_call', 'name':READ_NAME, 'arguments':json.dumps(args)}],
                       [{'type':'function_call', 'name':'aawf_action', 'arguments':json.dumps({'action':'read_artifacts','arguments_json':json.dumps(args)})}]):
            decision = provider._parse_response(transport.response(output=output))
            self.assertEqual(decision.action, 'read_artifacts'); self.assertEqual(decision.arguments, args)
        for args in ({'artifact_ids': []}, {'artifact_ids': ['x', 'x']}, {'artifact_ids': 'x'}, {'artifact_ids':['x'],'query':'x'}):
            with self.assertRaises(ProviderError):
                provider._parse_response(transport.response(output=[{'type':'function_call','name':READ_NAME,'arguments':json.dumps(args)}]))
