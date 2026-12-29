import copy
import json
import unittest

from aawf.providers import ACTION_FORMAT, OpenAIProvider, ProviderError
from tests.test_action_protocol import response


class ReviewProtocolTests(unittest.TestCase):
    def setUp(self):
        self.provider = OpenAIProvider('test-model', 2, 8, api_key='private-key')
        self.context = {'agent': {'id': 'agent_reviewer', 'role': 'verifier'},
            'artifact_index': [{'id': 'artifact_own', 'author': 'agent_reviewer'},
                               {'id': 'artifact_other', 'author': 'agent_lead'}],
            'validation_requirements': [{'id': 'criterion_1'}],
            'execution_evidence': [{'event_id': 'event_own'}]}
        self.report = {'verdict': 'passed', 'findings': ['Checked source and independent assertions'],
            'evidence': ['artifact_own'], 'confidence': .9,
            'criterion_checks': [{'criterion_id': 'criterion_1', 'status': 'passed',
                'method': 'execution', 'rationale': 'Independent assertions succeeded',
                'evidence': ['artifact_own'], 'tool_event_ids': ['event_own']}]}

    def parse(self, arguments):
        return self.provider._parse_response(response(output=[{'type': 'function_call',
            'name': 'aawf_verification_report', 'arguments': json.dumps(arguments)}]))

    def test_numbered_review_resolves_only_the_assigned_draft(self):
        target = "Intro\r\n\r\n    return amounts\n"
        ctx = dict(self.context, snapshot={'artifact': {'content': target}}, target_quote_policy='required')
        payload = self.provider._payload(ctx, 2048)
        self.assertEqual(json.loads(payload['input'])['snapshot']['artifact']['content'],
                         {'L1': 'Intro', 'L3': '    return amounts'})
        self.assertEqual(ctx['snapshot']['artifact']['content'], target)
        def parse(ids):
            self.report['criterion_checks'][0]['target_quotes'] = ids
            return self.provider._parse_response(response(output=[{'type': 'function_call',
                'name': 'aawf_verification_report', 'arguments': json.dumps(self.report)}]), ctx)
        decision = parse(['L3'])
        self.assertEqual(decision.arguments['criterion_checks'][0]['target_quotes'], ['    return amounts'])
        for ids in (['L2'], ['L99'], ['Intro'], [1], None):
            with self.assertRaises(ProviderError):
                parse(ids)
        from aawf.review_protocol import line_catalog
        for large in ('x' * 1001, 'x\n' * 201):
            self.assertFalse(line_catalog(dict(ctx, snapshot={'artifact': {'content': large}})))

    def test_schema_uses_visible_own_evidence_and_is_verifier_only(self):
        payload = self.provider._payload(self.context, 2048)
        review = next(t for t in payload['tools'] if t['name'] == 'aawf_verification_report')
        general = next(t for t in payload['tools'] if t['name'] == 'aawf_action')
        self.assertEqual(review['name'], 'aawf_verification_report')
        self.assertTrue(review['strict'])
        schema = review['parameters']
        self.assertEqual(set(schema['required']), set(schema['properties']))
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(schema['properties']['evidence']['items']['enum'], ['artifact_own'])
        branches = schema['properties']['criterion_checks']['items']['anyOf']
        self.assertEqual(branches[0]['properties']['tool_event_ids']['maxItems'], 0)
        self.assertEqual(branches[1]['properties']['tool_event_ids']['items']['enum'], ['event_own'])
        self.assertEqual(branches[1]['properties']['criterion_id']['enum'], ['criterion_1'])
        self.assertNotIn('verification_report', general['parameters']['properties']['action']['enum'])
        self.assertIn('verification_report', ACTION_FORMAT['schema']['properties']['action']['enum'])
        other = self.provider._payload({**self.context, 'agent': {'role': 'lead'}}, 2048)
        self.assertEqual([t['name'] for t in other['tools']], ['aawf_publish_artifact', 'aawf_read_artifacts', 'aawf_action'])

    def test_quote_policy_is_propagated_to_native_review_and_parse(self):
        ctx = dict(self.context, target_quote_policy='Quote the assigned text')
        payload = self.provider._payload(ctx, 2048)
        review = next(t for t in payload['tools'] if t['name'] == 'aawf_verification_report')
        for schema in review['parameters']['properties']['criterion_checks']['items']['anyOf']:
            self.assertIn('target_quotes',schema['required'])
        self.report['criterion_checks'][0]['target_quotes'] = ['Exact text']
        self.assertEqual(self.parse(self.report).arguments,self.report)

    def test_typed_report_is_accounted_and_replayed_as_history_only(self):
        decision = self.parse(self.report)
        self.assertEqual(decision.action, 'verification_report')
        self.assertEqual(decision.arguments, self.report)
        self.assertEqual(decision.usage.tokens, 120)
        self.assertEqual(decision.usage.reasoning_tokens, 10)
        payload = self.provider._payload({**self.context, 'recent_history': [
            {'action': decision.action, 'arguments': decision.arguments, 'result': {'status': 'passed'}}]}, 2048)
        self.assertEqual(payload['input'][1]['name'], 'aawf_verification_report')
        self.assertEqual(json.loads(payload['input'][1]['arguments']), self.report)
        self.assertEqual(payload['input'][2]['type'], 'function_call_output')

    def test_nonreviewers_are_not_offered_generic_review_submission(self):
        for role in ('lead','worker','synthesizer',None):
            with self.subTest(role=role):
                context={'agent':{'role':role}}
                payload=self.provider._payload(context,2048)
                general=next(t for t in payload['tools'] if t['name']=='aawf_action')
                self.assertNotIn('verification_report',general['parameters']['properties']['action']['enum'])
                self.assertNotIn('aawf_verification_report',[t['name'] for t in payload['tools']])
        # Per-request filtering must not change parsing of saved historical actions.
        self.assertIn('verification_report',ACTION_FORMAT['schema']['properties']['action']['enum'])

    def test_bad_review_shape_has_safe_categories_and_usage(self):
        cases = [({'evidence': ['event_private']}, 'review_artifact_references'),
                 ({'evidence': ['artifact_bad/path']}, 'review_artifact_references'),
                 ({'evidence': []}, 'review_artifact_references'),
                 ({'findings': []}, 'review_findings'),
                 ({'confidence': True}, 'review_confidence'),
                 ({'confidence': 1.1}, 'review_confidence'),
                 ({'verdict': []}, 'review_verdict'),
                 ({'private': 'secret'}, 'review_fields')]
        for changes, category in cases:
            with self.subTest(category=category), self.assertRaises(ProviderError) as caught:
                self.parse({**self.report, **changes})
            self.assertEqual(caught.exception.diagnostics['envelope_failure_category'], category)
            self.assertEqual(caught.exception.usage.tokens, 120)
            self.assertNotIn('private', json.dumps(caught.exception.diagnostics))

    def test_execution_references_cannot_be_mixed_with_inspection(self):
        for method, events, status in [('inspection', ['event_own'], 'passed'),
                                       ('execution', [], 'passed'),
                                       ('not_checked', [], 'passed')]:
            report = copy.deepcopy(self.report)
            report['criterion_checks'][0].update(method=method, tool_event_ids=events, status=status)
            with self.subTest(method=method), self.assertRaises(ProviderError): self.parse(report)

    def test_transport_does_not_assert_evidence_authority(self):
        # Shape validation is deliberately separate from the controller's
        # ownership, provenance, criterion coverage and source-hash checks.
        report = {**self.report, 'evidence': ['artifact_forged']}
        self.assertEqual(self.parse(report).arguments['evidence'], ['artifact_forged'])
