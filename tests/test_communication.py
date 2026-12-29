import asyncio
import json
import os
import tempfile
import time
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

from aawf import Budget, Controller, Decision, Features, Organization, OrganizationV2, OrganizationV3, Task, Usage
from aawf.continuation import load_checkpoint, restore_controller, save_checkpoint
from aawf.gui import validate_request
from aawf.report import report_markdown
from aawf.sandbox import enable_program_workflow
from aawf.store import Store, canonical
from aawf.tools import FileWorkspace, PolicyDenied, Registry, Tool
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks


def team(policy='direct_peer', **options):
    return Task('Combine independent worker contributions', fixed_subtasks=('A', 'B'), features=Features(mode='fixed'),
                organization=OrganizationV3(population='fixed', workers=2, **{'communication': policy, **options}))


class CommunicationTests(unittest.IsolatedAsyncioTestCase):
    def test_completion_policy_requires_opt_in_and_protects_experiments(self):
        request = dict(request_id='policy-check', objective='Compare evidence',
                       preset='collaborative_swarm', swarm_exchange='autonomous')
        task = validate_request(dict(request, swarm_completion='accounted'))[2]
        self.assertEqual(task.context['swarm_completion'], 'accounted')
        for change in [dict(swarm_completion='other'), dict(swarm_exchange='scheduled'),
                       dict(preset='controlled_experiment', team=dict(strategy='collaborative_exploration',
                                                                      communication='direct_peer'))]:
            with self.assertRaises(ValueError):
                validate_request({**request, 'swarm_completion': 'accounted', **change})

    async def test_own_attachment_and_received_citation_are_separate(self):
        c, lead, a, b = self.exchange_team('autonomous')
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        own, peer = [c._context(w)['task']['assigned_evidence']['id'] for w in (a, b)]
        self.assertEqual(c._context(b)['task']['packet_permissions']['cite_only'], [])
        await c.dispatch(a, 'message_agent', dict(agent_id=b.id, message='Source', attach_source=True))
        self.assertEqual(c._context(b)['task']['packet_permissions'],
                         {'attachable': [peer], 'cite_only': [own]})
        args = dict(type='finding', title='Both', content=own + ' and ' + peer, attach_source=True)
        result = await c.dispatch(b, 'publish_artifact', args)
        self.assertEqual([s['id'] for s in c._artifact(result['id'])['host_evidence']], [peer])
        for invalid in (dict(attach_source=1), dict(attach_source=False, evidence_refs=[own]),
                        dict(attach_source=True, evidence_refs=[peer])):
            with self.assertRaises(PolicyDenied):
                await c.dispatch(b, 'broadcast', dict(message='invalid', **invalid))
        with self.assertRaises(PolicyDenied):
            await c.dispatch(lead, 'broadcast', dict(message='no packet', attach_source=True))

    async def test_review_receives_only_authorized_host_packets(self):
        c, lead, a, b = self.exchange_team('autonomous')
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        c.task.context['swarm_completion'] = 'accounted'
        c._send(a, lead.id, 'confidential question', type='QUESTION')
        ctx = c._context(lead)
        self.assertEqual(len(ctx['coordination']['open_requests']), 1)
        self.assertIn(b.id, ctx['coordination']['active_workers'])
        self.assertNotIn('review_sources', ctx)
        packet_id = c._context(a)['task']['assigned_evidence']['id']
        attached = c._publish(a, 'finding', 'Private analysis', 'worker deduction', evidence_refs=[packet_id])
        c._publish(b, 'finding', 'Unattached', 'other deduction')
        target = c._publish(lead, 'finding', 'Target', 'Candidate')
        c._publish(a, 'finding', 'Too late', 'more deductions', evidence_refs=[packet_id])
        reviewer = c._new_agent('Review', lead, role='verifier', verification_target=target['id'])
        c.runners[reviewer.id].cancel()
        self.assertNotIn('review_sources', c._context(reviewer))
        c.task.context['review_packets'] = True
        review = c._context(reviewer)
        self.assertEqual(review['review_sources']['packets'],
                         [c._context(w)['task']['assigned_evidence'] for w in (a, b)])
        self.assertEqual(review['review_sources']['publication_sources'], {attached['id']: packet_id})
        self.assertNotIn('worker deduction', canonical(review))
        self.assertNotIn('confidential question', canonical(review))
        self.assertNotIn('review_sources', c._context(a))
        for bad in ('yes', 1):
            with self.assertRaises(ValueError):
                replace(c.task, context=dict(c.task.context, review_packets=bad))

    def test_accounted_program_settings(self):
        request = dict(request_id='program-policy', objective='Fix ledger',
                       preset='collaborative_swarm', swarm_exchange='autonomous',
                       python_sandbox=True, swarm_completion='accounted')
        task = validate_request(request)[2]
        self.assertTrue(task.require_verification)
        self.assertTrue(task.context['python_sandbox'])
        with self.assertRaisesRegex(ValueError, 'fixed file assignments'):
            validate_request(dict(request, fixed_file_assignments=[[] for _ in range(task.organization.workers)]))

    def test_rejected_reviews_stop_even_if_the_missing_quote_changes(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from aawf.agent_execution import repeated_rejection
        controller = Mock()
        agent = SimpleNamespace(role='verifier', status='running', history=[])
        action = SimpleNamespace(action='verification_report')
        for i in range(3):
            result = dict(error_type='PolicyDenied', error=f'criterion_{i}: target_quotes item {i} absent')
            repeated_rejection(controller, agent, action, result)
            agent.history.append(dict(action=action.action, result=result))
            if i == 1:
                self.assertIn('repeat_warning', result)
                self.assertEqual(agent.status, 'running')
        self.assertEqual(agent.status, 'blocked')
        controller._save_agent.assert_called_once_with(agent, 'AGENT_STALLED')

    async def test_accounted_requires_work_before_final_and_independent_review(self):
        c, lead, a, b = self.exchange_team('autonomous')
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        a.turns_used = b.turns_used = 1
        c._send(a, lead.id, 'observation')
        c._block(a, 'unresolved')
        early = c._publish(lead, 'finding', 'Early', 'before B')
        draft = c._publish(b, 'finding', 'Partial', 'work in progress')
        b.status, b.summary = 'failed', 'provider failed'
        c._save_agent(b, 'AGENT_FAILED')
        final = c._publish(lead, 'finding', 'Final', 'combined answer')
        with self.assertRaises(PolicyDenied):
            c.admission.completion_check([final['id']])
        c.task.context['swarm_completion'] = 'accounted'
        c.admission.completion_check([final['id']])
        for ref in (early['id'], draft['id']):
            with self.assertRaises(PolicyDenied):
                c.admission.completion_check([ref])
        from aawf.runtime_rules import VerificationRequired
        with self.assertRaises(VerificationRequired):
            await c._complete(lead, 'answer', [final['id']])
        for status in ('cancelled', 'paused', 'running', 'budget_exhausted'):
            a.status = status
            with self.assertRaises(PolicyDenied):
                c.admission.completion_check([final['id']])

    async def test_unsubstantiated_stop_cannot_count(self):
        c, lead, a, b = self.exchange_team('autonomous')
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        c.task.context['swarm_completion'] = 'accounted'
        a.turns_used = b.turns_used = 1
        c._send(a, b.id, 'private peer exchange')
        c._block(a, 'no evidence visible to lead')
        await c._complete(b, 'done')
        self.assertEqual(c.exchange.exceptions(), {})
        with self.assertRaisesRegex(PolicyDenied, 'prior contribution'):
            c.admission.completion_check()

    async def test_accounted_exploration_reserved_review_and_resume(self):
        from tests.test_exploration import ExplorationProvider
        class Partial(ExplorationProvider):
            async def next(self, context, limit):
                a = context['agent']
                if a.get('fixed_worker_number') == 2 and a['step']:
                    return Decision('report_blocker', {'reason': 'alternative failed'})
                if a['role'] == 'lead':
                    # The scripted provider waits only for workers still owing submissions.
                    context['agents'] = [row for row in context['agents']
                                         if row['id'] not in context['worker_exceptions']]
                return await super().next(context, limit)
        task = validate_request(dict(request_id='accounted-resume', objective='Find twice seven',
            preset='collaborative_swarm', swarm_exchange='autonomous', swarm_completion='accounted',
            team={'final_review_slots': 1, 'verifier_slots': 1}))[2]
        first = self.controller(task, Partial(stop=True))
        result = await asyncio.wait_for(first.run(), 10)
        self.assertEqual(result.status, 'blocked')
        state = load_checkpoint(first.store, first.id)
        strict = replace(task, context={**task.context, 'swarm_completion': 'strict'})
        with self.assertRaisesRegex(ValueError, 'completion policy'):
            restore_controller(self.controller(strict), state, task.budget)
        host = self.controller(task, None)
        restore_controller(host, state, task.budget, finalization_only=True)
        self.assertEqual(host.agents[host.root_id].status, 'blocked')
        with self.assertRaisesRegex(RuntimeError, 'single-use'):
            await host.run()
        resumed = self.controller(task, Partial())
        restore_controller(resumed, state, task.budget)
        result = await asyncio.wait_for(resumed.run(), 10)
        self.assertTrue(result.verified, [(a.status, a.summary) for a in resumed.agents.values()])
        self.assertEqual([a.status for a in resumed.exchange.workers()], ['completed', 'blocked'])
        self.assertEqual([a.turns_used for a in resumed.exchange.workers()], [2, 2])
        self.assertEqual(len(resumed.exploration.attempts()), 1)
        events = [e for e in self.store.events(first.id) if e['event_type'] == 'SWARM_COMPLETION_ACCOUNTED']
        self.assertEqual(len(events[0]['payload']['worker_exceptions']), 1)
        report = report_markdown(dict(events=self.store.events(first.id), results=[result.to_dict()],
                                      agents=self.store.records(first.id, 'agent')))
        self.assertIn('Worker 2 remained blocked', report)

    def test_dashboard_exchange_policy(self):
        for mode in ('scheduled', 'autonomous'):
            task = validate_request(dict(request_id='exchange-test', objective='Combine',
                                         preset='collaborative_swarm', swarm_exchange=mode))[2]
            self.assertEqual(task.context['swarm_exchange'], mode)
            with self.assertRaises(ValueError):
                replace(team('isolated'), context={'swarm_exchange': mode})
        with self.assertRaises(ValueError):
            replace(team(), context={'swarm_exchange': 'unknown'})

    def exchange_team(self, mode, provider=None, **options):
        c = self.controller(replace(team(**options), context={'swarm_exchange': mode},
                                    evidence_packets=('one', 'two')), provider)
        lead = c._new_agent('Lead', role='lead')
        c.root_id = lead.id
        workers = [c._new_agent(str(n), lead, fixed_worker_number=n) for n in (1, 2)]
        for runner in c.runners.values():
            runner.cancel()
        return c, lead, *workers

    async def test_lead_overview_reflects_visible_drafts_and_direct_mail_only(self):
        c, lead, a, b = self.exchange_team('autonomous')
        first = c._context(lead)
        c._send(a, b.id, 'peer only?', evidence_refs=[c._context(a)['task']['assigned_evidence']['id']])
        c._send(lead, a.id, 'What happened?', type='QUESTION')
        draft = c._publish(a, 'finding', 'Partial', 'observed ' + 'x' * 3000)
        view = c._context(lead)['lead_overview']
        self.assertNotIn('peer only', canonical(view))
        row = view['workers'][0]
        self.assertEqual(row['packet'], 'not_received')
        self.assertEqual(row['latest_publication']['id'], draft['id'])
        self.assertTrue(row['latest_publication']['truncated'])
        self.assertFalse(row['latest_request']['later_message_in_return'])
        self.assertNotIn('lead_overview', c._context(b))
        with self.assertRaisesRegex(PolicyDenied, 'changed during'):
            c.exchange.check_blocker(lead, first)
        ref = c._context(a)['task']['assigned_evidence']['id']
        m = c._send(a, lead.id, 'Here', evidence_refs=[ref])
        c._publish(a, 'finding', 'Updated', 'new draft')
        row = c._context(lead)['lead_overview']['workers'][0]
        self.assertEqual(row['latest_publication']['preview'], 'new draft')
        self.assertEqual(row['packet'], 'received')
        self.assertEqual(row['source_message_id'], m['id'])
        self.assertTrue(row['latest_request']['later_message_in_return'])
        self.assertNotIn('lead_overview', c._context(a))

    async def test_dependencies_require_delivered_direct_reply_and_survive_restart(self):
        from aawf.continuation import checkpoint_state
        c, lead, a, b = self.exchange_team('autonomous')
        request = c._message(a, b.id, 'Please provide private count')
        reply = dict(reply_to=request['id'], response='zero')
        with self.assertRaises(PolicyDenied):
            c._message(b, a.id, 'premature', **reply)
        self.assertEqual(c._context(a)['dependencies']['your_requests'][0]['status'], 'pending_delivery')
        self.assertNotIn('requests_to_you', c._context(b, deliver_messages=False)['dependencies'])
        self.assertEqual(c._context(b)['dependencies']['requests_to_you'][0]['status'], 'open')
        with self.assertRaises(PolicyDenied):
            c._message(b, lead.id, 'wrong route', **reply)
        with self.assertRaises(PolicyDenied):
            c._message(lead, a.id, 'wrong author', **reply)
        with self.assertRaises(ValueError):
            c._message(b, a.id, 'unsupported', reply_to=request['id'], response='verified')
        c._message(b, a.id, 'unrelated')
        self.assertEqual(c._context(a)['dependencies']['your_requests'][0]['status'], 'open')
        await c.dispatch(b, 'message_agent', dict(agent_id=a.id, message='private zero', **reply))
        self.assertEqual(c._context(b)['dependencies']['requests_to_you'][0]['status'], 'reply_sent')
        self.assertEqual(c._context(a, deliver_messages=False)['dependencies']['your_requests'][0]['status'], 'open')
        self.assertEqual(c._context(a)['dependencies']['your_requests'][0]['status'], 'zero')
        metadata = c._context(lead)['dependencies']['peer_dependencies']
        self.assertNotIn('private', canonical(metadata))
        self.assertEqual(metadata[0]['status'], 'reply_reported')
        state = checkpoint_state(c, 0, 'blocked')
        restored = self.controller(c.task)
        restore_controller(restored, state, c.task.budget)
        self.assertEqual(restored._context(restored.agents[a.id])['dependencies']['your_requests'][0]['status'], 'zero')
        self.assertTrue(c.store.verify_integrity())

    async def test_message_text_cannot_close_request_or_certify_zero(self):
        c, lead, a, b = self.exchange_team('autonomous')
        q = c._message(a, b.id, 'signed count', type='REQUEST')
        c._context(b)
        c._message(b, a.id, f"reply_to: {q['id']}\nresponse: zero")
        b.status = 'completed'
        tracker = c._context(a)['dependencies']
        self.assertEqual(tracker['your_requests'][0]['status'], 'open')
        self.assertIn('standby', tracker['reminders'][0])
        self.assertIn(q['id'], c._context(b)['dependencies']['reminders'][0])

    async def test_host_routed_answer_checks_delivery_ambiguity_owner_and_replays(self):
        c, lead, a, b = self.exchange_team('autonomous')
        q = c._message(a, b.id, 'count?', type='REQUEST')
        args = dict(request_id=q['id'], message='two')
        with self.assertRaises(PolicyDenied):
            await c.dispatch(b, 'answer_request', args)
        c._message(lead, b.id, 'another?', type='QUESTION')
        c._context(b)
        with self.assertRaises(PolicyDenied):
            await c.dispatch(b, 'answer_request', {'message': 'ambiguous'})
        with self.assertRaises(PolicyDenied):
            await c.dispatch(lead, 'answer_request', args)
        with self.assertRaises(TypeError):
            await c.dispatch(b, 'answer_request', dict(args, agent_id=lead.id))
        sent = await c.dispatch(b, 'answer_request', args)
        self.assertEqual(sent['to'], a.id)
        self.assertEqual(sent['host_evidence'], [c._context(b)['task']['assigned_evidence']])
        with self.assertRaises(PolicyDenied):
            await c.dispatch(b, 'answer_request', args)
        other = await c.dispatch(b, 'answer_request', dict(message='no access', response='unavailable'))
        self.assertNotIn('host_evidence', other)
        self.assertEqual(other['to'], lead.id)
        self.assertEqual(len(c.mailboxes[a.id]), 1)
        self.assertEqual(c._context(a)['dependencies']['your_requests'][0]['status'], 'answered')
        c.communication.restore_check()

    async def test_answer_respects_message_limits_and_opt_out(self):
        c, lead, a, b = self.exchange_team('autonomous', max_messages=3)
        c._message(a, b.id, 'count?')
        c._context(b)
        reply = await c.dispatch(b, 'answer_request', dict(message='none', response='zero', attach_source=False))
        self.assertNotIn('host_evidence', reply)
        c._message(a, b.id, 'which?')
        c._context(b)
        with self.assertRaises(PolicyDenied):
            await c.dispatch(b, 'answer_request', dict(message='overflow'))
        self.assertEqual(c.communication.usage()['messages'], 3)

    async def test_single_automatic_standby_reuses_request_and_preserves_work(self):
        class FinishFirst(IdleProvider):
            async def next(self, context, limit):
                if context['agent'].get('standby_from'):
                    self.request = context['dependencies']['standby_request']
                    return Decision('answer_request', {'message': 'two'}, Usage(5, 3, 0.01))
                return Decision('complete_agent', {'summary': 'original'})
        provider = FinishFirst()
        c, lead, a, b = self.exchange_team('autonomous', provider)
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        q = c._message(a, b.id, 'first?')
        c._message(a, b.id, 'second?')
        await c._run_agent(b)
        await asyncio.wait_for(c.runners[b.id], 3)
        self.assertEqual(provider.request['id'], q['id'])
        self.assertEqual((b.status, b.summary, b.standby_count), ('completed', 'original', 1))
        self.assertEqual(c.mailboxes[a.id][0]['reply_to'], q['id'])
        self.assertEqual(c.mailboxes[a.id][0]['host_evidence'][0]['text'], 'two')
        c.exchange.recover_request(b)
        self.assertEqual(c.communication.usage()['messages'], 3)
        self.assertEqual(sum(e['event_type']=='DEPENDENCY_STANDBY' for e in c.store.events()), 1)
        self.assertAlmostEqual(c.ledger.totals(c.root_id)['external_cost'], .01)
        self.assertTrue(c.store.verify_integrity())

    async def test_recovery_skips_inflight_replies_and_inactive_requesters(self):
        c, lead, a, b = self.exchange_team('autonomous')
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        c._message(a, b.id, 'count?')
        c._context(b)
        await c.dispatch(b, 'answer_request', dict(message='none', response='zero'))
        c._message(lead, b.id, 'lead question?')
        c._context(b)
        b.status = 'completed'
        c.exchange.recover_request(b)
        self.assertEqual(b.standby_count, 0)
        b.status = 'running'
        c._message(a, b.id, 'new question?')
        c._context(b)
        a.status = b.status = 'completed'
        c.exchange.recover_request(b)
        self.assertEqual(b.standby_count, 0)

    async def test_request_fanout_repeats_and_unknown(self):
        c, lead, a, b = self.exchange_team('autonomous')
        c._broadcast(a, 'Provide count', category='question')
        for actor in (lead, b):
            req = c._context(actor)['dependencies']['requests_to_you'][0]
            self.assertEqual(req['status'], 'open')
        c._message(b, lead.id, 'same facts')
        c._message(b, lead.id, ' SAME   facts ')
        warnings = c._context(b)['dependencies']['reminders']
        self.assertTrue(any('Repeated' in x for x in warnings))
        self.assertTrue(any('Worker 1' in x for x in warnings))
        c._message(b, a.id, 'No access', reply_to=req['id'], response='unavailable')
        self.assertEqual({r['status'] for r in c._context(a)['dependencies']['your_requests']},
                         {'open', 'unavailable'})
        c._message(b, lead.id, 'new information')
        self.assertNotIn('reminders', c._context(b)['dependencies'])
        other, root, *_ = self.exchange_team('scheduled')
        self.assertNotIn('dependencies', other._context(root))

    async def test_overview_opt_in(self):
        c, lead, a, b = self.exchange_team('scheduled')
        self.assertNotIn('lead_overview', c._context(lead))

    async def test_stale_lead_blocker_refreshes_once(self):
        c, lead, a, b = self.exchange_team('autonomous')
        context = c._context(lead)
        c.exchange.check_blocker(lead, context)
        await c.dispatch(a, 'complete_agent', {'summary': 'result arrived'})
        with self.assertRaisesRegex(PolicyDenied, 'changed during'):
            c.exchange.check_blocker(lead, context)
        refreshed = c._context(lead)
        self.assertTrue(any(row['summary'] == 'result arrived' for row in refreshed['agents']))
        c._send(b, lead.id, 'more news')
        c.exchange.check_blocker(lead, refreshed)
        await c.dispatch(lead, 'report_blocker', {'reason': 'still missing evidence'})
        self.assertEqual(lead.status, 'blocked')

    async def test_scheduled_continuation_does_not_repeat_exchange(self):
        from tests.test_exploration import ExplorationProvider, task
        original = task(context={'swarm_exchange': 'scheduled'})
        c = self.controller(original, ExplorationProvider(stop=True))
        result = await asyncio.wait_for(c.run(), 10)
        self.assertEqual(result.status, 'blocked')
        save_checkpoint(c, result)
        state = load_checkpoint(c.store, c.id)
        changed = self.controller(task(context={'swarm_exchange': 'autonomous'}))
        with self.assertRaisesRegex(ValueError, 'exchange'):
            restore_controller(changed, state, original.budget)
        resumed = self.controller(original, ExplorationProvider())
        restore_controller(resumed, state, original.budget)
        result = await asyncio.wait_for(resumed.run(), 10)
        self.assertTrue(result.verified)
        self.assertEqual(len(c.store.records(c.id, 'message')), 4)
        self.assertEqual(sum(e['event_type'] == 'SCHEDULED_EXCHANGE' for e in c.store.events(c.id)), 1)

    async def test_standby_rejects_redirection_and_preserves_submission(self):
        class Redirect(IdleProvider):
            async def next(self, context, limit):
                return Decision('message_agent', {'agent_id': b.id, 'message': 'wrong recipient'})
        c, lead, a, b = self.exchange_team('autonomous', Redirect())
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        await c.dispatch(a, 'complete_agent', {'summary': 'original'})
        c._send(lead, a.id, 'question')
        await c.runners[a.id]
        self.assertEqual(a.status, 'completed')
        self.assertEqual(a.summary, 'original')
        self.assertFalse(c.mailboxes[b.id])
        self.assertTrue(any(e['event_type'] == 'STANDBY_UNANSWERED' for e in c.store.events(c.id)))

    async def test_scheduled_round_single_slot_through_review(self):
        from tests.test_exploration import ExplorationProvider, task
        provider = ExplorationProvider()
        c = self.controller(task(context={'swarm_exchange': 'scheduled'}), provider)
        result = await asyncio.wait_for(c.run(), 10)
        self.assertTrue(result.verified, [(a.status, a.summary) for a in c.agents.values()])
        second = [x for x in provider.contexts if x['agent']['role'] == 'worker' and x['agent']['step'] == 1]
        self.assertEqual([len(x['messages']) for x in second], [1, 1])
        self.assertEqual(len(c.exploration.attempts()), 2)

    def test_local_standby_binds_reply_to_sender(self):
        from aawf.ollama import OllamaProvider, REPLY_SCHEMA
        model = OllamaProvider('local')
        def response(endpoint, body):
            if endpoint == '/api/show':
                return {'model_info': {'local': True}}
            self.assertEqual(body['format'], REPLY_SCHEMA)
            return dict(done=True, done_reason='stop', prompt_eval_count=12, eval_count=9,
                        message={'content': json.dumps(dict(message='one', attach_source=True))})
        model.post = response
        decision = model.generate({'agent': {'standby_from': 'requester'},
                                   'task': {'assigned_evidence': {'id': 'packet'}}}, 300)
        self.assertEqual(decision.arguments, dict(agent_id='requester', message='one', evidence_refs=['packet']))
        routed = model.generate({'agent': {'standby_from': 'requester'},
                                 'dependencies': {'standby_request': {'id': 'original'}}}, 300)
        self.assertEqual(routed.action, 'answer_request')
        self.assertEqual(routed.arguments, dict(message='one', attach_source=True))

    async def test_scheduled_round(self):
        c, lead, a, b = self.exchange_team('scheduled')
        draft = c._publish(a, 'finding', 'First', 'first finding')
        barrier = asyncio.create_task(c.exchange.before_turn(a))
        await asyncio.sleep(0)
        self.assertFalse(barrier.done())
        self.assertFalse(c.mailboxes[b.id])
        with self.assertRaises(PolicyDenied):
            await c.dispatch(b, 'complete_agent', {'summary': 'early'})
        c._publish(b, 'finding', 'Second', 'second finding')
        await asyncio.wait_for(barrier, 1)
        self.assertEqual(len(c.mailboxes[lead.id]), 2)
        note = c.mailboxes[b.id][0]
        self.assertEqual(note['host_evidence'][0]['text'], 'one')
        self.assertEqual(note['artifact_refs'], [draft['id']])
        c._publish(a, 'finding', 'Revision', 'updated')
        self.assertEqual(len(c.store.records(c.id, 'message')), 4)

    async def test_scheduled_limit_no_partial_delivery(self):
        c, lead, a, b = self.exchange_team('scheduled', max_messages=3)
        c._publish(a, 'finding', 'First', 'draft')
        with self.assertRaises(PolicyDenied):
            c._publish(b, 'finding', 'Second', 'draft')
        self.assertFalse(c.store.records(c.id, 'message'))
        c._block(b, 'limit')
        await asyncio.wait_for(c.exchange.before_turn(a), 1)
        self.assertEqual(a.status, 'blocked')

    async def test_mail_during_completion_then_bounded_standby(self):
        class Answer(IdleProvider):
            async def next(self, context, limit):
                return Decision('message_agent', {'agent_id': context['agent']['standby_from'],
                    'message': 'reply', 'evidence_refs': [context['task']['assigned_evidence']['id']]})
        c, lead, a, b = self.exchange_team('autonomous', Answer())
        # Drive the first submission manually, before the original runner starts.
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        c._context(a)
        c._send(b, a.id, 'arrived during inference')
        with self.assertRaisesRegex(PolicyDenied, 'New mail'):
            await c.dispatch(a, 'complete_agent', {'summary': 'done'})
        self.assertEqual(c._context(a)['messages'][0]['message'], 'arrived during inference')
        await c.dispatch(a, 'complete_agent', {'summary': 'done'})
        c._broadcast(lead, 'active only')
        self.assertFalse(c.mailboxes[a.id])
        for sender in (lead, b):
            c._send(sender, a.id, 'follow up')
            with self.assertRaises(PolicyDenied):
                c._send(sender, a.id, 'duplicate')
            await asyncio.wait_for(c.runners[a.id], 2)
            self.assertEqual((a.status, a.summary), ('completed', 'done'))
            self.assertEqual(c.mailboxes[sender.id][-1]['host_evidence'][0]['text'], 'one')
        self.assertEqual(a.turns_used, 2)
        with self.assertRaises(PolicyDenied):
            c._send(lead, a.id, 'third request')

    def test_dashboard_relay_requires_explicit_autonomous_permission(self):
        config = dict(request_id='relay-test', objective='Combine', preset='collaborative_swarm',
                      evidence_packets=['one', 'two'], swarm_exchange='autonomous')
        self.assertFalse(validate_request(config)[2].context.get('relay_evidence'))
        self.assertTrue(validate_request(dict(config, relay_evidence=True))[2].context['relay_evidence'])
        for changes in (dict(swarm_exchange='scheduled'), dict(evidence_packets=[]), dict(relay_evidence='yes')):
            with self.assertRaises(ValueError):
                validate_request({**config, 'relay_evidence': True, **changes})

    async def test_relay_preserves_privacy_lineage_and_limits_across_restart(self):
        from aawf.continuation import checkpoint_state
        from aawf.validation import check_packet_references
        c, lead, a, b = self.exchange_team('autonomous', max_messages=2)
        c.task.context.update(relay_evidence=True, swarm_completion='accounted')
        source = c._context(a)['task']['assigned_evidence']
        m = c._send(a, b.id, 'private peer note', evidence_refs=[source['id']])
        self.assertEqual(c._context(lead)['lead_overview']['workers'][0]['packet'], 'not_received')
        c._context(b)
        c._publish(b, 'finding', 'Use', source['id'])
        c._context(lead, deliver_messages=False)
        first = c._publish(lead, 'finding', 'Draft', source['id'])
        self.assertEqual(first['citation_readiness']['missing'], [source['id']])
        with self.assertRaises(PolicyDenied):
            check_packet_references(c, first)
        a.status, a.turns_used, a.summary = 'failed', 1, 'stopped'
        c._save_agent(a, 'AGENT_FAILED')
        view = c._context(lead)
        self.assertNotIn('private peer note', canonical(view))
        self.assertEqual(view['lead_overview']['workers'][0]['host_evidence'], [source])
        self.assertIn(a.id, view['worker_exceptions'])
        self.assertNotIn(a.id, c.exchange.exceptions([first['id']]))
        final = c._publish(lead, 'finding', 'Final', source['id'])
        self.assertTrue(final['citation_readiness']['ready'])
        check_packet_references(c, final)
        lineage = [e['payload'] for e in c.store.events(c.id) if e['event_type']=='SOURCE_LINEAGE']
        self.assertEqual(lineage[0]['citations'][source['id']], {'message': m['id']})
        self.assertEqual(lineage[-1]['citations'][source['id']], {'relay': m['id']})
        state = checkpoint_state(c, 0, 'blocked')
        restored = self.controller(c.task)
        restore_controller(restored, state, c.task.budget)
        restored._context(restored.agents[lead.id])
        self.assertEqual(restored.communication.usage()['messages'], 2)
        self.assertEqual(len(c.store.records(c.id, 'relay')), 1)
        check_packet_references(restored, final)
        with self.assertRaisesRegex(ValueError, 'relay policy'):
            restore_controller(self.controller(replace(c.task, context=dict(c.task.context, relay_evidence=False))),
                               state, c.task.budget)
        self.assertTrue(c.store.verify_integrity())

    async def test_visible_attachment_avoids_relay_and_forged_relay_fails_restore(self):
        c, lead, a, b = self.exchange_team('autonomous')
        c.task.context['relay_evidence'] = True
        source = c._context(a)['task']['assigned_evidence']
        m = c._send(a, b.id, 'original', evidence_refs=[source['id']])
        c._context(b)
        c._publish(a, 'finding', 'Published', 'summary', evidence_refs=[source['id']])
        c._context(lead)
        self.assertEqual(c.communication.usage()['messages'], 1)
        self.assertFalse(c.store.records(c.id, 'relay'))
        bad = dict(id=source['id'], owner=a.id, to=lead.id, message_id=m['id'],
                   host_evidence=[dict(source, text='forged')])
        c.store.put(c.id, 'relay', bad, 'INVALID_FIXTURE', lead.id)
        with self.assertRaisesRegex(ValueError, 'relay'):
            c.communication.restore_check()

    async def test_relay_requires_real_attachment_permission_and_budget(self):
        from aawf.validation import check_packet_references
        for enabled, cap, attach in [(False, 4, True), (True, 1, True), (True, 4, False)]:
            c, lead, a, b = self.exchange_team('autonomous', max_messages=cap)
            c.task.context['relay_evidence'] = enabled
            ref = c._context(a)['task']['assigned_evidence']['id']
            c._send(a, b.id, ref, evidence_refs=[ref] if attach else [])
            c._context(b)
            c._context(lead)
            self.assertFalse(c.store.records(c.id, 'relay'))
            draft = c._publish(lead, 'finding', 'Unsupported', ref+' source-9-forged')
            self.assertEqual(draft['citation_readiness']['missing'], sorted([ref,'source-9-forged']))
            with self.assertRaises(PolicyDenied):
                check_packet_references(c, draft)

    def test_dashboard_evidence_packet_validation(self):
        config = dict(request_id='source-attachment', objective='Combine sources',
                      preset='collaborative_swarm', evidence_packets=['one', ''])
        task = validate_request(config)[2]
        self.assertEqual(task.evidence_packets, ('one', ''))
        for packets in (['only one'], ['a', 'b', 'c'], ['a', None], ['x'*8193,''], 'ab'):
            with self.assertRaises(ValueError):
                validate_request(dict(config, evidence_packets=packets))
        with self.assertRaises(ValueError):
            validate_request(dict(config, preset='solo'))

    async def test_attached_publication_requires_receipt_and_preserves_original(self):
        from aawf.validation import check_packet_references
        c, lead, a, b = self.exchange_team('autonomous')
        source = c._context(a)['task']['assigned_evidence']
        args = dict(type='finding', title='Rules', content='my opinion', evidence_refs=[source['id']])
        with self.assertRaises(PolicyDenied):
            await c.dispatch(b, 'publish_artifact', args)
        with self.assertRaises(PolicyDenied):
            await c.dispatch(a, 'publish_artifact', dict(args, evidence_refs=[source]))
        self.assertFalse(c.store.records(c.id, 'artifact'))
        item = await c.dispatch(a, 'publish_artifact', args)
        self.assertEqual(item['host_evidence'], [source])
        self.assertEqual(item['evidence'], [])
        item['host_evidence'][0]['text'] = 'forged'
        c._publish(a, 'finding', 'Later', 'no source')
        citation = dict(author=lead.id, content=source['id'])
        preview = c._context(lead, deliver_messages=False)
        self.assertIn('Omit evidence_refs', preview['task']['evidence_policy'])
        with self.assertRaises(PolicyDenied):
            await c.dispatch(lead, 'publish_artifact', args)
        with self.assertRaises(PolicyDenied):
            check_packet_references(c, citation)
        for _ in range(2):
            row = c._context(lead)['lead_overview']['workers'][0]
            self.assertEqual(row['packet'], 'received')
            self.assertEqual(row['host_evidence'], [source])
        check_packet_references(c, citation)
        self.assertEqual(sum(e['event_type']=='OVERVIEW_EVIDENCE_DELIVERED' for e in c.store.events()), 1)
        with self.assertRaises(PolicyDenied):
            check_packet_references(c, dict(citation, author=b.id))
        c._read_artifacts(b, [item['id']])
        check_packet_references(c, dict(citation, author=b.id))
        c.communication.restore_check()
        c.store.put(c.id, 'artifact', item, 'INVALID_FIXTURE', a.id)
        with self.assertRaises(ValueError):
            c.communication.restore_check()

    async def test_autonomous_rejections_warn_then_stop_or_recover(self):
        class Repeat(IdleProvider):
            async def next(self, context, limit):
                n = context['agent']['step']
                if n == 2:
                    self.warning = context['last_result'].get('repeat_warning')
                if n == 3:
                    return Decision('complete_agent', dict(summary='corrected'))
                ref = context['task']['assigned_evidence']['id'] if self.correct and n == 2 else 'invalid'
                return Decision('publish_artifact', dict(type='finding', title='Test', content=str(n),
                                evidence_refs=[ref]), Usage(1, 1, .001))
        for correct in (False, True):
            provider = Repeat()
            provider.correct = correct
            c, lead, a, b = self.exchange_team('autonomous', provider)
            await asyncio.gather(*c.runners.values(), return_exceptions=True)
            await c._run_agent(a)
            self.assertIn('third consecutive', provider.warning)
            self.assertEqual(a.status, 'completed' if correct else 'blocked')
            self.assertEqual(a.turns_used, 4 if correct else 3)
            self.assertEqual(len(c.store.records(c.id, 'artifact')), int(correct))
            self.assertEqual(c.ledger.totals(lead.id)['external_cost'], .003)
            self.assertEqual([e['payload']['count'] for e in c.store.events(c.id)
                              if e['event_type']=='WORKER_REPEATED_REJECTION'], [2] if correct else [2, 3])

    async def test_attached_host_sources(self):
        original = 'host fact ' + 'x'*1300
        task = replace(team(), evidence_packets=[original, 'second worker only'])
        c = self.controller(task)
        root = c._new_agent('Lead', role='lead')
        c.root_id = root.id
        a, b = [c._new_agent(str(n), root, fixed_worker_number=n) for n in (1,2)]
        source = c._context(a)['task']['assigned_evidence']
        self.assertNotIn('second worker only', canonical(c._context(a)))
        self.assertNotIn(original, canonical(c._context(root)))
        self.assertNotIn(original, canonical(c._context(b)))
        refs = [source['id']]
        from aawf.validation import check_packet_references
        citation = {'author':root.id,'content':'Evidence ' + refs[0]}
        with self.assertRaises(PolicyDenied):
            check_packet_references(c, citation)
        source['text'] = 'tampered'
        with self.assertRaises(PolicyDenied):
            c._message(b, a.id, 'forged', evidence_refs=refs)
        with self.assertRaises(PolicyDenied):
            c._broadcast(a, 'forged', evidence_refs=['unknown'])
        with self.assertRaises(PolicyDenied):
            c._broadcast(a, 'forged', evidence_refs=[source])
        self.assertEqual(c.communication.usage()['messages'], 0)
        target = c._publish(root, 'finding', 'Test', 'Candidate')
        verifier = c._new_agent('Review', root, role='verifier', verification_target=target['id'])
        with self.assertRaises(PolicyDenied):
            c._message(a, verifier.id, 'source', evidence_refs=refs)
        await c.dispatch(a, 'broadcast', {'message':'an opinion', 'evidence_refs':refs})
        for recipient in (b,root):
            m, = c._context(recipient)['recent_messages']
            self.assertEqual(m['host_evidence'][0]['text'], original)
            self.assertEqual(c._read_message(recipient, m['id'])['host_evidence'], m['host_evidence'])
        check_packet_references(c, citation)
        with self.assertRaises(PolicyDenied):
            check_packet_references(c, dict(citation,content='source-2-000000000000'))
        self.assertNotIn(original, canonical(c._context(verifier)))
        self.assertGreater(c.communication.usage()['bytes'], 2*len(original))
        c.communication.restore_check()
        self.assertTrue(self.store.verify_integrity())

    async def test_source_limits_routes_and_restart(self):
        from aawf.continuation import checkpoint_state
        for policy, limit in [('coordinator_mediated',128000), ('isolated',128000), ('direct_peer',600)]:
            task = replace(team(policy,max_message_bytes=limit), evidence_packets=['x'*600, ''])
            c = self.controller(task)
            root = c._new_agent('Lead', role='lead')
            c.root_id = root.id
            a,b = [c._new_agent(str(n),root,fixed_worker_number=n) for n in (1,2)]
            refs = [c._context(a)['task']['assigned_evidence']['id']]
            with self.assertRaises(PolicyDenied):
                c._message(a,b.id,'source',evidence_refs=refs)
            if policy=='direct_peer':
                with self.assertRaises(PolicyDenied):
                    c._broadcast(a,'source',evidence_refs=refs)
                self.assertEqual(c.communication.usage()['messages'],0)
            if policy=='coordinator_mediated':
                c._message(a,root.id,'source',evidence_refs=refs)
                state = checkpoint_state(c,0,'blocked')
                with self.assertRaisesRegex(ValueError,'evidence packets'):
                    restore_controller(self.controller(replace(task,evidence_packets=['changed',''])),state,task.budget)
                self.assertFalse(c.mailboxes[b.id])
                resumed = self.controller(task)
                restore_controller(resumed,state,task.budget)
                restored = resumed._context(resumed.agents[root.id])['messages']
                self.assertEqual(restored[0]['host_evidence'][0]['text'],'x'*600)

    async def test_private_source_routes_and_immutable_verifier_input(self):
        for policy in ('direct_peer', 'coordinator_mediated', 'isolated'):
            with self.subTest(policy=policy):
                task = replace(team(policy), context={'private_source_files': {'app.py': 'value = 1'}})
                c = self.controller(task)
                root = c._new_agent('Lead', role='lead')
                c.root_id = root.id
                a, b = c._new_agent('A', root), c._new_agent('B', root)
                args = {'path': 'app.py'}
                await c._tool(a, 'edit_file', {**args, 'old_text': '1', 'new_text': '2'})
                snap = await c._tool(a, 'snapshot_file', args)
                await c._tool(a, 'write_file', {**args, 'content': 'value = 3'})
                self.assertEqual(await c._tool(b, 'read_file', args), 'value = 1')
                self.assertFalse(c.communication.record_visible(root, snap, artifact=True))
                self.assertFalse(c.communication.record_visible(b, snap, artifact=True))
                if policy == 'isolated':
                    with self.assertRaises(PolicyDenied):
                        c._message(a, b.id, 'Inspect', artifact_refs=[snap['id']])
                    a.status = 'completed'
                    self.assertTrue(c.communication.record_visible(root, snap, artifact=True))
                else:
                    if policy == 'coordinator_mediated':
                        with self.assertRaises(PolicyDenied):
                            c._message(a, b.id, 'Inspect', artifact_refs=[snap['id']])
                        c._message(a, root.id, 'Inspect', artifact_refs=[snap['id']])
                    c._message(root if policy == 'coordinator_mediated' else a, b.id, 'Inspect', artifact_refs=[snap['id']])
                    self.assertTrue(c.communication.record_visible(b, snap, artifact=True))
                reviewer = c._new_agent('Review', root, role='verifier', verification_target=snap['id'])
                self.assertEqual(await c._tool(reviewer, 'read_file', args), 'value = 2')
                self.assertEqual(await c._tool(a, 'read_file', args), 'value = 3')
                self.assertEqual(await c._tool(b, 'read_file', args), 'value = 1')
                self.assertTrue(self.store.verify_integrity())

    async def test_private_source_checkpoint_preserves_ownership_and_delivery(self):
        task = replace(team('coordinator_mediated'), context={'private_source_files': {'notes.md': 'public'}})
        c = self.controller(task)
        root = c._new_agent('Lead', role='lead')
        c.root_id = root.id
        a, b = c._new_agent('A', root), c._new_agent('B', root)
        await c._tool(a, 'write_file', {'path': 'notes.md', 'content': 'private observation'})
        ref = (await c._tool(a, 'snapshot_file', {'path': 'notes.md'}))['id']
        c._message(a, root.id, 'Review my notes', artifact_refs=[ref])
        save_checkpoint(c, SimpleNamespace(elapsed_time=.01, status='paused'))
        resumed = self.controller(task)
        restore_controller(resumed, load_checkpoint(self.store, c.id), task.budget)
        self.assertEqual(resumed.private_sources.files(resumed.agents[a.id])['notes.md'], 'private observation')
        self.assertNotIn('private observation', canonical(resumed._context(resumed.agents[b.id])))
        self.assertEqual(resumed._visible_workspace_artifacts(resumed.agents[b.id]), [])
        resumed._message(resumed.agents[root.id], b.id, 'Read the frozen notes', artifact_refs=[ref])
        self.assertEqual(resumed._visible_workspace_artifacts(resumed.agents[b.id])[0]['id'], ref)

    @unittest.skipUnless(os.environ.get('AAWF_DOCKER_TESTS') == '1', 'Requires local Docker')
    async def test_docker_executes_only_one_private_workspace(self):
        from aawf.sandbox import sandbox_status
        state = sandbox_status()
        self.assertTrue(state['ready'], state)
        files = {'value.py':'n = 1', 'test_value.py':
                 'import unittest\nfrom value import n\nclass Check(unittest.TestCase):\n def test_value(self): self.assertEqual(n, 2)'}
        task = replace(team('isolated'), context={'private_source_files':files,
                       'private_test_environment':state['execution_environment']})
        c = self.controller(task)
        root = c._new_agent('Lead', role='lead')
        c.root_id = root.id
        a, b = c._new_agent('A', root), c._new_agent('B', root)
        await c._tool(a, 'edit_file', {'path':'value.py','old_text':'1','new_text':'2'})
        self.assertTrue((await c._tool(a, 'run_tests', {}))['success'])
        failed = await c._tool(b, 'run_tests', {})
        self.assertFalse(failed['success'])
        self.assertIn('AssertionError: 1 != 2', failed['stderr'])

    async def test_dashboard_and_readable_report_expose_direct_peer_policy(self):
        config = team(max_active_solvers=1).organization
        request = {'request_id': 'direct-peer-team', 'objective': 'Work', 'fixed_subtasks': ['A', 'B'], 'organization': asdict(config)}
        task = validate_request(request)[2]
        self.assertEqual(task.organization, config)
        with self.assertRaisesRegex(ValueError, 'artifact-only'):
            validate_request({**request, 'organization': asdict(replace(config, communication='isolated'))})
        c, root, a, b = await self.actors(max_active_solvers=1)
        c.emit('TASK_STARTED', asdict(task))
        c._message(a, b.id, 'Peer finding')
        report = report_markdown({'events': self.store.events(c.id)})
        self.assertIn('Message deliveries:** 1 / 100', report)
        self.assertIn('worker', report.lower())
        self.assertNotIn('Legacy communication preserves', report)

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.controllers = []

    def controller(self, task, provider=None, tools=None, **kwargs):
        c = Controller(task, provider or IdleProvider(), self.store, tools, **kwargs)
        self.controllers.append(c)
        c.started = time.monotonic()
        return c

    async def actors(self, policy='direct_peer', workspace=None, **options):
        c = self.controller(team(policy, **options), tools=Registry(workspace.tools()) if workspace else None)
        if workspace:
            enable_program_workflow(c, workspace)
        root = c._new_agent('Lead', role='lead'); c.root_id = root.id
        a = c._new_agent('A', root, files=['app.py'] if workspace else None)
        b = c._new_agent('B', root)
        for runner in c.runners.values(): runner.cancel()
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        for agent in c.agents.values(): agent.status = 'running'
        return c, root, a, b

    async def asyncTearDown(self):
        for c in self.controllers:
            for runner in c.runners.values(): runner.cancel()
            await asyncio.gather(*c.runners.values(), return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    async def test_version_bounds_and_legacy_fixed_behavior(self):
        config = team().organization
        self.assertEqual(Organization.from_dict(asdict(config)), config)
        for change in ({'max_messages': True}, {'max_message_bytes': -1}, {'communication': 'legacy'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(config, **change)
        with self.assertRaisesRegex(ValueError, 'cannot execute'):
            replace(team(), organization=OrganizationV2(population='fixed', workers=2, communication='direct_peer'))
        with self.assertRaisesRegex(ValueError, 'peer_messaging'):
            replace(team(), features=Features(mode='fixed', peer_messaging=False))
        old = replace(team(), organization=None)
        c = self.controller(old)
        a = SimpleNamespace(id='a', parent_id='root', role='worker')
        b = SimpleNamespace(id='b', parent_id='root', role='worker')
        self.assertFalse(c._peer_allowed(a, b))

    async def test_fixed_direct_peers_share_messages_and_artifacts_without_relay(self):
        c, root, a, b = await self.actors()
        artifact = c._publish(a, 'finding', 'Parser contract', {'level': 'ERROR'})
        message = c._message(a, b.id, 'Use my contract', artifact_refs=[artifact['id']])
        context = c._context(b)
        self.assertEqual(context['messages'][0]['from'], a.id)
        self.assertEqual(c._read_message(b, message['id']), message)
        self.assertEqual(c._read(b, artifact['id'])['artifacts'][0]['content'], {'level': 'ERROR'})
        self.assertFalse(c.mailboxes[root.id])
        self.assertEqual(len(c._broadcast(a, 'Contract ready')), 2)

    async def test_coordinator_filters_all_recall_paths_until_explicit_handoff(self):
        c, root, a, b = await self.actors('coordinator_mediated')
        a.summary = 'SIBLING_SECRET_RESULT'
        artifact = c._publish(a, 'finding', 'SIBLING_SECRET_TITLE', 'SIBLING_SECRET_CONTENT')
        c._claim(a, 'SIBLING_SECRET_CLAIM')
        for view in (c._context(b), c._read(b), c._read_context(b, ['agents', 'artifact_index', 'verification_status']), c._query(b)):
            self.assertNotIn('SIBLING_SECRET', json.dumps(view))
        with self.assertRaises(PolicyDenied):
            await c._wait(b, [a.id])
        self.assertEqual((await c._wait(b))['agents'], [])
        with self.assertRaises(PolicyDenied): c._message(a, b.id, 'Forbidden')
        root_artifact = c._publish(root, 'finding', 'LEAD_RESULT', 'LEAD_SECRET')
        self.assertFalse(c._read(b, root_artifact['id'])['artifacts'])
        c._message(a, root.id, 'Ready', artifact_refs=[artifact['id']])
        c._message(root, b.id, 'Explicit relay', artifact_refs=[artifact['id']])
        self.assertEqual(c._read(b, artifact['id'])['artifacts'][0]['content'], 'SIBLING_SECRET_CONTENT')
        self.assertTrue(c._read(root, root_artifact['id'])['artifacts'])

    async def test_isolated_workers_and_lead_aggregation_barrier(self):
        c, root, a, b = await self.actors('isolated')
        artifact = c._publish(a, 'finding', 'A result', 'ISOLATED_SECRET')
        a.summary = 'ISOLATED_SECRET'
        self.assertFalse(c._read(root, artifact['id'])['artifacts'])
        self.assertNotIn('ISOLATED_SECRET', json.dumps(c._context(root)))
        for sender, recipient in [(a, b), (a, root), (root, a)]:
            with self.assertRaises(PolicyDenied): c._message(sender, recipient.id, 'Not allowed')
        self.assertEqual(c._broadcast(root, 'No relay')['recipient_count'], 0)
        a.turns_used = 1
        await c._complete(a, 'ISOLATED_SECRET', [artifact['id']])
        self.assertTrue(c._read(root, artifact['id'])['artifacts'])
        self.assertNotIn('ISOLATED_SECRET', json.dumps(c._context(b)))
        self.assertFalse(c._read(b, artifact['id'])['artifacts'])
        with self.assertRaises(PolicyDenied): await c._wait(b, [a.id])

    async def test_hidden_ids_cannot_launder_evidence_claims_or_review_targets(self):
        c, root, a, b = await self.actors('coordinator_mediated')
        artifact = c._publish(a, 'finding', 'Hidden', 'Secret')
        claim = c._claim(a, 'Hidden claim')
        for operation in [lambda: c._publish(b, 'finding', 'Mine', 'copy', evidence=[artifact['id']]),
                          lambda: c._message(b, root.id, 'Guess', artifact_refs=[artifact['id']]),
                          lambda: c._verify(b, artifact['id']),
                          lambda: c._claim(b, 'Contradiction', contradictions=[claim['id']])]:
            with self.assertRaises(PolicyDenied): operation()
        self.assertEqual(len(self.store.records(c.id, 'artifact')), 1)
        self.assertEqual(len(self.store.records(c.id, 'claim')), 1)
        self.assertEqual(c.communication.usage()['messages'], 0)

    async def test_verifiers_cannot_receive_messages_or_other_review_conclusions(self):
        c, root, a, b = await self.actors()
        target = c._publish(root, 'finding', 'Candidate', 'Public candidate')
        reviewer = c._new_agent('Review', root, role='verifier', verification_target=target['id'])
        prior = c._new_agent('Other review', root, role='verifier', verification_target=target['id'])
        conclusion = c._publish(prior, 'review', 'PRIOR_REVIEW_SECRET', 'PRIOR_REVIEW_SECRET')
        claim = c._claim(a, 'SOLVER_CLAIM_SECRET')
        for sender, recipient in [(root, reviewer), (a, reviewer), (reviewer, a)]:
            with self.assertRaises(PolicyDenied): c._message(sender, recipient.id, 'Persuasion')
        with self.assertRaises(PolicyDenied): c._broadcast(reviewer, 'Persuasion')
        for view in (c._context(reviewer), c._read(reviewer), c._read_context(reviewer, ['artifact_index', 'agents', 'verification_status'])):
            self.assertNotIn('PRIOR_REVIEW_SECRET', json.dumps(view))
            self.assertNotIn('SOLVER_CLAIM_SECRET', json.dumps(view))
        with self.assertRaises(PolicyDenied): c._publish(reviewer, 'review', 'Mine', 'copy', evidence=[conclusion['id']])
        with self.assertRaises(PolicyDenied): c._resolve(reviewer, claim['id'], 'supported', [target['id']])
        self.assertTrue(c._read(reviewer, target['id'])['artifacts'])

    async def test_restricted_hosts_reject_shared_tools_and_late_context_hooks(self):
        registry = Registry([Tool('read', 'Shared state', lambda: 'secret')])
        for policy in ('isolated', 'coordinator_mediated'):
            with self.assertRaisesRegex(ValueError, 'artifact-only'):
                self.controller(team(policy), tools=registry)
            with self.assertRaisesRegex(ValueError, 'artifact-only'):
                self.controller(team(policy), context_provider=lambda a: {'secret': 'hidden'})
            with self.assertRaisesRegex(ValueError, 'artifact-only'):
                replace(team(policy), context={'python_sandbox': True})
        c, root, _, _ = await self.actors('isolated')
        c.context_provider = lambda a: {'secret': 'hidden'}
        with self.assertRaises(ValueError): c._context(root)
        with self.assertRaises(ValueError): await c.run()
        self.assertFalse(any(e['event_type'] == 'MODEL_REQUESTED' for e in self.store.events(c.id)))

    async def test_explicit_claim_scope_allows_resolution_without_global_claim_access(self):
        c, root, a, b = await self.actors()
        first = c._claim(a, 'The value is 7')
        second = c._claim(b, 'The value is 8', contradictions=[first['id']])
        hidden = c._claim(a, 'Unrelated claim')
        target = c._publish(root, 'claim_review', 'Resolve value conflict', {'claim_ids': [first['id'], second['id']]})
        reviewer = c._new_agent('Review claims', root, role='verifier', verification_target=target['id'])
        self.assertEqual({r['id'] for r in c._read(reviewer)['claims']}, {first['id'], second['id']})
        evidence = c._publish(reviewer, 'review', 'Independent check', 'The fixture input is 7')
        c._resolve(reviewer, first['id'], 'supported', [evidence['id']])
        c._resolve(reviewer, second['id'], 'rejected', [evidence['id']])
        with self.assertRaises(PolicyDenied): c._resolve(reviewer, hidden['id'], 'rejected', [evidence['id']])
        view = c._read(reviewer)['claims']
        self.assertTrue(all('resolved_by' not in row and 'status' not in row for row in view))
        self.assertEqual(self.store.get(c.id, 'claim', second['id'])['status'], 'rejected')
        c._claim(b, 'New disagreement', contradictions=[first['id']])
        with self.assertRaises(PolicyDenied): c._resolve(reviewer, first['id'], 'supported', [evidence['id']])

    async def test_claim_review_cannot_expand_hidden_scope_or_supply_forged_claim_text(self):
        c, root, a, b = await self.actors('coordinator_mediated')
        claim = c._claim(a, 'Hidden value')
        with self.assertRaises(PolicyDenied):
            c._publish(b, 'claim_review', 'Leak', {'claim_ids': [claim['id']]})
        with self.assertRaises(ValueError):
            c._publish(root, 'claim_review', 'Forged', {'claim_ids': [claim['id']], 'claims': []})

    async def test_broadcast_admission_is_atomic_and_delivery_limits_are_cumulative(self):
        c, root, a, b = await self.actors(max_messages=1)
        with self.assertRaisesRegex(PolicyDenied, 'delivery limit'):
            c._broadcast(root, 'Two recipients')
        self.assertEqual(c.communication.usage()['messages'], 0)
        message = c._message(a, b.id, 'Only one')
        c._context(b)  # Consuming a mailbox does not refund a lifetime delivery.
        self.assertEqual(c._read_message(b, message['id']), message)
        with self.assertRaises(PolicyDenied): c._message(b, root.id, 'Second')
        self.assertEqual(c.communication.usage()['messages'], 1)

    async def test_byte_budget_and_full_mailbox_reject_before_partial_broadcast(self):
        c, root, a, b = await self.actors(max_message_bytes=1)
        with self.assertRaisesRegex(PolicyDenied, 'byte limit'):
            c._message(a, b.id, 'Unicode: \u03bb')
        self.assertEqual(c.communication.usage(), {'messages': 0, 'bytes': 0})
        c, root, a, b = await self.actors()
        c.mailboxes[b.id] = [{}] * 100
        with self.assertRaisesRegex(PolicyDenied, 'mailbox'):
            c._broadcast(root, 'Atomic fan-out')
        self.assertFalse(c.mailboxes[a.id])
        self.assertEqual(c.communication.usage()['messages'], 0)
        c.mailboxes[b.id] = []
        message = c._message(a, b.id, '\u03bb')
        self.assertEqual(c.communication.usage()['bytes'], len(canonical(message).encode('utf-8')))

    async def test_program_handoff_survives_exhausted_notification_budget(self):
        workspace = FileWorkspace(Path(self.tmp.name) / 'files')
        c, root, a, _ = await self.actors(workspace=workspace, max_messages=0)
        await c._tool(a, 'write_file', {'path': 'app.py', 'content': 'value = 7\n'})
        artifact = c._publish(a, 'handoff', 'Saved source', 'Implemented app.py')
        await c._complete(a, 'Complete', [artifact['id']])
        self.assertEqual(a.status, 'completed')
        self.assertEqual(c.file_ownership.state()['owners']['app.py'], root.id)
        self.assertEqual(c.communication.usage()['messages'], 0)
        self.assertTrue(any(e['event_type'] == 'NOTIFICATION_SUPPRESSED' for e in self.store.events(c.id)))

    async def test_resume_preserves_message_spend_and_does_not_reopen_stopped_agents(self):
        c, root, a, b = await self.actors(max_messages=1)
        c._message(a, b.id, 'Saved before pause')
        save_checkpoint(c, SimpleNamespace(elapsed_time=.01, status='paused'))
        state = load_checkpoint(self.store, c.id)
        resumed = self.controller(c.task)
        restore_controller(resumed, state, c.task.budget)
        self.assertEqual(resumed.communication.usage(), c.communication.usage())
        with self.assertRaises(PolicyDenied): resumed._message(resumed.agents[b.id], root.id, 'Extra')
        resumed.agents[a.id].status = 'completed'
        before = resumed.agents[a.id].turns_used
        with self.assertRaisesRegex(PolicyDenied, 'stopped'):
            resumed._message(resumed.agents[root.id], a.id, 'Wake up')
        self.assertEqual(resumed.agents[a.id].turns_used, before)
        self.assertFalse(resumed.runners)

    async def test_ping_pong_cannot_extend_turns_or_create_more_agents(self):
        class PingPong(IdleProvider):
            async def next(self, context, limit):
                if context['agent']['role'] == 'lead':
                    return Decision('wait', {}, Usage(1, 1, .001))
                peer = next(a for a in context['agents'] if a['role'] == 'worker' and a['id'] != context['agent']['id'])
                return Decision('message_agent', {'agent_id': peer['id'], 'message': 'Reply?'}, Usage(1, 1, .001))
        task = replace(team(), budget=Budget(max_steps_per_agent=3, max_wall_time=3))
        c = self.controller(task, PingPong())
        result = await asyncio.wait_for(c.run(), 4)
        self.assertEqual(result.status, 'paused')
        self.assertEqual(len(c.agents), 3)
        self.assertTrue(all(a.turns_used <= 3 for a in c.agents.values()))
        self.assertLessEqual(sum(e['event_type'] == 'MODEL_REQUESTED' for e in self.store.events(c.id)), 9)

    async def test_peer_finding_is_read_and_used_in_final_verified_artifact(self):
        class PeerTask(IdleProvider):
            async def next(self, context, limit):
                role, objective, step = context['agent']['role'], context['agent']['objective'], context['agent']['step']
                last = context['last_result']
                if role == 'worker' and objective == 'A':
                    if step == 0:
                        action, args = 'publish_artifact', {'type': 'finding', 'title': 'Counts', 'content': {'errors': 7}}
                    elif step == 1:
                        peer = next(a['id'] for a in context['agents'] if a['objective'] == 'B')
                        action, args = 'message_agent', {'agent_id': peer, 'message': 'Use the saved error count', 'artifact_refs': [last['id']]}
                    else:
                        action, args = 'complete_agent', {'summary': 'Finding handed directly to B'}
                elif role == 'worker':
                    if step == 0:
                        action, args = 'wait', {'agent_ids': [a['id'] for a in context['agents'] if a['objective'] == 'A']}
                    elif step == 1:
                        message = next(m for m in context['messages'] + context['recent_messages'] if m['artifact_refs'])
                        action, args = 'read_workspace', {'query': message['artifact_refs'][0]}
                    elif step == 2:
                        finding = last['artifacts'][0]
                        action, args = 'publish_artifact', {'type': 'answer', 'title': 'Double count', 'content': finding['content']['errors'] * 2, 'evidence': [finding['id']]}
                    else:
                        action, args = 'complete_agent', {'summary': 'Used peer result', 'artifacts': [last['id']]}
                elif role == 'verifier':
                    if step == 0:
                        assert context['snapshot']['artifact']['content'] == 14
                        assert not context['messages'] and not context['agents']
                        action, args = 'publish_artifact', {'type': 'review', 'title': 'Checked', 'content': 'Independent arithmetic inspection: 7 * 2 = 14'}
                    else:
                        evidence = [last['id']]
                        action, args = 'verification_report', {'verdict': 'passed', 'findings': ['Correct arithmetic'], 'evidence': evidence,
                            'criterion_checks': inspection_checks(context['validation_requirements'], evidence)}
                elif step == 0:
                    action, args = 'wait', {}
                elif any(a['role'] == 'worker' and a['status'] != 'completed' for a in context['agents']):
                    action, args = 'wait', {}
                else:
                    target = next(a['id'] for a in context['artifact_index'] if a['type'] == 'answer')
                    status = next(r['status'] for r in context['verification_status'] if r['artifact_id'] == target)
                    if status == 'unreviewed': action, args = 'request_verification', {'artifact_id': target}
                    elif status == 'passed': action, args = 'complete_agent', {'summary': 'Peer finding incorporated', 'artifacts': [target]}
                    else: action, args = 'wait', {}
                return Decision(action, args, Usage(1, 1, .001))
        task = replace(team(max_active_solvers=1), objective='Worker A finds 7 errors; B uses A finding to double the count to 14, with independent final review.')
        c = self.controller(task, PeerTask())
        result = await asyncio.wait_for(c.run(), 5)
        self.assertEqual(result.status, 'completed')
        self.assertTrue(result.verified)
        self.assertEqual(result.answer_or_artifact['artifacts'][0]['content'], 14)
        messages = self.store.records(c.id, 'message')
        self.assertEqual(len(messages), 1)
        self.assertEqual(c.agents[messages[0]['from']].role, 'worker')
        self.assertEqual(c.agents[messages[0]['to']].role, 'worker')
        self.assertTrue(self.store.verify_integrity())
