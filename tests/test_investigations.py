"""Free controls for accountable investigations, not model reasoning claims."""
import asyncio
import copy
import json
import tempfile
import time
import unittest
from dataclasses import asdict, replace
from pathlib import Path

from aawf import CandidateContract, Controller, Decision, Organization, OrganizationV4, OrganizationV6, Usage
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.diagnostics import CompletionDenied, diagnose_block, report_diagnostics
from aawf.gui import validate_request
from aawf.investigations import OUTCOMES
from aawf.presets import expand_request
from aawf.report import report_markdown
from aawf.store import Store, canonical
from aawf.tools import PolicyDenied, Registry, Tool
from tests.test_exploration import ExplorationProvider, task
from tests.test_runtime import IdleProvider


def contract():
    return CandidateContract('arithmetic', 1, 'answer', ('answer',), 'Twice seven must be fourteen',
        'a' * 64, {}, lambda kind, value, inputs: [] if value == {'value': 14} else [{'rule': 'arithmetic'}],
        worker_submission_required=True, completed_attempts_required=True)


def v6_task(policy='direct_peer'):
    old = task(policy)
    org = OrganizationV6(**{**asdict(old.organization), 'version': 6, 'final_review_slots': 1})
    return replace(old, organization=org, context={'artifact_only': True})


def report_content(outcome):
    return {'outcome': outcome, 'work_performed': 'Investigated addition of seven twice.',
            'findings': ['The attached artifact records the investigated answer.'],
            'limitations': ['Only this small arithmetic example was investigated.'],
            'next_steps': ['Compare the evidence and independently check the final result.']}


class OutcomeProvider(ExplorationProvider):
    """Known partial/negative evidence and a separately checked final answer."""
    async def next(self, context, limit):
        if context['agent']['role'] == 'worker':
            step, last = context['agent']['step'], context['last_result']
            index = context['exploration']['assignment']['approach_index']
            if step == 0:
                return await super().next(context, limit)
            if step == 1:
                content = report_content('partial' if index == 0 else 'negative')
                content['findings'] = ['Seven plus seven is fourteen.' if index == 0 else 'The proposed fifteen is one too large.']
                return Decision('publish_artifact', {'type': 'investigation_report', 'title': 'Accounted attempt',
                    'content': content, 'evidence': [last['id']]}, Usage(1, 1, .001))
            return Decision('complete_agent', {'summary': 'Investigation accounted for', 'artifacts': [last['id']]}, Usage(1, 1, .001))
        decision = await super().next(context, limit)
        if decision.action == 'publish_artifact' and decision.arguments['type'] == 'answer':
            decision.arguments['evidence'] += [a['id'] for a in context['artifact_index'] if a['type'] == 'investigation_report']
        return decision


class InvestigationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.controllers = []

    async def asyncTearDown(self):
        runners = [r for c in self.controllers for r in c.runners.values()]
        for r in runners:
            r.cancel()
        await asyncio.gather(*runners, return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    def controller(self, t=None, provider=None, checked=False):
        c = Controller(t or v6_task(), provider or IdleProvider(), self.store,
                       candidate_contract=contract() if checked else None)
        c.started = time.monotonic()
        self.controllers.append(c)
        return c

    async def actors(self, t=None, checked=False):
        c = self.controller(t, checked=checked)
        lead = c._new_agent(c.task.objective, role='lead'); c.root_id = lead.id
        workers = [c._new_agent(c.task.objective, lead, snapshot={'exploration': c.exploration.assignment(i)}) for i in range(2)]
        for r in c.runners.values(): r.cancel()
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        for a in c.agents.values(): a.status = 'running'; a.turns_used = 1
        return c, lead, workers

    def publish_report(self, c, worker, outcome, evidence=()):
        return c._publish(worker, 'investigation_report', 'Investigation', report_content(outcome), evidence=list(evidence))['id']

    async def test_version_roundtrip_and_explicit_scope(self):
        t = v6_task()
        self.assertEqual(Organization.from_dict(json.loads(json.dumps(asdict(t.organization)))), t.organization)
        self.assertEqual(task_from_dict(json.loads(json.dumps(asdict(t)))).organization, t.organization)
        with self.assertRaisesRegex(ValueError, 'artifact-only'):
            replace(t, context={})
        with self.assertRaises(ValueError):
            replace(t, context={'artifact_only': True, 'python_sandbox': True})
        with self.assertRaisesRegex(ValueError, 'no shared tools'):
            Controller(t, IdleProvider(), self.store, Registry([Tool('read', 'read', lambda: 'data')]))
        with self.assertRaises(ValueError):
            Organization.from_dict({**asdict(t.organization), 'extra': True})

    async def test_preset_gui_opt_in_and_legacy_defaults(self):
        request = {'request_id': 'v6-control', 'objective': 'Investigate', 'preset': 'collaborative_swarm',
                   'artifact_only': True, 'team': {'investigation_outcomes': True}}
        self.assertIsInstance(validate_request(request)[2].organization, OrganizationV6)
        legacy = expand_request({**request, 'team': {}})
        self.assertEqual(legacy['organization']['version'], 4)
        for changes in ({'artifact_only': False}, {'team': {'investigation_outcomes': 'yes'}},
                        {'preset': 'coordinated_team'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_request({**request, **changes})

    async def test_all_outcomes_are_accounting_not_solution_acceptance(self):
        for outcome in OUTCOMES:
            c, lead, workers = await self.actors(checked=True)
            worker = workers[0]
            value = 14 if outcome == 'candidate' else 15
            evidence = c._publish(worker, 'answer', 'Draft', {'value': value})['id']
            ref = self.publish_report(c, worker, outcome, [evidence])
            result = await c._complete(worker, 'Report submitted', [ref])
            self.assertEqual(result['outcome'], outcome)
            self.assertTrue(result['investigation_accounted'])
            self.assertFalse(result['solution_accepted'])
            self.assertIsNone(c.final)
            self.assertFalse(c._verified(evidence))
            self.assertEqual(c.exploration.attempts()[0]['report_id'], ref)
            self.assertEqual(len(self.store.records(c.id, 'candidate_check')), int(outcome == 'candidate'))

    async def test_failed_candidate_can_be_preserved_as_negative_without_approval(self):
        c, lead, workers = await self.actors(checked=True)
        w = workers[0]
        draft = c._publish(w, 'answer', 'Incorrect', {'value': 15})['id']
        candidate = self.publish_report(c, w, 'candidate', [draft])
        with self.assertRaises(CompletionDenied) as caught:
            await c._complete(w, 'Claimed solution', [candidate])
        diag = caught.exception.diagnosis
        self.assertEqual(diag['category'], 'candidate_checks_failed')
        self.assertEqual(diag['artifact_ids'], [draft])
        self.assertIn('artifact_sha256', diag)
        self.assertEqual(c.exploration.attempts(), [])
        negative = self.publish_report(c, w, 'negative', [draft])
        await c._complete(w, 'This candidate failed', [negative])
        self.assertFalse(c.candidate_checks.check(w, draft)['passed'])
        with self.assertRaises(PolicyDenied): c._verify(w, draft)
        self.assertEqual(len(c.agents), 3)

    async def test_precise_missing_unknown_owner_and_unresolved_diagnostics(self):
        c, lead, workers = await self.actors()
        own = self.publish_report(c, workers[0], 'inconclusive')
        peer = self.publish_report(c, workers[1], 'blocked')
        cases = [([], [], 'completion_missing_artifacts'),
                 (['private-task-text-not-an-id'], [], 'completion_unknown_artifact'),
                 ([peer], [], 'completion_wrong_owner'),
                 ([own], ['sensitive unfinished content'], 'completion_unresolved_obligations')]
        for refs, unresolved, category in cases:
            with self.subTest(category=category), self.assertRaises(CompletionDenied) as caught:
                await c._complete(workers[0], 'Sensitive summary', refs, unresolved)
            diag = diagnose_block(c, workers[0], 'complete_agent', {}, caught.exception)
            self.assertEqual(diag['category'], category)
            self.assertNotIn('sensitive', canonical(diag).lower())
            self.assertNotIn('private-task-text', canonical(diag))
        self.assertEqual(c.exploration.attempts(), [])
        self.assertEqual(workers[0].status, 'running')

    async def test_report_schema_and_evidence_are_checked_before_publication(self):
        c, lead, workers = await self.actors()
        base = report_content('inconclusive')
        bad = [None, {**base, 'extra': True}, {**base, 'outcome': []}, {**base, 'work_performed': ''},
               {**base, 'findings': []}, {**base, 'findings': [False]}, {**base, 'limitations': []},
               {**base, 'next_steps': ['x' * 2001]}]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(CompletionDenied):
                c._publish(workers[0], 'investigation_report', 'Invalid', value)
        for outcome in ('candidate', 'partial', 'negative'):
            with self.assertRaises(CompletionDenied): self.publish_report(c, workers[0], outcome)
        with self.assertRaises(CompletionDenied): self.publish_report(c, lead, 'inconclusive')
        with self.assertRaises(ValueError): self.publish_report(c, workers[0], 'inconclusive', ['unknown'])
        self.assertEqual(self.store.records(c.id, 'artifact'), [])

    async def test_reports_cannot_use_hidden_or_only_peer_evidence(self):
        for policy in ('direct_peer', 'isolated'):
            c, lead, workers = await self.actors(v6_task(policy))
            peer = c._publish(workers[1], 'finding', 'Peer evidence', 'Useful observation')['id']
            with self.assertRaises(PolicyDenied): self.publish_report(c, workers[0], 'partial', [peer])
            if policy == 'isolated':
                with self.assertRaises(PolicyDenied): self.publish_report(c, workers[0], 'inconclusive', [peer])

    async def test_missing_ambiguous_report_and_candidate_type(self):
        c, lead, workers = await self.actors(checked=True)
        w = workers[0]
        note = c._publish(w, 'note', 'Note', 'Needs work')['id']
        with self.assertRaisesRegex(CompletionDenied, 'exactly one'):
            await c._complete(w, 'Missing report', [note])
        a = self.publish_report(c, w, 'inconclusive')
        b = self.publish_report(c, w, 'blocked')
        with self.assertRaisesRegex(CompletionDenied, 'exactly one'):
            await c._complete(w, 'Ambiguous', [a, b])
        candidate = self.publish_report(c, w, 'candidate', [note])
        with self.assertRaises(CompletionDenied) as caught:
            await c._complete(w, 'Not a deliverable', [candidate])
        self.assertEqual(caught.exception.diagnosis['category'], 'candidate_missing')
        with self.assertRaisesRegex(CompletionDenied, 'only once'):
            await c._complete(w, 'Duplicate', [a, note, note])
        good = c._publish(w, 'answer', 'Good but uncited', {'value': 14})['id']
        with self.assertRaises(CompletionDenied):
            await c._complete(w, 'Must cite the candidate in the report', [candidate, good])
        good_report = self.publish_report(c, w, 'candidate', [good])
        wrong = c._publish(w, 'answer', 'Additional failed candidate', {'value': 15})['id']
        with self.assertRaises(CompletionDenied) as caught:
            await c._complete(w, 'Cannot hide additional invalid deliverables', [good_report, wrong])
        self.assertEqual(caught.exception.diagnosis['category'], 'candidate_checks_failed')

    async def test_duplicate_completion_does_not_create_another_attempt(self):
        c, lead, workers = await self.actors()
        ref = self.publish_report(c, workers[0], 'inconclusive')
        await c._complete(workers[0], 'First', [ref])
        before = len(self.store.events(c.id))
        again = await c._complete(workers[0], 'Repeated', [ref])
        self.assertTrue(again['already_accounted'])
        self.assertEqual(len(self.store.events(c.id)), before)
        self.assertEqual(len(c.exploration.attempts()), 1)
        replacement = self.publish_report(c, workers[0], 'blocked')
        with self.assertRaises(PolicyDenied): await c._complete(workers[0], 'Replace history', [replacement])

    async def test_accounted_workers_do_not_approve_final_or_skip_provenance(self):
        c, lead, workers = await self.actors(checked=True)
        refs = []
        for w in workers:
            ref = self.publish_report(c, w, 'inconclusive'); refs.append(ref)
            await c._complete(w, 'No solution yet', [ref])
        bad = c._publish(lead, 'answer', 'Still wrong', {'value': 15}, evidence=refs)['id']
        good_without_refs = c._publish(lead, 'answer', 'Missing accounting', {'value': 14})['id']
        good = c._publish(lead, 'answer', 'Checkable final', {'value': 14}, evidence=refs)['id']
        for ref in (bad, good_without_refs, good):
            with self.assertRaises(PolicyDenied): await c._complete(lead, 'Not accepted yet', [ref])
        with self.assertRaises(PolicyDenied): c._verify(lead, refs[0])
        self.assertIsNone(c.final)
        self.assertEqual(len(c.agents), 3)
        self.assertEqual(c.exploration.review_readiness([good])['category'], 'ready')
        review = c._verify(lead, good)
        self.assertTrue(c.agents[review['agent_id']].snapshot['final_review_reserved'])

    async def test_actual_blocker_and_crashed_worker_are_not_completed_reports(self):
        c, lead, workers = await self.actors()
        c._block(workers[0], 'Unfinished work')
        workers[1].status = 'failed'
        self.assertEqual(c.exploration.attempts(), [])
        self.assertEqual(c.exploration.review_readiness()['category'], 'workers_need_attention')
        with self.assertRaises(PolicyDenied): c.admission.completion_check()
        with self.assertRaises(PolicyDenied): c._spawn(lead, 'Replacement', {})

    async def test_v4_still_uses_old_submission_contract(self):
        c, lead, workers = await self.actors(task(), checked=True)
        draft = c._publish(workers[0], 'answer', 'Wrong', {'value': 15})['id']
        with self.assertRaises(PolicyDenied): await c._complete(workers[0], 'Wrong candidate', [draft])
        good = c._publish(workers[0], 'answer', 'Right', {'value': 14})['id']
        await c._complete(workers[0], 'Candidate', [good])
        self.assertNotIn('outcome', c.exploration.attempts()[0])
        self.assertNotIn('investigation_contract', c.exploration.context(workers[0]))

    async def test_end_to_end_partial_and_negative_contributions_with_independent_review(self):
        c = self.controller(provider=OutcomeProvider())
        result = await asyncio.wait_for(c.run(), 8)
        self.assertEqual(result.status, 'completed', result.answer_or_artifact)
        self.assertTrue(result.verified)
        self.assertEqual({a['outcome'] for a in c.exploration.attempts()}, {'partial', 'negative'})
        self.assertEqual(result.answer_or_artifact['artifacts'][0]['content']['value'], 14)
        reviewers = [a for a in c.agents.values() if a.role == 'verifier']
        self.assertEqual(len(reviewers), 1)
        self.assertTrue(self.store.verify_integrity())
        events = self.store.events(c.id)
        self.assertAlmostEqual(result.cost['external_cost'], .001 * sum(e['event_type'] == 'MODEL_COMPLETED' for e in events))
        report = report_markdown({'events': events, 'agents': self.store.records(c.id, 'agent')})
        self.assertIn('outcome: **negative**', report)
        self.assertIn('not solution acceptance', report)

    async def test_continuation_preserves_outcomes_and_does_not_rerun_workers(self):
        c = self.controller(provider=OutcomeProvider(stop=True))
        first = await c.run()
        state = load_checkpoint(self.store, c.id)
        resumed = self.controller(task_from_dict(state['task']), OutcomeProvider())
        restore_controller(resumed, state, c.task.budget)
        second = await resumed.run()
        self.assertEqual(second.status, 'completed')
        self.assertEqual(len(resumed.exploration.attempts()), 2)
        self.assertFalse(any(ctx['agent']['role'] == 'worker' for ctx in resumed.provider.contexts))
        self.assertGreater(second.cost['external_cost'], first.cost['external_cost'])
        legacy = replace(c.task, organization=OrganizationV4(**{k: v for k, v in asdict(c.task.organization).items()
                                                                if k != 'final_review_slots'} | {'version': 4}))
        with self.assertRaisesRegex(ValueError, 'same saved organization'):
            restore_controller(self.controller(legacy), state, c.task.budget)
        corrupted = copy.deepcopy(state)
        next(a for a in corrupted['agents'] if a['role'] == 'worker')['status'] = 'blocked'
        with self.assertRaisesRegex(ValueError, 'investigation'):
            restore_controller(self.controller(c.task), corrupted, c.task.budget)


if __name__ == '__main__':
    unittest.main()
