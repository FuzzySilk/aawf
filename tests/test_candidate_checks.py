"""Host readiness gates, independent review and continuation; no paid requests."""
import asyncio
import copy
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from aawf import Controller, Task, Budget
from aawf.continuation import load_checkpoint, save_checkpoint, restore_controller, task_from_dict
from aawf.store import Store
from aawf.tools import PolicyDenied
from examples import swarm_schedule as trial
from tests.test_runtime import IdleProvider
from tests.test_continuation import SequenceProvider
from tests.test_swarm_schedule import FINDING, plan, PeerProvider


class CandidateTests(unittest.IsolatedAsyncioTestCase):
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

    def setup_controller(self, contract=None, enabled=True):
        c = Controller(Task('Inspect a schedule'), IdleProvider(), self.store,
                       candidate_contract=replace(contract or trial.candidate_contract(), completed_attempts_required=False) if enabled else None)
        self.controllers.append(c)
        c.started = time.monotonic()
        root = c._new_agent(c.task.objective, role='lead')
        c.root_id = root.id
        return c, root

    def publish(self, c, agent, content=None, kind='deployment_plan'):
        return c._publish(agent, kind, 'Candidate', plan()['content'] if content is None else content)['id']

    async def test_invalid_and_findings_never_consume_verifier_slots(self):
        c, root = self.setup_controller()
        bad = self.publish(c, root, {**plan()['content'], 'starts': dict(trial.BASELINE)})
        finding = self.publish(c, root, FINDING, 'schedule_finding')
        for ref in (bad, finding):
            with self.assertRaises(PolicyDenied):
                await c._verify(root, ref)
        self.assertEqual(len(c.agents), 1)
        self.assertFalse(any(e['event_type'] == 'VERIFICATION_STARTED' for e in self.store.events(c.id)))
        check = c.candidate_checks.check(root, bad)
        self.assertFalse(check['passed'])
        self.assertTrue(check['cached'])
        self.assertIn('dependency', {v['rule'] for v in check['violations']})
        self.assertTrue(self.store.verify_integrity())

    async def test_pass_never_approves_or_completes_and_revision_rechecks(self):
        c, root = self.setup_controller()
        ref = self.publish(c, root)
        self.assertTrue(c.candidate_checks.check(root, ref)['passed'])
        self.assertFalse(c._verified(ref))
        with self.assertRaises(PolicyDenied):
            await c._complete(root, 'Done', [ref])
        self.assertIsNone(c.final)
        other = self.publish(c, root, {**plan()['content'], 'starts': {**trial.REFERENCE, 'smoke': 11}})
        self.assertFalse(c.candidate_checks.check(root, other)['passed'])
        self.assertEqual(len(self.store.records(c.id, 'candidate_check')), 2)

    async def test_worker_requires_own_plan_and_reviewer_recomputes_assigned_only(self):
        checker = Mock(side_effect=trial.check_release_candidate)
        c, root = self.setup_controller(replace(trial.candidate_contract(), checker=checker))
        # The host copies contract inputs; observe the installed callback.
        checker = c.candidate_checks.contract.checker
        worker = c._new_agent('Worker', role='worker', parent=root)
        finding = self.publish(c, worker, FINDING, 'schedule_finding')
        with self.assertRaises(PolicyDenied):
            await c._complete(worker, 'Finding only', [finding])
        own = self.publish(c, root)
        with self.assertRaises(PolicyDenied):
            await c._complete(worker, 'Borrowed', [own])
        with self.assertRaises(PolicyDenied):
            c.candidate_checks.check(worker, own)
        c.candidate_checks.check(root, own)
        reviewer = c._new_agent('Review', role='verifier', parent=root, verification_target=own)
        self.assertEqual(c.candidate_checks.context(reviewer)['recent_checks'], [])
        checked = c.candidate_checks.check(reviewer, own)
        self.assertTrue(checked['passed'])
        self.assertEqual((checked['candidate_author_id'], checked['requested_by']), (root.id, reviewer.id))
        self.assertFalse(checked['independent_verification'])
        self.assertFalse(c._verified(own))
        legacy = {k: v for k, v in checked.items() if k not in ('requested_by', 'candidate_author_id')}
        self.store.put(c.id, 'candidate_check', legacy, 'CANDIDATE_CHECK_COMPLETED', reviewer.id)
        for view in (c.candidate_checks.context(reviewer)['recent_checks'][-1], c.candidate_checks.check(reviewer, own)):
            self.assertEqual((view['requested_by'], view['candidate_author_id']), (reviewer.id, root.id))
        self.assertNotIn('requested_by', self.store.get(c.id, 'candidate_check', legacy['id']))
        with self.assertRaisesRegex(PolicyDenied, 'replacement'):
            self.publish(c, reviewer)
        self.publish(c, reviewer, 'Reviewed the schedule', 'review_note')
        self.assertEqual(checker.call_count, 2)
        with self.assertRaises(PolicyDenied):
            c.candidate_checks.check(reviewer, finding)
        worker_plan = self.publish(c, worker)
        await c._complete(worker, 'Own valid plan', [worker_plan])
        self.assertEqual(worker.status, 'completed')

    async def test_limit_and_cache_count_attempts_without_external_charges(self):
        c, root = self.setup_controller(replace(trial.candidate_contract(), max_checks=1))
        before = copy.deepcopy(c.ledger.totals(root.id))
        first, second = self.publish(c, root), self.publish(c, root)
        c.candidate_checks.check(root, first)
        self.assertTrue(c.candidate_checks.check(root, first)['cached'])
        with self.assertRaisesRegex(PolicyDenied, 'limit'):
            c.candidate_checks.check(root, second)
        self.assertEqual(c.ledger.totals(root.id), before)

    async def test_callback_failure_is_redacted_and_counts_against_limit(self):
        def broken(*args):
            raise RuntimeError('SECRET raw host information')
        c, root = self.setup_controller(replace(trial.candidate_contract(), checker=broken, max_checks=1))
        ref = self.publish(c, root)
        with self.assertRaisesRegex(PolicyDenied, 'Host candidate checker failed') as error:
            c.candidate_checks.check(root, ref)
        self.assertNotIn('SECRET', str(error.exception))
        self.assertNotIn('SECRET', str(self.store.events(c.id)))
        self.assertEqual(self.store.records(c.id, 'candidate_check'), [])
        with self.assertRaisesRegex(PolicyDenied, 'limit'):
            c.candidate_checks.check(root, ref)

    async def test_disabled_remains_legacy_and_cannot_run_check(self):
        c, root = self.setup_controller(enabled=False)
        ref = self.publish(c, root, 'Legacy note', 'note')
        self.assertIsNone(c.candidate_checks.context(root))
        c.candidate_checks.require(root, [ref])
        with self.assertRaisesRegex(PolicyDenied, 'not enabled'):
            c.candidate_checks.check(root, ref)

    async def test_bad_callback_output_cannot_authorize_review(self):
        for output in (None, {}, [False], [{'rule': 'large', 'detail': 'x'*16001}]):
            c, root = self.setup_controller(replace(trial.candidate_contract(), checker=lambda *args: output))
            with self.assertRaisesRegex(PolicyDenied, 'checker failed'):
                await c._verify(root, self.publish(c, root))
            self.assertEqual(len(c.agents), 1)

    async def test_scripted_swarm_repairs_before_independent_review(self):
        from aawf import Decision, Usage
        class RepairProvider(PeerProvider):
            phase = 0
            async def next(self, context, limit):
                key = context['agent']['id']
                if context['agent']['role'] == 'lead' and self.states.get(key) == 2 and self.phase < 4:
                    phase = self.phase
                    self.phase += 1
                    if phase == 0:
                        self.good = context['last_result']
                        args = {**plan(), 'title': 'Invalid draft', 'content': {**plan()['content'], 'starts': dict(trial.BASELINE)}}
                        action = 'publish_artifact'
                    elif phase == 1:
                        self.bad = context['last_result']['id']
                        action, args = 'check_candidate', {'artifact_id': self.bad}
                    elif phase == 2:
                        if context['last_result']['passed']:
                            raise AssertionError('Bad candidate passed')
                        action, args = 'request_verification', {'artifact_id': self.bad}
                    else:
                        if context['last_result'].get('error_type') != 'PolicyDenied':
                            raise AssertionError('Bad candidate consumed review')
                        action, args = 'publish_artifact', {**plan(), 'title': 'Corrected final', 'evidence': self.good['evidence']}
                    return Decision(action, args, Usage(1, 1, .001))
                return await super().next(context, limit)
        with tempfile.TemporaryDirectory() as tmp:
            result = await asyncio.wait_for(trial.run(SimpleNamespace(live=True, max_cost=1, output=Path(tmp)), RepairProvider()), 10)
            self.assertTrue(result['task_acceptance_passed'])
            self.assertTrue(result['peer_use_observed'])
            self.assertEqual(result['created_roles']['verifier'], 1)
            self.assertTrue(result['audit_intact'])
            self.assertTrue(result['cost_reconciled'])
            report = (Path(tmp) / 'trace-report.md').read_text(encoding='utf-8')
            self.assertIn('Candidate self-checks', report)
            self.assertIn('Needs correction', report)
            self.assertIn('not independent approval', report)

    async def test_continuation_preserves_contract_cache_and_check_limit(self):
        contract = replace(trial.candidate_contract(), max_checks=1, completed_attempts_required=False)
        provider = SequenceProvider([('publish_artifact', {**plan(), 'title': 'Candidate'}),
                                     ('report_blocker', {'reason': 'Pause for continuation test'})])
        task = Task('Resume check', budget=Budget(max_steps_per_agent=2))
        first = Controller(task, provider, self.store, candidate_contract=contract)
        self.controllers.append(first)
        result = await first.run()
        root = first.agents[first.root_id]
        ref = self.store.records(first.id, 'artifact')[0]['id']
        first.candidate_checks.check(root, ref)
        save_checkpoint(first, result)
        state = load_checkpoint(self.store, first.id)
        saved_task = task_from_dict(state['task'])
        with self.assertRaisesRegex(ValueError, 'original host contract'):
            Controller(saved_task, IdleProvider(), self.store)
        for changed in (replace(contract, inputs={}), replace(contract, implementation_sha256='0'*64), replace(contract, max_checks=2)):
            with self.assertRaises(ValueError):
                Controller(saved_task, IdleProvider(), self.store, candidate_contract=changed)
        resumed = Controller(saved_task, IdleProvider(), self.store, candidate_contract=contract)
        self.controllers.append(resumed)
        restore_controller(resumed, state, replace(task.budget, max_steps_per_agent=4))
        lead = resumed.agents[resumed.root_id]
        self.assertTrue(resumed.candidate_checks.check(lead, ref)['cached'])
        with self.assertRaisesRegex(PolicyDenied, 'limit'):
            resumed.candidate_checks.check(lead, self.publish(resumed, lead))
        removed = Controller(task, IdleProvider(), self.store)
        with self.assertRaisesRegex(ValueError, 'same candidate-check'):
            restore_controller(removed, state, task.budget)
        old_state = copy.deepcopy(state)
        old_state['task']['context'].pop('candidate_contract')
        with self.assertRaisesRegex(ValueError, 'same candidate-check'):
            restore_controller(resumed, old_state, task.budget)


