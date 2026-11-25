import asyncio
import copy
import json
import tempfile
import unittest
from pathlib import Path

from aawf import Controller
from aawf.collaboration_report import observations, report_rows
from aawf.report import report_html, report_markdown
from aawf.store import Store
from aawf.trace import export_trace
from tests.test_communication import team
from tests.test_complementary_evidence import chain_fixture
from tests.test_runtime import IdleProvider


def fixture():
    events, agents, artifacts, finals = chain_fixture()
    events.insert(0, {'event_type': 'TASK_STARTED', 'payload': {'context': {'candidate_contract': {'deliverable_type': 'deployment_plan'}}}})
    return {'events': events, 'agents': agents, 'artifacts': artifacts,
            'results': [{'status': 'completed', 'verified': True, 'evidence': finals}]}


def move_read_before_delivery(data):
    events = data['events']; read = next(e for e in events if e['event_type'] == 'PEER_EVIDENCE_READ')
    events.remove(read); sent = next(i for i, e in enumerate(events) if e['event_type'] == 'MESSAGE_SENT')
    events.insert(sent, read)


class ObservationTests(unittest.TestCase):
    def test_delivery_read_changed_checked_candidate_and_retention_are_separate(self):
        data = fixture(); before = copy.deepcopy(data)
        value = observations(data); row = value['observations'][0]
        self.assertEqual(value['peer_messages_delivered'], 1)
        self.assertEqual(row['read_sequence'], 'after_peer_delivery')
        self.assertEqual(row['candidate_publications'][0]['comparison'], 'changed_candidate_content')
        self.assertEqual(row['candidate_publications'][0]['check_status'], 'passed')
        self.assertTrue(row['source_retained_in_completed_final'])
        self.assertFalse(value['causal_peer_benefit_established'])
        self.assertEqual(data, before)

    def test_shared_workspace_read_then_report_only_acknowledgment(self):
        data = fixture(); move_read_before_delivery(data)
        data['events'] = [e for e in data['events'] if e.get('payload', {}).get('record', {}).get('id') != 'after'
                          and e.get('payload', {}).get('record', {}).get('artifact_id') != 'after']
        report = {'id': 'report', 'author': 'builder', 'type': 'investigation_report',
                  'evidence': ['finding'], 'content': {'findings': ['I disagree, not confirmation.']}}
        final = data['events'].pop()
        data['events'].append({'event_id': 'report_event', 'event_type': 'ARTIFACT_CREATED', 'payload': {'record': report}})
        # Retention must derive from the actual completed final's evidence graph.
        final['payload']['record']['evidence'] = ['report']; data['events'].append(final)
        value = observations(data); row = value['observations'][0]
        self.assertEqual(row['read_sequence'], 'without_prior_peer_delivery')
        self.assertEqual(row['report_citation_ids'], ['report']); self.assertTrue(row['report_only_citation'])
        self.assertEqual(value['report_only_citations'], 1)
        rendered = '\n'.join(report_rows(data))
        self.assertIn('consistent with shared-workspace discovery', rendered)
        self.assertIn('Confirmation, disagreement and usefulness require inspection', rendered)
        self.assertNotIn('agreement_confirmed', json.dumps(value))

    def test_messages_citations_and_summaries_do_not_invent_reads(self):
        for kind in ('PEER_EVIDENCE_READ', 'ARTIFACT_CREATED'):
            data = fixture()
            if kind == 'PEER_EVIDENCE_READ':
                data['events'] = [e for e in data['events'] if e['event_type'] != kind]
            else:
                data['events'] = [e for e in data['events'] if not (e['event_type'] == kind and e['payload']['record']['id'] == 'finding')]
            self.assertEqual(observations(data)['observations'], [])
        self.assertIn('not proof of no collaboration', '\n'.join(report_rows(data)))

    def test_reordered_and_wrong_recipient_delivery_cannot_claim_delivery_before_read(self):
        for mode in ('late', 'wrong_recipient', 'wrong_ref', 'send_only'):
            data = fixture()
            if mode == 'late': move_read_before_delivery(data)
            for event in data['events']:
                if mode == 'wrong_recipient' and event['event_type'] == 'MESSAGES_DELIVERED': event['agent_id'] = 'auditor'
                if mode == 'wrong_ref' and event['event_type'] == 'MESSAGE_SENT': event['payload']['record']['artifact_refs'] = ['elsewhere']
            if mode == 'send_only': data['events'] = [e for e in data['events'] if e['event_type'] != 'MESSAGES_DELIVERED']
            with self.subTest(mode=mode):
                self.assertEqual(observations(data)['reads_after_peer_delivery'], 0)

    def test_first_read_survives_later_delivery_duplicates_and_continuation(self):
        data = fixture(); move_read_before_delivery(data)
        read = copy.deepcopy(next(e for e in data['events'] if e['event_type'] == 'PEER_EVIDENCE_READ'))
        read['event_type'] = 'ARTIFACTS_READ'
        data['events'] += [{'event_type': 'TASK_RESUMED', 'payload': {'task': {'context': {}}}}, read, copy.deepcopy(read)]
        value = observations(data)
        self.assertEqual(value['worker_artifact_read_pairs'], 1)
        self.assertEqual(value['reads_without_prior_peer_delivery'], 1)
        self.assertEqual(value['read_event_kinds'], ['ARTIFACTS_READ', 'PEER_EVIDENCE_READ'])

    def test_self_and_verifier_reads_are_not_peer_collaboration(self):
        for reader in ('auditor', 'verifier', 'lead'):
            data = fixture()
            for event in data['events']:
                if event['event_type'] == 'PEER_EVIDENCE_READ': event['agent_id'] = reader
            self.assertEqual(observations(data)['observations'], [])

    def test_unchecked_failed_and_unretained_evidence_still_shows_honest_observation(self):
        data = fixture()
        for event in data['events']:
            if event['event_type'] == 'CANDIDATE_CHECK_COMPLETED': event['payload']['record']['passed'] = False
        data['results'][0]['evidence'] = []
        value = observations(data); row = value['observations'][0]
        self.assertEqual(row['source_check_at_read'], 'failed')
        self.assertEqual(row['candidate_publications'][0]['check_status'], 'failed')
        self.assertFalse(row['source_retained_in_completed_final'])
        self.assertFalse(value['causal_peer_benefit_established'])
        data['results'][0]['status'] = 'paused'
        self.assertIsNone(observations(data)['observations'][0]['source_retained_in_completed_final'])

    def test_unchanged_first_and_no_contract_candidate_classification(self):
        data = fixture()
        before, after = (next(a for a in data['artifacts'] if a['id'] == ref) for ref in ('before', 'after'))
        before['content'] = copy.deepcopy(after['content'])
        self.assertEqual(observations(data)['observations'][0]['candidate_publications'][0]['comparison'], 'unchanged_candidate_content')
        data['events'] = [e for e in data['events'] if e.get('payload', {}).get('record', {}).get('id') != 'before']
        self.assertEqual(observations(data)['observations'][0]['candidate_publications'][0]['comparison'], 'first_candidate_after_read')
        data['events'][0]['payload']['context']['candidate_contract'] = None
        self.assertEqual(observations(data)['observations'][0]['candidate_publications'], [])

    def test_html_safe_and_strict_metric_unchanged(self):
        from examples.complementary_evidence import peer_chains
        data = fixture(); before = peer_chains(data['events'], data['agents'], data['artifacts'], ['final'])
        data['agents'][0]['display_name'] = '<script>alert(1)</script>'
        self.assertIn('Collaboration observations', report_markdown(data))
        self.assertNotIn('<script>', report_html(data))
        self.assertEqual(peer_chains(data['events'], data['agents'], data['artifacts'], ['final']), before)

    def test_export_preserves_audit_and_isolates_tasks(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'trace.sqlite')
            try:
                data = fixture()
                for a in data['agents']: store.put('task', 'agent', a, 'AGENT_CREATED')
                for e in data['events']: store.event('task', e['event_type'], e['payload'], e.get('agent_id'))
                store.event('other', 'ARTIFACTS_READ', {'artifact_ids': ['private_other_task']})
                before = store.events()
                export_trace(store, 'task', Path(folder) / 'trace.html')
                exported = (Path(folder) / 'trace-collaboration.json').read_text()
                self.assertNotIn('private_other_task', exported)
                self.assertEqual(json.loads(exported)['worker_artifact_read_pairs'], 1)
                self.assertEqual(store.events(), before); self.assertTrue(store.verify_integrity())
            finally: store.close()


