"""Bounded correction controls; scripted decisions never call an external API."""
import asyncio
import copy
from dataclasses import replace

from aawf import Controller, Decision, Usage
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.diagnostics import CompletionDenied
from tests import test_investigations as base
from tests.test_investigations import OutcomeProvider, contract, report_content, v6_task
from tests.test_runtime import IdleProvider
from tests.test_work_ledger import v7_task
import unittest


class CorrectionProvider(OutcomeProvider):
    async def next(self, context, limit):
        if context['agent']['role'] == 'lead' and not self.stop and all(
                a['status'] == 'completed' for a in context['agents'] if a['role'] == 'worker'):
            own = next((a for a in context['artifact_index'] if a['type'] == 'answer'
                        and a['author'] == context['agent']['id']), None)
            if own is None:
                return Decision('publish_artifact', {'type': 'answer', 'title': 'Separate synthesis',
                    'content': {'value': 14}, 'evidence': [a['id'] for a in context['artifact_index']
                        if a['type'] == 'investigation_report']}, Usage(1, 1, .001))
            state = next(r['status'] for r in context['verification_status'] if r['artifact_id'] == own['id'])
            action, args = ('request_verification', {'artifact_id': own['id']}) if state == 'unreviewed' else (
                ('complete_agent', {'summary': 'Separate reviewed synthesis', 'artifacts': [own['id']]})
                if state == 'passed' else ('wait', {}))
            return Decision(action, args, Usage(1, 1, .001))
        if context['agent']['role'] != 'worker' or context['exploration']['assignment']['approach_index'] != 0:
            return await super().next(context, limit)
        step, last = context['agent']['step'], context['last_result']
        if step == 0:
            args = {'type': 'answer', 'title': 'Initial attempt', 'content': {'value': 15}}
            action = 'publish_artifact'
        elif step in (1, 4):
            action, args = 'check_candidate', {'artifact_id': last['id']}
        elif step == 2:
            action, args = 'publish_artifact', {'type': 'correction_plan', 'title': 'Repair arithmetic',
                'content': {'check_id': last['id'], 'diagnosis': 'Sum is one too high',
                    'change': 'Add seven twice', 'expected_result': 'Fourteen passes arithmetic'},
                'evidence': [last['artifact_id']]}
        elif step == 3:
            action, args = 'publish_artifact', {'type': 'answer', 'title': 'Corrected answer',
                'content': {'value': 14}, 'evidence': [last['id']]}
        elif step == 5:
            action, args = 'publish_artifact', {'type': 'investigation_report', 'title': 'Account',
                'content': report_content('candidate'), 'evidence': [last['artifact_id']]}
        else:
            action, args = 'complete_agent', {'summary': 'Corrected and accounted', 'artifacts': [last['id']]}
        return Decision(action, args, Usage(1, 1, .001))


class CorrectionTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = base.InvestigationTests.asyncSetUp
    asyncTearDown = base.InvestigationTests.asyncTearDown
    actors = base.InvestigationTests.actors
    publish_report = base.InvestigationTests.publish_report

    def controller(self, t=None, provider=None, checked=False, limit=2, checker=None):
        host = replace(contract(), correction_limit=limit)
        if checker is not None:
            host = replace(host, checker=checker)
        c = Controller(t or v7_task(), provider or IdleProvider(), self.store, candidate_contract=host)
        import time
        c.started = time.monotonic()
        self.controllers.append(c)
        return c

    def draft(self, c, w, value=15, evidence=()):
        return c._publish(w, 'answer', 'Candidate', {'value': value}, evidence=list(evidence))['id']

    def plan(self, c, w, failure):
        return c._publish(w, 'correction_plan', 'Repair plan', {
            'check_id': failure['id'], 'diagnosis': 'Arithmetic mismatch',
            'change': 'Recompute seven plus seven', 'expected_result': 'Fourteen'},
            evidence=[failure['artifact_id']])['id']

    def failure(self, c, w):
        return c.candidate_checks.check(w, self.draft(c, w))

    async def test_policy_is_explicit_validated_and_not_retroactive(self):
        self.assertNotIn('correction_policy', contract().descriptor())
        for limit in (0, True, '2', 11):
            with self.assertRaises(ValueError): replace(contract(), correction_limit=limit).descriptor()
        with self.assertRaises(ValueError):
            replace(contract(), correction_limit=2, check_types=('answer', 'correction_plan')).descriptor()
        with self.assertRaisesRegex(ValueError, 'V7'):
            self.controller(v6_task())
        c, _, workers = await self.actors(v7_task())
        self.assertEqual(c.candidate_checks.context(workers[0])['correction_policy']['remaining'], 2)

    async def test_failed_check_requires_owned_plan_and_changed_content(self):
        c, _, workers = await self.actors(v7_task())
        w = workers[0]; failed = self.failure(c, w)
        with self.assertRaises(CompletionDenied) as cm: self.draft(c, w, 14)
        self.assertEqual(cm.exception.diagnosis['category'], 'correction_plan_required')
        ref = self.plan(c, w, failed)
        with self.assertRaises(CompletionDenied) as cm: self.draft(c, w, 15, [ref])
        self.assertEqual(cm.exception.diagnosis['category'], 'correction_unchanged')
        with self.assertRaises(CompletionDenied): self.plan(c, workers[1], failed)
        self.assertEqual(c.candidate_checks.corrections.attempts(w), [])

    async def test_valid_correction_cache_accounting_and_review_independence(self):
        c, lead, workers = await self.actors(v7_task())
        w = workers[0]; failed = self.failure(c, w); plan = self.plan(c, w, failed)
        ref = self.draft(c, w, 14, [plan]); before = copy.deepcopy(c.ledger.totals(lead.id))
        check = c.candidate_checks.check(w, ref)
        self.assertTrue(check['passed']); self.assertFalse(c._verified(ref)); self.assertIsNone(c.final)
        self.assertEqual(check['correction']['source_check_id'], failed['id'])
        self.assertEqual(check['correction']['source_artifact_sha256'], failed['artifact_sha256'])
        self.assertTrue(c.candidate_checks.check(w, ref)['cached'])
        self.assertEqual(len(c.candidate_checks.corrections.attempts(w)), 1)
        self.assertEqual(c.ledger.totals(lead.id), before)
        reviewer = c._new_agent('Review', lead, role='verifier', verification_target=ref)
        self.assertNotIn('correction_policy', c.candidate_checks.context(reviewer))
        review_check = c.candidate_checks.check(reviewer, ref)
        self.assertTrue(review_check['passed']); self.assertNotIn('correction', review_check)
        self.assertFalse(c._verified(ref)); self.assertTrue(self.store.verify_integrity())

    async def test_passing_other_type_and_peer_plan_cannot_reset_failure(self):
        from examples import swarm_schedule as schedule
        host = replace(schedule.candidate_contract(), correction_limit=2)
        c = Controller(v7_task(), IdleProvider(), self.store, candidate_contract=host)
        self.controllers.append(c)
        lead = c._new_agent(c.task.objective, role='lead'); c.root_id = lead.id
        worker = c._new_agent(c.task.objective, lead, snapshot={'exploration': c.exploration.assignment(0)})
        bad = c._publish(worker, 'deployment_plan', 'Bad', {'starts': schedule.BASELINE, 'summary': 'Inspect'})
        failure = c.candidate_checks.check(worker, bad['id'])
        finding = c._publish(worker, 'schedule_finding', 'Finding', {'rule': 'dependency', 'job': 'schema',
            'related_job': 'backup', 'explanation': 'Backup finishes at 3 but schema starts at 2'})
        self.assertTrue(c.candidate_checks.check(worker, finding['id'])['passed'])
        with self.assertRaises(CompletionDenied):
            c._publish(worker, 'deployment_plan', 'Unplanned', {'starts': schedule.REFERENCE, 'summary': 'Fixed'})
        # Another solver's plan never authorizes this worker's correction.
        own_bad = c._publish(lead, 'deployment_plan', 'Lead bad', bad['content'])
        own_failure = c.candidate_checks.check(lead, own_bad['id'])
        peer_plan = self.plan(c, lead, own_failure)
        with self.assertRaises(CompletionDenied):
            c._publish(worker, 'deployment_plan', 'Borrowed plan', {'starts': schedule.REFERENCE, 'summary': 'Fixed'}, evidence=[peer_plan])

    async def test_stale_plan_and_prepublished_candidate_cannot_bypass(self):
        c, _, workers = await self.actors(v7_task()); w = workers[0]
        pre = self.draft(c, w, 14)
        failed = self.failure(c, w); plan = self.plan(c, w, failed)
        with self.assertRaises(CompletionDenied): c.candidate_checks.check(w, pre)
        wrong = self.draft(c, w, 16, [plan]); c.candidate_checks.check(w, wrong)
        with self.assertRaises(CompletionDenied) as cm: self.draft(c, w, 14, [plan])
        self.assertEqual(cm.exception.diagnosis['category'], 'correction_stale')
        self.assertEqual(len(c.candidate_checks.corrections.attempts(w)), 1)

    async def test_limit_preserves_evidence_and_allows_honest_accounting(self):
        c, _, workers = await self.actors(v7_task()); w = workers[0]
        failed = self.failure(c, w)
        for value in (16, 17):
            plan = self.plan(c, w, failed)
            failed = c.candidate_checks.check(w, self.draft(c, w, value, [plan]))
        with self.assertRaises(CompletionDenied) as cm: self.plan(c, w, failed)
        self.assertEqual(cm.exception.diagnosis['category'], 'correction_limit_reached')
        self.assertEqual(len(c.candidate_checks.corrections.attempts(w)), 2)
        report = self.publish_report(c, w, 'negative', [failed['artifact_id']])
        await c._complete(w, 'Attempt disproved, objective remains open', [report])
        self.assertEqual(w.status, 'completed'); self.assertIsNone(c.final)
        self.assertEqual(len(c.agents), 3)

    async def test_checker_exception_consumes_allowance_and_plan_cannot_repeat(self):
        def checker(kind, value, inputs):
            if value == {'value': 14}: raise RuntimeError('private checker internals')
            return [{'rule': 'arithmetic'}]
        c = self.controller(checker=checker)
        lead = c._new_agent(c.task.objective, role='lead'); c.root_id = lead.id
        failed = self.failure(c, lead); plan = self.plan(c, lead, failed); ref = self.draft(c, lead, 14, [plan])
        from aawf.tools import PolicyDenied
        with self.assertRaisesRegex(PolicyDenied, 'Host candidate checker failed'):
            c.candidate_checks.check(lead, ref)
        with self.assertRaises(CompletionDenied) as cm: c.candidate_checks.check(lead, ref)
        self.assertEqual(cm.exception.diagnosis['category'], 'correction_plan_used')
        self.assertEqual(len(c.candidate_checks.corrections.attempts(lead)), 1)
        self.assertNotIn('private checker internals', str(self.store.events(c.id)))

    async def test_plan_shape_passing_check_and_missing_evidence_rejected(self):
        c, _, workers = await self.actors(v7_task()); w = workers[0]
        good = c.candidate_checks.check(w, self.draft(c, w, 14))
        with self.assertRaises(CompletionDenied): self.plan(c, w, good)
        failure = c.candidate_checks.check(w, self.draft(c, w, 15))
        content = {'check_id': failure['id'], 'diagnosis': 'bad', 'change': 'fix', 'expected_result': 'pass'}
        with self.assertRaises(CompletionDenied): c._publish(w, 'correction_plan', 'Missing evidence', content)
        for bad in ({**content, 'extra': 1}, {**content, 'change': ''}, {**content, 'change': 1}):
            with self.assertRaises(CompletionDenied):
                c._publish(w, 'correction_plan', 'Malformed', bad, evidence=[failure['artifact_id']])

    async def test_continuation_keeps_attempts_usage_and_requires_same_policy(self):
        c = self.controller(provider=CorrectionProvider(stop=True))
        first = await asyncio.wait_for(c.run(), 10)
        state = load_checkpoint(self.store, c.id)
        worker = next(a for a in c.agents.values() if a.role == 'worker' and a.snapshot['exploration']['approach_index'] == 0)
        attempts = c.candidate_checks.corrections.attempts(worker)
        self.assertEqual(len(attempts), 1)
        with self.assertRaises(ValueError): self.controller(task_from_dict(state['task']), limit=3)
        resumed = self.controller(task_from_dict(state['task']), CorrectionProvider())
        before = len(self.store.events(c.id))
        restore_controller(resumed, state, c.task.budget)
        self.assertEqual(len(self.store.events(c.id)), before)
        final = await asyncio.wait_for(resumed.run(), 10)
        self.assertEqual(final.status, 'completed'); self.assertTrue(final.verified)
        self.assertEqual(resumed.candidate_checks.corrections.attempts(resumed.agents[worker.id]), attempts)
        self.assertGreater(final.cost['external_cost'], first.cost['external_cost'])  # Synthetic provider charges.
        self.assertTrue(self.store.verify_integrity())

    async def test_scheduling_controls_repair_repetition_and_exhaustion(self):
        from examples.correction_control import run_controls
        result = await run_controls()
        self.assertFalse(result['model_reasoning_evaluated'])
        self.assertTrue(all(row['control_passed'] and row['accounted_api_cost'] == 0 for row in result['cases']))

    async def test_progress_report_and_isolated_context_filter_allowance(self):
        from aawf.report import report_markdown
        c, lead, workers = await self.actors(v7_task('isolated')); w = workers[0]
        failure = self.failure(c, w); plan = self.plan(c, w, failure)
        c.candidate_checks.check(w, self.draft(c, w, 14, [plan]))
        c.work_ledger.sync()
        own = c.work_ledger.context(w)['items'][0]
        self.assertEqual(own['correction']['remaining'], 1)
        hidden = next(r for r in c.work_ledger.context(lead)['items'] if r['owner_id'] == w.id)
        self.assertNotIn('correction', hidden)
        text = report_markdown({'events': self.store.events(c.id), 'agents': self.store.records(c.id, 'agent')})
        self.assertIn('Correction checks used: 1 of 2', text)

    async def test_guidance_tracks_exact_revision_plan_and_check_without_writes(self):
        c, _, workers = await self.actors(v7_task()); w = workers[0]
        failed = self.failure(c, w)
        before = len(self.store.events(c.id))
        decision = c.candidate_checks.corrections.decision(w)
        self.assertEqual(decision['source_check_id'], failed['id'])
        self.assertEqual(decision['source_content'], {'value': 15})
        self.assertEqual(decision['stage'], 'plan_correction_or_account')
        self.assertEqual(len(self.store.events(c.id)), before)
        plan = self.plan(c, w, failed)
        self.assertEqual(c.candidate_checks.corrections.decision(w)['stage'], 'publish_revised_candidate')
        ref = self.draft(c, w, 14, [plan])
        self.assertEqual(c.candidate_checks.corrections.decision(w)['candidate_id'], ref)
        self.assertEqual(c.candidate_checks.corrections.decision(w)['stage'], 'check_revised_candidate')
        c.candidate_checks.check(w, ref)
        self.assertEqual(c.candidate_checks.corrections.decision(w)['stage'], 'no_current_failed_check')
        self.assertFalse(c._verified(ref))

    async def test_guidance_handles_exhaustion_without_telling_agent_to_retry(self):
        c, _, workers = await self.actors(v7_task()); w = workers[0]
        failed = self.failure(c, w)
        for value in (16, 17):
            plan = self.plan(c, w, failed)
            failed = c.candidate_checks.check(w, self.draft(c, w, value, [plan]))
        self.assertEqual(c.candidate_checks.corrections.decision(w)['stage'], 'allowance_exhausted')
        with self.assertRaises(CompletionDenied) as cm:
            c.candidate_checks.require(w, [failed['artifact_id']])
        self.assertIn('No new correction check', str(cm.exception))
        self.assertNotIn('Publish a correction_plan', str(cm.exception))

    async def test_guidance_bounds_source_and_preserves_honest_early_accounting(self):
        c, lead, workers = await self.actors(v7_task('isolated')); w = workers[0]
        ref = c._publish(w, 'answer', 'Large failed source', {'value': 15, 'text': 'x' * 6500})['id']
        failed = c.candidate_checks.check(w, ref)
        policy = c.candidate_checks.context(w)['correction_policy']
        self.assertNotIn('source_content', policy['current_decision'])
        self.assertEqual(policy['current_decision']['source']['arguments']['query'], ref)
        self.assertNotIn(ref, str(c.candidate_checks.context(lead)))
        self.assertEqual(c.candidate_checks.corrections.decision(lead)['stage'], 'no_current_failed_check')
        report = self.publish_report(c, w, 'negative', [ref])
        await c._complete(w, 'Closed approach honestly without claiming a solution', [report])
        self.assertEqual(w.status, 'completed')
        self.assertEqual(c.candidate_checks.corrections.attempts(w), [])
        self.assertIsNone(c.final)

    async def test_guidance_for_unsupported_type_does_not_request_impossible_plan(self):
        c, _, workers = await self.actors(v7_task()); w = workers[0]
        note = c._publish(w, 'note', 'Not a candidate', 'Inspect this note')['id']
        failed = c.candidate_checks.check(w, note)
        guidance = c.candidate_checks.corrections.decision(w)
        self.assertEqual(guidance['stage'], 'publish_supported_candidate')
        self.assertEqual(guidance['violations'], failed['violations'])
        ref = self.draft(c, w, 14)
        self.assertTrue(c.candidate_checks.check(w, ref)['passed'])
