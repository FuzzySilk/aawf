import copy
import json
import unittest

from aawf.providers import OpenAIProvider, ProviderError
from aawf.repair_protocol import repair_schema
from tests.test_action_protocol import response


class RepairProtocolTests(unittest.TestCase):
    def setUp(self):
        self.provider = OpenAIProvider('fixture', 2, 8, api_key='test-only')
        self.checklist = {'verification_id': 'verification_latest', 'current_candidate_id': 'artifact_candidate',
            'changed_files': ['README.md'], 'items': [{'criterion_id': 'acceptance_1'}],
            'producer_evidence': [{'id': 'artifact_notes'}],
            'successful_producer_checks': [{'event_id': 'event_suite'}]}
        self.context = {'agent': {'role': 'lead'}, 'host_workflow': {'mode': 'python_program',
            'completion_scope': 'final_project', 'repair_checklist': self.checklist}}
        self.args = {'artifact_id': 'artifact_candidate', 'verification_id': 'verification_latest',
            'repairs': [{'criterion_id': 'acceptance_1', 'change_summary': 'Corrected the README example.',
                        'files': ['README.md'], 'evidence': ['artifact_notes'], 'tool_event_ids': ['event_suite']}]}

    def parse(self, args, native=True):
        return self.provider._parse_response(response(output=[{'type': 'function_call',
            'name': 'aawf_record_repairs' if native else 'aawf_action',
            'arguments': json.dumps(args if native else {'action': 'record_repairs', 'arguments_json': json.dumps(args)})}]))

    def test_schema_scopes_choices_and_authority(self):
        payload = self.provider._payload(self.context, 2048)
        tool = next(t for t in payload['tools'] if t['name'] == 'aawf_record_repairs')
        self.assertTrue(tool['strict'])
        schema = tool['parameters']
        self.assertEqual(schema['properties']['artifact_id']['enum'], ['artifact_candidate'])
        self.assertEqual(schema['properties']['verification_id']['enum'], ['verification_latest'])
        row = schema['properties']['repairs']['items']
        for obj in (schema, row):
            self.assertFalse(obj['additionalProperties'])
            self.assertEqual(set(obj['required']), set(obj['properties']))
        for field, choices in [('files', ['README.md']), ('evidence', ['artifact_notes']), ('tool_event_ids', ['event_suite'])]:
            self.assertEqual(row['properties'][field]['items']['enum'], choices)
        self.assertEqual(row['properties']['criterion_id']['enum'], ['acceptance_1'])
        for role in ('worker', 'verifier', 'synthesizer'):
            other = self.provider._payload({**self.context, 'agent': {'role': role}}, 2048)
            self.assertNotIn('aawf_record_repairs', [t['name'] for t in other['tools']])
        general = next(t for t in payload['tools'] if t['name'] == 'aawf_action')
        self.assertNotIn('record_repairs', general['parameters']['properties']['action']['enum'])

    def test_missing_prerequisites_do_not_offer_repair_function(self):
        for key, empty in [('items', []), ('producer_evidence', []), ('current_candidate_id', None), ('verification_id', None)]:
            context = copy.deepcopy(self.context)
            context['host_workflow']['repair_checklist'][key] = empty
            self.assertIsNone(repair_schema(context))
            self.assertNotIn('aawf_record_repairs', [t['name'] for t in self.provider._payload(context, 2048)['tools']])

    def test_empty_choices_and_historical_unknown_baseline(self):
        self.checklist.update(changed_files=[], successful_producer_checks=[])
        row = repair_schema(self.context)['properties']['repairs']['items']['properties']
        for field in ('files', 'tool_event_ids'):
            self.assertEqual(row[field]['maxItems'], 0)
            self.assertNotIn('enum', row[field]['items'])  # No invalid empty enum.
        self.checklist['changed_files'] = None
        row = repair_schema(self.context)['properties']['repairs']['items']['properties']
        self.assertEqual(row['files']['maxItems'], 200)
        self.args['repairs'][0].update(files=[], tool_event_ids=[])
        self.assertEqual(self.parse(self.args).arguments, self.args)

    def test_accounting_history_and_legacy_transport(self):
        for native in (True, False):
            decision = self.parse(self.args, native)
            self.assertEqual((decision.action, decision.arguments), ('record_repairs', self.args))
            self.assertEqual(decision.usage.tokens, 120)
            self.assertEqual(decision.usage.reasoning_tokens, 10)
        self.context['recent_history'] = [{'action': decision.action, 'arguments': decision.arguments,
                                          'result': {'status': 'claims_only_pending_independent_review'}}]
        payload = self.provider._payload(self.context, 2048)
        self.assertEqual(payload['input'][1]['name'], 'aawf_record_repairs')
        self.assertEqual(json.loads(payload['input'][1]['arguments']), self.args)
        self.assertEqual(payload['input'][2]['type'], 'function_call_output')

    def test_malformed_native_claims_retain_usage_and_safe_categories(self):
        cases = [({'files': 'private source'}, 'repair_files'), ({'evidence': []}, 'repair_evidence'),
                 ({'tool_event_ids': [123]}, 'repair_tool_event_ids'),
                 ({'change_summary': ' '}, 'repair_summary'), ({'criterion_id': []}, 'repair_criterion_id'),
                 ({'extra': 'private'}, 'repair_item_fields')]
        for update, category in cases:
            args = copy.deepcopy(self.args)
            args['repairs'][0].update(update)
            with self.subTest(category=category), self.assertRaises(ProviderError) as caught:
                self.parse(args)
            self.assertEqual(caught.exception.diagnostics['envelope_failure_category'], category)
            self.assertEqual(caught.exception.usage.tokens, 120)
            self.assertNotIn('private', str(caught.exception.diagnostics))
        for args in ({}, {**self.args, 'repairs': []}, {**self.args, 'repairs': self.args['repairs'] * 2}):
            with self.assertRaises(ProviderError):
                self.parse(args)