class ReadEventTests(unittest.IsolatedAsyncioTestCase):
    async def test_events_include_only_returned_visible_ids_and_no_queries_or_contents(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'trace.sqlite')
            c = Controller(team('isolated'), IdleProvider(), store)
            try:
                root = c._new_agent('Lead', role='lead'); c.root_id = root.id
                a = c._new_agent('A', root); b = c._new_agent('B', root)
                for runner in c.runners.values(): runner.cancel()
                await asyncio.gather(*c.runners.values(), return_exceptions=True)
                for agent in c.agents.values(): agent.status = 'running'
                hidden = c._publish(a, 'note', 'Hidden', 'private_content')
                own = c._publish(b, 'note', 'Own', 'own_content')
                c._read_artifacts(b, [hidden['id'], own['id'], 'missing_id'])
                c._read(b, 'private_query')
                reads = [e['payload'] for e in store.events(c.id) if e['event_type'] == 'ARTIFACTS_READ']
                self.assertEqual(reads[0]['artifact_ids'], [own['id']]); self.assertEqual(reads[1]['artifact_ids'], [])
                for forbidden in ('private_content', 'own_content', 'private_query', hidden['id'], 'missing_id'):
                    self.assertNotIn(forbidden, json.dumps(reads))
                count = len(reads)
                with self.assertRaises(ValueError): c._read_artifacts(b, 'wrong type')
                self.assertEqual(sum(e['event_type'] == 'ARTIFACTS_READ' for e in store.events(c.id)), count)
                for i in range(21): c._publish(b, 'extra_note', str(i), str(i))
                result = c._read(b, artifact_types=['extra_note'])
                event = next(e for e in reversed(store.events(c.id)) if e['event_type'] == 'ARTIFACTS_READ')
                self.assertTrue(event['payload']['truncated'])
                self.assertEqual(event['payload']['artifact_ids'], [a['id'] for a in result['artifacts']])
                self.assertEqual(len(event['payload']['artifact_ids']), 20)
            finally: store.close()
