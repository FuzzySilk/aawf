import copy
import json
import unittest

from aawf.providers import OpenAIProvider, ProviderError
from aawf.research_protocol import advertised, publication, schema


class ResearchProtocolTests(unittest.TestCase):
    def setUp(self):
        self.provider = OpenAIProvider('test',1,2,api_key='test')
        self.args = {'title':'Answer', 'answers':[{'question_id':'research_1','status':'answered',
            'claims':[{'text':'A claim','citations':[{'source_id':'source_1','start_line':2,'end_line':3}]}],
            'limitations':''}]}

    def response(self, args, name='aawf_publish_research_answer'):
        return {'status':'completed','usage':{'input_tokens':100,'output_tokens':20},
                'output':[{'type':'function_call','name':name,'arguments':args}]}

    def test_nested_records_decode_once_to_existing_action(self):
        self.args['answers'].append({**copy.deepcopy(self.args['answers'][0]),'question_id':'research_2'})
        decision = self.provider._parse_response(self.response(json.dumps(self.args)))
        self.assertEqual(decision.action,'publish_artifact')
        self.assertEqual(decision.arguments,publication('aawf_publish_research_answer',self.args))
        self.assertEqual(decision.usage.tokens,120)

    def test_duplicate_keys_rejected_with_usage(self):
        raw = json.dumps(self.args).replace('"start_line": 2','"start_line": 2, "start_line": 3')
        with self.assertRaises(ProviderError) as caught: self.provider._parse_response(self.response(raw))
        self.assertEqual(caught.exception.diagnostics['json_failure_category'],'function_arguments:duplicate_keys')
        self.assertEqual(caught.exception.usage.tokens,120)

    def test_bad_nested_shapes_rejected_before_dispatch(self):
        for change in (lambda a:a.update(extra=True),
                       lambda a:a['answers'][0].update(status='approved'),
                       lambda a:a['answers'][0]['claims'][0]['citations'][0].update(start_line=True),
                       lambda a:a['answers'][0].update(claims='text')):
            args = copy.deepcopy(self.args); change(args)
            with self.assertRaises(ProviderError): self.provider._parse_response(self.response(json.dumps(args)))

    def test_review_maps_to_host_validated_publication(self):
        args = {'title':'Review','target_artifact_id':'artifact_1',
                'claim_checks':[{'claim_id':'research_1_claim_1','status':'supported','rationale':'Read source'}],
                'question_checks':[{'question_id':'research_1','status':'complete','rationale':'All parts'}]}
        decision = self.provider._parse_response(self.response(json.dumps(args),'aawf_publish_research_review'))
        self.assertEqual(decision.action,'publish_artifact')
        self.assertEqual(decision.arguments['type'],'research_review')
        self.assertEqual(decision.arguments['content']['target_artifact_id'],'artifact_1')

    def test_part_choices_are_scoped_and_round_trip_through_provider(self):
        workflow = {'artifact_type':'research_review','questions':[{'id':'research_1'}],
                    'part_mapping':[{'id':'part_1','question_id':'research_1','text':'Give the upper limit'}],
                    'part_claims':{'research_1':{'claim_1':'The maximum is five.'}}}
        ctx = {'agent':{'role':'verifier'},'research_workflow':workflow}
        tool = next(t for t in advertised(ctx) if t['name']=='aawf_publish_research_review')
        choices = tool['parameters']['properties']['part_checks']['properties']['part_1']['enum']
        self.assertEqual(choices,['claim_1','missing','unverified'])
        args = dict(title='Review',target_artifact_id='artifact_a',claim_checks=[],question_checks=[],
                    part_checks={'part_1':'claim_1'})
        response = self.response(json.dumps(args),tool['name'])
        actual = self.provider._parse_response(response,ctx).arguments
        self.assertEqual(actual['content']['part_checks'],args['part_checks'])
        args['part_checks']['part_1']='unrelated_claim'
        with self.assertRaises(ProviderError):
            self.provider._parse_response(self.response(json.dumps(args),tool['name']),ctx)

    def test_report_evidence_choices_use_host_bound_research_reviews(self):
        context={'agent':{'id':'agent_reviewer','role':'verifier'},
                 'artifact_index':[{'id':'artifact_note','author':'agent_reviewer'},
                                   {'id':'artifact_other','author':'agent_other'}],
                 'validation_requirements':[{'id':'objective'}],
                 'research_workflow':{'artifact_type':'research_review','submission':{'review_artifact_ids':[]}}}
        def report_schema():
            return next(f['parameters'] for f in self.provider._payload(context,100)['tools']
                        if f['name']=='aawf_verification_report')['properties']
        before=report_schema()
        self.assertEqual(before['verdict']['enum'],['failed','unresolved'])
        self.assertEqual(before['evidence']['items']['enum'],['artifact_note'])
        context['research_workflow']['submission']['review_artifact_ids']=['artifact_review_a','artifact_review_b']
        after=report_schema()
        self.assertEqual(after['evidence']['items']['enum'],['artifact_review_a','artifact_review_b'])
        self.assertEqual(after['evidence']['maxItems'],1)
        self.assertIn('passed',after['verdict']['enum'])
        for method in after['criterion_checks']['items']['anyOf']:
            self.assertEqual(method['properties']['evidence']['items']['enum'],['artifact_review_a','artifact_review_b'])
            self.assertEqual(method['properties']['evidence']['maxItems'],1)
        # Other workflows keep their existing evidence choices and verdicts.
        context.pop('research_workflow')
        self.assertEqual(report_schema()['evidence']['items']['enum'],['artifact_note'])
        self.assertIn('passed',report_schema()['verdict']['enum'])

    def test_role_scoping_and_strict_nested_schema(self):
        workflow = {'artifact_type':'research_answer','questions':[{'id':'research_1'}]}
        context = {'agent':{'role':'lead'},'research_workflow':workflow}
        functions = self.provider._payload(context,100)['tools']
        self.assertEqual([f['name'] for f in functions],['aawf_publish_research_answer','aawf_publish_artifact','aawf_read_artifacts','aawf_action'])
        def visit(spec):
            if spec['type']=='object':
                self.assertFalse(spec['additionalProperties'])
                self.assertEqual(set(spec['required']),set(spec['properties']))
                for child in spec['properties'].values(): visit(child)
            if spec['type']=='array': visit(spec['items'])
        visit(functions[0]['parameters']); visit(schema('research_review'))
        self.assertEqual(advertised({}),[])
        self.assertEqual(advertised({**context,'agent':{'role':'verifier'}}),[])

    def test_prior_publication_is_context_not_reexecuted(self):
        arguments = publication('aawf_publish_research_answer',self.args)
        context = {'agent':{'role':'lead'},'research_workflow':{'artifact_type':'research_answer'},
                   'recent_history':[{'action':'publish_artifact','arguments':arguments,'result':{'id':'artifact_1'}}]}
        payload = self.provider._payload(context,100)
        self.assertEqual(payload['input'][1]['name'],'aawf_publish_research_answer')
        self.assertEqual(json.loads(payload['input'][1]['arguments']),self.args)
        context['last_result'] = {'continuation':True}
        self.assertIsInstance(self.provider._payload(context,100)['input'],str)

    def test_completion_scoped_to_ready_answers_and_normalized_without_execution(self):
        context = {'agent':{'role':'lead'},'research_workflow':{'artifact_type':'research_answer',
                   'delivery':{'ready_artifact_ids':['artifact_answer']}}}
        functions = self.provider._payload(context,100)['tools']
        finish = next(f for f in functions if f['name']=='aawf_complete_research')
        self.assertEqual(finish['parameters']['properties']['artifact_id']['enum'],['artifact_answer'])
        args = {'artifact_id':'artifact_answer','summary':'The researched answer.'}
        decision = self.provider._parse_response(self.response(json.dumps(args),'aawf_complete_research'))
        self.assertEqual(decision.action,'complete_agent')
        self.assertEqual(decision.arguments,{'summary':args['summary'],'artifacts':['artifact_answer']})
        self.assertEqual(decision.diagnostics['native_function_name'],'aawf_complete_research')
        for role in ('worker','verifier'):
            context['agent']['role'] = role
            self.assertNotIn('aawf_complete_research',[f['name'] for f in advertised(context)])

    def test_completion_invalid_fields_and_program_mode_advertising(self):
        for args in ({'summary':'Done'}, {'artifact_id':[],'summary':'Done'},
                     {'artifact_id':'artifact_answer','summary':' '},
                     {'artifact_id':'artifact_answer','summary':'Done','artifacts':['artifact_review']}):
            with self.assertRaises(ProviderError):
                self.provider._parse_response(self.response(json.dumps(args),'aawf_complete_research'))
        for context in ({}, {'agent':{'role':'verifier'}}, {'agent':{'role':'worker'}}):
            general = self.provider._payload(context,100)['tools'][-1]
            self.assertNotIn('complete_program',general['parameters']['properties']['action']['enum'])
            self.assertNotIn('record_repairs',general['parameters']['properties']['action']['enum'])
        context = {'agent':{'role':'lead'},'host_workflow':{'mode':'python_program','completion_scope':'final_project'}}
        general = self.provider._payload(context,100)['tools'][-1]
        self.assertIn('complete_program',general['parameters']['properties']['action']['enum'])

    def test_unrecognized_function_name_is_not_logged(self):
        with self.assertRaises(ProviderError) as caught:
            self.provider._parse_response(self.response('{}','private-task-text'))
        self.assertIsNone(caught.exception.diagnostics['native_function_name'])