class ScheduleCheckTests(unittest.TestCase):
    def test_action_advertised_only_with_host_contract(self):
        from aawf.providers import OpenAIProvider
        provider = OpenAIProvider(api_key='test', model='test', input_price=1, output_price=1)
        for enabled in (False, True):
            ctx = {'candidate_checks': {'contract': trial.candidate_contract().descriptor()}} if enabled else {}
            payload = provider._payload(ctx, 100)
            function = next(t for t in payload['tools'] if t['name'] == 'aawf_action')
            self.assertEqual('check_candidate' in function['parameters']['properties']['action']['enum'], enabled)

    def test_false_findings_and_concrete_counterexamples(self):
        inputs = trial.candidate_contract().inputs
        self.assertEqual(trial.check_release_candidate('schedule_finding', FINDING, inputs), [])
        false = {'rule': 'resource', 'job': 'backup', 'related_job': 'copy', 'explanation': 'Overlap'}
        self.assertTrue(trial.check_release_candidate('schedule_finding', false, inputs))
        self.assertEqual(trial.check_release_candidate('deployment_plan', plan()['content'], inputs), [])
        for starts in (trial.BASELINE, {**trial.REFERENCE, 'smoke': 11}, {**trial.REFERENCE, 'cutover': 15}):
            result = trial.check_release_candidate('deployment_plan', {**plan()['content'], 'starts': starts}, inputs)
            self.assertTrue(result)
            self.assertTrue(all('starts' not in issue for issue in result))
        self.assertNotIn('reference', str(inputs).lower())

    def test_invalid_contract_fails_closed(self):
        for changes in ({'name': None}, {'implementation_sha256': 4}, {'max_checks': True}, {'worker_submission_required': 1}):
            with self.assertRaises(ValueError):
                replace(trial.candidate_contract(), **changes).descriptor()
