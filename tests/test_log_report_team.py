import copy
import unittest

from examples.log_report_team import worker_evidence


class TeamContributionTests(unittest.TestCase):
    def setUp(self):
        self.environment = {'image_id': 'fixture-image'}
        self.agents = [{'id': 'worker_1', 'role': 'worker', 'status': 'completed'},
                       {'id': 'worker_2', 'role': 'worker', 'status': 'completed'}]
        self.assignments = [['one.py', 'test_one.py'], ['two.py', 'test_two.py']]
        self.manifest = [{'path': p, 'sha256': p + '_hash'} for group in self.assignments for p in group]
        self.artifacts = []
        self.handoffs = []
        self.events = []
        for agent, group in zip(self.agents, self.assignments):
            own = agent['id']
            self.artifacts.append({'id': own + '_artifact', 'author': own})
            self.handoffs.append({'from': own, 'files': {p: p + '_hash' for p in group}, 'artifact_ids': [own + '_artifact']})
            for p in group:
                self.events.append({'agent_id': own, 'event_type': 'TOOL_COMPLETED', 'payload': {
                    'tool': 'write_file', 'result': {'path': p, 'sha256': p + '_hash'}}})
            self.events.append({'agent_id': own, 'event_id': own + '_tests', 'event_type': 'TOOL_COMPLETED',
                'payload': {'tool': 'run_tests', 'result': {'success': True, 'files': copy.deepcopy(self.manifest),
                    'test_selection': {'start_directory': '.', 'pattern': group[1]},
                    'execution_environment': self.environment}}})

    def assess(self):
        return worker_evidence(self.events, self.agents, self.artifacts, self.handoffs,
                               self.manifest, self.assignments, self.environment)

    def test_two_tested_handoffs_retained_in_final(self):
        result = self.assess()
        self.assertTrue(result['passed'])
        self.assertEqual([r['test_event_ids'] for r in result['workers']], [['worker_1_tests'], ['worker_2_tests']])

    def test_lead_rewrite_is_not_credited_as_unchanged_worker_output(self):
        self.manifest[0]['sha256'] = 'rewritten'
        result = self.assess()
        self.assertFalse(result['passed'])
        self.assertFalse(result['workers'][0]['unchanged_in_final'])

    def test_worker_tests_must_cover_handed_off_bytes_and_environment(self):
        for mutation in ('stale_bytes', 'wrong_pattern', 'wrong_environment', 'failed', 'lead_tests'):
            with self.subTest(mutation=mutation):
                self.setUp()
                event = self.events[2]
                result = event['payload']['result']
                if mutation == 'stale_bytes': result['files'][0]['sha256'] = 'old'
                elif mutation == 'wrong_pattern': result['test_selection']['pattern'] = 'test_unrelated.py'
                elif mutation == 'wrong_environment': result['execution_environment'] = {'image_id': 'different'}
                elif mutation == 'failed': result['success'] = False
                else: event['agent_id'] = 'lead'
                self.assertFalse(self.assess()['passed'])

    def test_claims_without_saved_writes_or_owned_handoff_do_not_pass(self):
        for mutation in ('no_write', 'no_handoff', 'wrong_author', 'not_completed'):
            with self.subTest(mutation=mutation):
                self.setUp()
                if mutation == 'no_write': self.events.pop(0)
                elif mutation == 'no_handoff': self.handoffs.pop(0)
                elif mutation == 'wrong_author': self.artifacts[0]['author'] = 'lead'
                else: self.agents[0]['status'] = 'blocked'
                self.assertFalse(self.assess()['passed'])

    def test_two_agents_do_not_satisfy_two_distinct_assignments_by_repeating_one(self):
        self.assignments = [self.assignments[0], self.assignments[0]]
        self.assertFalse(self.assess()['passed'])


if __name__ == '__main__':
    unittest.main()
