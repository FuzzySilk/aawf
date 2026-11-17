import json
import unittest

from aawf.providers import OpenAIProvider, ProviderError


class ResearchToolProtocolTests(unittest.TestCase):
    def setUp(self):
        self.provider = OpenAIProvider('test',1,2,api_key='unused')

    def parse(self, name, arguments):
        return self.provider._parse_response({'status':'completed',
            'usage':{'input_tokens':100,'output_tokens':20},
            'output':[{'type':'function_call','name':'aawf_'+name,'arguments':json.dumps(arguments)}]})

    def test_read_and_find_normalize_to_existing_tools_with_known_usage(self):
        for name,args in [('web_read',{'source_id':'source_1','start_line':350,'max_lines':8}),
                          ('web_find',{'source_id':'source_1','query':'"JSONDecodeError" \\ é'})]:
            decision = self.parse(name,args)
            self.assertEqual(decision.action,'call_tool')
            self.assertEqual(decision.arguments,{'name':name,'arguments':args})
            self.assertEqual(decision.usage.tokens,120)
            self.assertEqual(decision.diagnostics['native_function_name'],'aawf_'+name)

    def test_invalid_counts_types_fields_and_queries_fail_before_dispatch(self):
        for name,args in [('web_read',{'source_id':'source_1','start_line':1,'max_lines':value})
                          for value in (0,61,350,True,'40',1.5,None)]+[
                         ('web_read',{'source_id':'source_1','start_line':False,'max_lines':1}),
                         ('web_read',{'source_id':'source_1','start_line':1,'end_line':2}),
                         ('web_find',{'source_id':'source_1','query':' '}),
                         ('web_find',{'source_id':'source_1','query':'x'*201})]:
            with self.subTest(args=args), self.assertRaises(ProviderError) as caught:
                self.parse(name,args)
            self.assertEqual(caught.exception.usage.tokens,120)

    def test_only_authorized_tools_advertised_and_prior_read_is_history(self):
        context={'tools':[{'name':'web_read'}]}
        tools=self.provider._payload(context,100)['tools']
        self.assertEqual([t['name'] for t in tools],['aawf_web_read','aawf_publish_artifact','aawf_read_artifacts','aawf_action'])
        spec=tools[0]['parameters']
        self.assertFalse(spec['additionalProperties'])
        self.assertEqual(spec['properties']['max_lines']['maximum'],60)
        self.assertEqual(spec['properties']['start_line']['minimum'],1)
        self.assertNotIn('aawf_web_read',[t['name'] for t in self.provider._payload({},100)['tools']])
        args={'source_id':'source_1','start_line':350,'max_lines':8}
        context['recent_history']=[{'action':'call_tool','arguments':{'name':'web_read','arguments':args},
                                    'result':{'id':'source_1','lines':[]}}]
        payload=self.provider._payload(context,100)
        self.assertEqual(payload['input'][1]['name'],'aawf_web_read')
        self.assertEqual(json.loads(payload['input'][1]['arguments']),args)
        self.assertEqual(json.loads(payload['input'][2]['output']),context['recent_history'][0]['result'])

    def test_duplicate_native_reads_cannot_execute_twice(self):
        call={'type':'function_call','name':'aawf_web_read',
              'arguments':json.dumps({'source_id':'source_1','start_line':1,'max_lines':1})}
        with self.assertRaises(ProviderError) as caught:
            self.provider._parse_response({'status':'completed','usage':{'input_tokens':100,'output_tokens':20},
                                           'output':[call,call]})
        self.assertEqual(caught.exception.diagnostics['envelope_failure_category'],'multiple_action_candidates')

    def test_url_and_artifact_ids_rejected_with_accounted_usage(self):
        import re
        tools=self.provider._payload({'tools':[{'name':'web_read'},{'name':'web_find'}]},100)['tools']
        for name,args in [('web_read',{'start_line':1,'max_lines':40}),('web_find',{'query':'locking'})]:
            schema=next(t['parameters'] for t in tools if t['name']=='aawf_'+name)
            pattern=schema['properties']['source_id']['pattern']
            self.assertIsNotNone(re.fullmatch(pattern,'source_0123456789ab'))
            for wrong in ('https://docs.example.com/page','artifact_0123456789ab','source_', 'source_1\n'):
                with self.subTest(name=name,wrong=wrong):
                    self.assertIsNone(re.fullmatch(pattern,wrong))
                    with self.assertRaises(ProviderError) as caught:
                        self.parse(name,{'source_id':wrong,**args})
                    self.assertEqual(caught.exception.diagnostics['envelope_failure_category'],'research_tool_source_id')
                    self.assertEqual(caught.exception.usage.tokens,120)
