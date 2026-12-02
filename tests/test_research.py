import asyncio
import copy
import hashlib
import json
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

from aawf import Budget, Controller, Decision, Task, Usage
from aawf.continuation import load_checkpoint, restore_controller
from aawf.gui import validate_request
from aawf.research import ANSWER, REVIEW, configure_research, digest, read_coverage, workflow
from aawf.report import report_html, report_markdown
from aawf.store import Store
from aawf.tools import PolicyDenied, Registry
from aawf.validation import contract_hash, requirements
from aawf.web_research import enable_web_research, research_policy
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks

URL = 'https://docs.example.com/json'
SOURCE = 'source_123456789abc'
QUESTIONS = ['Which input types does json.loads accept?', 'What exception is raised for invalid JSON?']
LINES = ['Public API reference', 'json.loads(s):', 'Accepts str, bytes, or bytearray containing JSON.',
         'Invalid JSON raises JSONDecodeError.', 'JSONDecoder.decode(s):', 'Accepts only str.',
         'This is a different method.']


def answer_content():
    return {'answers':[
        {'question_id':'research_1','status':'answered','claims':[{'text':'json.loads accepts str, bytes, and bytearray.',
            'citations':[{'source_id':SOURCE,'start_line':2,'end_line':3}]}], 'limitations':''},
        {'question_id':'research_2','status':'answered','claims':[{'text':'Invalid JSON raises JSONDecodeError.',
            'citations':[{'source_id':SOURCE,'start_line':2,'end_line':4}]}], 'limitations':''}]}


class ResearchTests(unittest.IsolatedAsyncioTestCase):
    def require_parts(self):
        context=copy.deepcopy(self.task.context)
        configure_research(context,QUESTIONS,['1: Include bytes and bytearray, not just str.',
                                             '2: Name the invalid-JSON exception.'])
        self.task=replace(self.task,context=context);self.c.task=self.task

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name)/'trace.sqlite')
        context = {'web_research':research_policy({'seed_urls':[URL]})}
        configure_research(context, QUESTIONS)
        self.task = Task('Answer both questions with source evidence', context=context)
        self.c = Controller(self.task, IdleProvider(), self.store, Registry())
        self.c.started = time.monotonic()
        self.reader = enable_web_research(self.c)
        self.lead = self.c._new_agent(self.task.objective, role='lead')
        self.c.root_id = self.lead.id
        self.source = {'id':SOURCE,'url':URL,'requested_url':URL,'retrieved_at':'2026-10-26T12:00:00Z',
            'title':'API reference','lines':LINES,'links':[],
            'content_sha256':hashlib.sha256('\n'.join(LINES).encode()).hexdigest(), 'response_sha256':'response-hash'}
        self.store.put(self.c.id, 'web_source', self.source, 'WEB_SOURCE_SAVED')

    async def asyncTearDown(self):
        for runner in self.c.runners.values(): runner.cancel()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        self.store.close(); self.tmp.cleanup()

    def delegate(self, question, **kw):
        from examples.program_reassignment import spawn
        args = spawn('Investigate ' + question, research_question_id=question, **kw).arguments
        return self.c.agents[self.c._spawn(self.lead, **args)['agent_id']]

    async def test_replacement_preserves_a_slot_for_research_review(self):
        self.c.task = replace(self.task, budget=replace(self.task.budget, max_agents=4))
        self.delegate('research_1')
        blocked = self.delegate('research_2')
        self.c._block(blocked, 'Needs replacement')
        with self.assertRaisesRegex(PolicyDenied, 'reserved for independent verification'):
            self.delegate('research_2', recover_worker_id=blocked.id)
        self.assertEqual(len(self.c.agents), 3)

    async def test_only_unanswered_blocked_question_can_transfer(self):
        with self.assertRaises(PolicyDenied):
            self.delegate('research_1', files=['owned.txt'])
        with self.assertRaises(PolicyDenied):
            self.delegate('research_1', tools=['write_file'])
        first = self.delegate('research_1', files=[])
        second = self.delegate('research_2')
        rows = answer_content()['answers']
        with self.assertRaises(PolicyDenied):
            self.c._publish(first, ANSWER, 'Other question', {'answers':rows[1:]})
        self.c._publish(first, ANSWER, 'Finding', {'answers':rows[:1]})
        self.c._block(first, 'Stopped after publication')
        for q, worker in [('research_1',first), ('research_1',second), ('research_2',second)]:
            with self.assertRaises(PolicyDenied):
                self.delegate(q, recover_worker_id=worker.id)
        self.c._block(second, 'No evidence')
        recipient = self.delegate('research_2', recover_worker_id=second.id)
        self.assertEqual(recipient.snapshot['research_question_id'], 'research_2')
        with self.assertRaises(PolicyDenied):
            self.delegate('research_2', recover_worker_id=second.id)

    async def test_restart_on_either_side_of_question_transfer(self):
        from aawf.continuation import checkpoint_state
        from examples.program_reassignment import spawn
        first = self.delegate('research_1')
        second = self.delegate('research_2')
        finding = self.c._publish(first, ANSWER, 'Saved finding', {'answers':answer_content()['answers'][:1]})
        await self.c._complete(first, 'Cited finding returned', [finding['id']])
        self.c._block(second, 'Interrupted without a finding')
        def restore(controller):
            state = checkpoint_state(controller, 1, 'paused')
            restored = Controller(self.task, IdleProvider(), self.store, Registry())
            enable_web_research(restored)
            return restore_controller(restored, state, self.task.budget)
        resumed = restore(self.c)
        args = spawn('Finish second', research_question_id='research_2', recover_worker_id=second.id).arguments
        replacement = resumed._spawn(resumed.agents[self.lead.id], **args)['agent_id']
        try:
            twice = restore(resumed)
            self.assertEqual(twice.id, self.c.id)
            self.assertEqual(twice._resumed_agents, {self.lead.id, replacement})
            for worker in (first,second):
                self.assertEqual(twice.ledger.accounts[worker.id], self.c.ledger.accounts[worker.id])
            self.assertEqual(twice._artifact(finding['id']), finding)
            with self.assertRaises(PolicyDenied):
                twice._spawn(twice.agents[self.lead.id], **args)
        finally:
            for runner in resumed.runners.values():
                runner.cancel()
            await asyncio.gather(*resumed.runners.values(), return_exceptions=True)

    async def test_assembly_preserves_citations_and_requires_independent_review(self):
        refs = []
        for row in answer_content()['answers']:
            child = self.delegate(row['question_id'])
            artifact = self.c._publish(child, ANSWER, 'Finding', {'answers':[row]})
            await self.c._complete(child, 'Done', [artifact['id']])
            refs.append(artifact['id'])
        async def assemble(ids, actor=None):
            return await self.c.dispatch(actor or self.lead, 'assemble_research_answer',
                                         dict(title='Combined answer', artifact_ids=ids))
        for ids in (refs[:1], [refs[0], refs[0]]):
            with self.assertRaises((ValueError, PolicyDenied)):
                await assemble(ids)
        with self.assertRaises(PolicyDenied):
            await assemble(refs, child)
        draft = await assemble(list(reversed(refs)))
        self.assertEqual(draft['content']['answers'], [self.c._artifact(ref)['content']['answers'][0] for ref in refs])
        self.assertFalse(self.c._verified(draft['id']))
        self.store.put(self.c.id, 'web_source', dict(self.source, content_sha256='changed'), 'WEB_SOURCE_SAVED')
        with self.assertRaises(PolicyDenied):
            await assemble(refs)

    def candidate(self, content=None):
        artifact = self.c._publish(self.lead, ANSWER, 'Research answer', content or answer_content())
        reviewer = self.c.agents[self.c._verify(self.lead, artifact['id'])['agent_id']]
        return artifact, reviewer

    async def read(self, agent, start=2, count=3):
        return await self.c._tool(agent, 'web_read', {'source_id':SOURCE,'start_line':start,'max_lines':count})

    def review_content(self, target):
        result = {'target_artifact_id':target['id'],
                'claim_checks':[{'claim_id':c['id'],'status':'supported','rationale':'The exact passage supports all parts of this claim.'}
                                for a in target['content']['answers'] for c in a['claims']],
                'question_checks':[{'question_id':f'research_{i+1}','status':'complete','rationale':'All requested cases are included.'} for i in range(2)]}

        if self.task.context['research_contract']['version']==3:
            result['part_checks'] = {a['requirements'][0]['id']:a['claims'][0]['id'] for a in target['content']['answers']}
        return result

    async def test_part_mapping_is_bound_to_same_question_and_literal_claim(self):
        self.require_parts()
        target,reviewer=self.candidate()
        await self.read(reviewer)
        baseline=self.review_content(target)
        for change in ('source_only','research_2_claim_1'):
            body=copy.deepcopy(baseline)
            body['part_checks']['research_1_part_1'] = change
            with self.assertRaisesRegex(ValueError,'same question'):
                self.submit(reviewer,target,body)
        body=copy.deepcopy(baseline)
        body['part_checks']['research_1_part_1'] = 'missing'
        with self.assertRaisesRegex(PolicyDenied,'answering candidate claim'):
            self.submit(reviewer,target,body)
        self.assertFalse(self.c._verified(target['id']))
        report = self.submit(reviewer,target,baseline)
        self.assertTrue(self.c._verified(target['id']))
        from aawf.research_report import review_markdown
        for part, answer in zip(report['research_checks']['part_checks'],target['content']['answers'],strict=True):
            claim = answer['claims'][0]
            self.assertEqual(part['evidence'],[{'claim_id':claim['id'],'quote':claim['text']}])
            self.assertIn(claim['text'],review_markdown(report['research_checks']))

    def submit(self, reviewer, target, content=None, verdict='passed'):
        evidence = self.c._publish(reviewer, REVIEW, 'Independent research checks', content or self.review_content(target))
        return self.c._report(reviewer, verdict, ['Independent assessment'], [evidence['id']],
            criterion_checks=inspection_checks(self.task, [evidence['id']], 'failed' if verdict=='failed' else 'passed'))

    async def test_valid_answer_binds_host_metadata_and_read_events(self):
        target, reviewer = self.candidate()
        claim = target['content']['answers'][0]['claims'][0]
        self.assertEqual(claim['id'], 'research_1_claim_1')
        self.assertEqual(claim['citations'][0]['url'], URL)
        self.assertEqual(claim['citations'][0]['range_sha256'], digest(LINES[1:3]))
        await self.read(reviewer)
        report = self.submit(reviewer,target)
        self.assertTrue(self.c._verified(target['id']))
        for row in report['research_checks']['citation_reads']:
            self.assertFalse(row['missing_lines'])
            self.assertTrue(row['read_event_ids'])
        self.c._completion_preflight(self.lead,[target['id']],[])
        self.assertTrue(self.store.verify_integrity())

    async def test_saved_v2_review_keeps_its_original_shape(self):
        self.require_parts()
        self.task.context['research_contract']['version']=2
        target,reviewer=self.candidate()
        await self.read(reviewer)
        self.assertNotIn('part_mapping',workflow(self.c,reviewer))
        report=self.submit(reviewer,target)
        self.assertNotIn('part_checks',report['research_checks'])
        self.assertTrue(self.c._verified(target['id']))

    async def test_explicit_parts_cannot_be_skipped_by_complete_question_or_supported_claims(self):
        self.require_parts()
        target,reviewer=self.candidate();await self.read(reviewer)
        evidence=self.c._publish(reviewer,REVIEW,'Checks',self.review_content(target))
        all_checks=inspection_checks(self.task,[evidence['id']])
        old_checks=[r for r in all_checks if '_part_' not in r['criterion_id']]
        with self.assertRaisesRegex(PolicyDenied,'research_1_part_1'):
            self.c._report(reviewer,'passed',['All questions complete'],[evidence['id']],criterion_checks=old_checks)
        for status in ('failed','unverified'):
            partial=copy.deepcopy(all_checks);partial[-1]['status']=status
            with self.assertRaisesRegex(PolicyDenied,'research_2_part_1'):
                self.c._report(reviewer,'passed',['Claim support is complete'],[evidence['id']],criterion_checks=partial)
        self.assertFalse(self.c._verified(target['id']))
        report=self.c._report(reviewer,'passed',['Each explicit part assessed'],[evidence['id']],criterion_checks=all_checks)
        self.assertTrue(self.c._verified(target['id']))
        self.c._completion_preflight(self.lead,[target['id']],[])
        self.assertEqual(report['criterion_checks'][-1]['criterion'],'Name the invalid-JSON exception.')

    async def test_part_identity_flows_through_workflow_native_schema_and_report(self):
        from aawf.review_protocol import review_schema
        from aawf.research_report import answer_markdown
        self.require_parts();target,reviewer=self.candidate()
        for agent in (self.lead,reviewer):
            parts=workflow(self.c,agent)['required_parts']['items']
            self.assertEqual([p['id'] for p in parts],['research_1_part_1','research_2_part_1'])
        schema=review_schema(self.c._context(reviewer,deliver_messages=False))
        choices=schema['properties']['criterion_checks']['items']['anyOf'][0]['properties']['criterion_id']['enum']
        self.assertIn('research_2_part_1',choices)
        self.assertIn('Name the invalid-JSON exception.',answer_markdown(target['content']))
        old=copy.deepcopy(target)
        old['content']['contract_sha256']=digest([{'id':f'research_{i+1}','text':q} for i,q in enumerate(QUESTIONS)])
        from aawf.research import complete_answer
        with self.assertRaisesRegex(PolicyDenied,'different question contract'):complete_answer(self.task,old)

    async def test_delivery_readiness_and_completion_recheck(self):
        target, reviewer = self.candidate()
        self.assertEqual(workflow(self.c,self.lead)['delivery']['ready_artifact_ids'],[])
        self.assertNotIn('delivery',workflow(self.c,reviewer))
        await self.read(reviewer); self.submit(reviewer,target)
        ready = workflow(self.c,self.lead)['delivery']
        self.assertEqual(ready['ready_artifact_ids'],[target['id']])
        self.assertEqual(len(ready['candidates']),1)  # Review evidence is not a candidate.
        from aawf.research_protocol import completion
        evidence = next(a for a in self.store.records(self.c.id,'artifact') if a['type']==REVIEW)
        # A forged native call still goes through ordinary host validation.
        with self.assertRaises(PolicyDenied):
            await self.c.dispatch(self.lead,'complete_agent',completion({'artifact_id':evidence['id'],'summary':'Done'}))
        # An unpublished/incomplete revision cannot inherit the passing verdict.
        revision = self.c._publish(self.lead,ANSWER,'Revision',answer_content())
        self.assertEqual(workflow(self.c,self.lead)['delivery']['ready_artifact_ids'],[target['id']])
        with self.assertRaises(PolicyDenied): await self.c._complete(self.lead,'Done',[revision['id']])
        self.c.acceptance = lambda task, artifacts: 'Additional host check failed'
        with self.assertRaisesRegex(PolicyDenied,'host check failed'):
            await self.c._complete(self.lead,'Done',[target['id']])
        self.c.acceptance = None
        await self.c.dispatch(self.lead,'complete_agent',completion({'artifact_id':target['id'],'summary':'Done'}))
        self.assertEqual(self.c.final['artifacts'],[target['id']])

    async def test_producer_inspection_exposes_wrong_section_without_approving_or_crediting_reads(self):
        content=answer_content()
        content['answers'][0]['claims'][0]['citations']=[{'source_id':SOURCE,'start_line':5,'end_line':7}]
        target,reviewer=self.candidate(content)
        before=self.store.events(self.c.id)
        view=workflow(self.c,self.lead)['candidate_inspection']
        self.assertEqual(view['artifact_id'],target['id'])
        self.assertIn('json.loads',view['claims'][0]['text'])
        self.assertIn('JSONDecoder.decode',view['claims'][0]['citations'][0]['excerpt'])
        self.assertFalse(view['claims'][0]['citations'][0]['excerpt_truncated'])
        self.assertEqual(self.store.events(self.c.id),before)
        self.assertTrue(all(r['missing_lines'] for r in read_coverage(self.c,reviewer,target)))
        self.assertFalse(workflow(self.c,self.lead)['delivery']['ready_artifact_ids'])
        self.assertNotIn('candidate_inspection',workflow(self.c,reviewer))
        self.lead.tools=tuple(t for t in self.lead.tools if t!='web_read')
        self.assertFalse(workflow(self.c,self.lead)['candidate_inspection'])

    async def test_repair_feedback_persists_for_exact_candidate_and_does_not_prime_new_reviewer(self):
        target,reviewer=self.candidate()
        content=self.review_content(target)
        content['claim_checks'][0].update(status='unsupported',rationale='Wrong API section')
        report=self.submit(reviewer,target,content,verdict='failed')
        revision=self.c._publish(self.lead,ANSWER,'Corrected revision',answer_content())
        self.lead.last_result={'ordinary_action':True}
        view=workflow(self.c,self.lead)
        feedback=view['repair_feedback']['rejected_candidates'][0]
        self.assertEqual(feedback['artifact_id'],target['id'])
        self.assertEqual(feedback['verification_id'],report['id'])
        self.assertEqual(feedback['issues'][0]['rationale'],'Wrong API section')
        self.assertEqual(view['candidate_inspection']['artifact_id'],revision['id'])
        self.assertFalse(view['delivery']['ready_artifact_ids'])
        fresh=self.c.agents[self.c._verify(self.lead,revision['id'])['agent_id']]
        self.assertNotIn('repair_feedback',workflow(self.c,fresh))
        self.assertNotIn('Wrong API section',json.dumps(self.c._context(fresh,deliver_messages=False)))
        self.assertEqual(self.c._review_status(target['id'])['status'],'failed')

    async def test_producer_briefing_is_bounded_and_respects_workspace_visibility(self):
        content=answer_content()
        content['answers'][0]['claims']*=10
        content['answers'][1]['claims']*=10
        target=self.c._publish(self.lead,ANSWER,'Large answer',content)
        view=workflow(self.c,self.lead)['candidate_inspection']
        self.assertLessEqual(len(view['claims']),8)
        self.assertEqual(len(view['claims'])+view['omitted_claim_count'],20)
        worker=self.c._new_agent('Independent subtask',self.lead)
        other=self.c._publish(worker,ANSWER,'Worker answer',answer_content())
        self.c.task=replace(self.c.task,features=replace(self.c.task.features,shared_workspace=False))
        self.assertEqual(workflow(self.c,self.lead)['candidate_inspection']['artifact_id'],target['id'])
        self.assertNotIn(other['id'],json.dumps(workflow(self.c,self.lead)))
        self.assertNotIn('candidate_inspection',workflow(self.c,worker))

    async def test_research_context_projection_preserves_evidence_and_recall(self):
        from aawf.context import focus_research_context
        target, reviewer = self.candidate()
        self.lead.history = [dict(action='publish_artifact',arguments={'content':target['content']},result=target),
                             dict(action='call_tool',result={'lines':[{'line':3,'text':LINES[2]}]})]
        self.lead.last_result = {'continuation':True,'previous_result':{'continuation':True,'previous_result':target},
                                 'previous_stop_reason':'Budget','host_note':'Continue'}
        full = self.c._context(self.lead,deliver_messages=False,focused=False)
        focused = focus_research_context(full)
        self.assertLess(focused['context_profile']['projected_bytes'],focused['context_profile']['original_bytes'])
        self.assertEqual(focused['recent_history'][-1],full['recent_history'][-1])
        self.assertNotIn('previous_result',focused['last_result'])
        self.assertIn('previous_result',self.lead.last_result)
        self.assertEqual(focused['task'],full['task'])
        self.assertEqual(focused['snapshot'],full['snapshot'])
        recall = focused['recent_history'][0]['result']['retrieve']
        retrieved = await self.c.dispatch(self.lead,recall['action'],recall['arguments'])
        self.assertIn(target['content']['answers'][0]['claims'][0]['text'],json.dumps(retrieved))
        self.assertNotIn('delivery',self.c._read_context(reviewer,['research_workflow'])['research_workflow'])
        self.assertTrue(self.store.verify_integrity())

    async def test_old_workspace_bodies_compact_but_latest_and_current_review_remain(self):
        from aawf.context import focus_research_context
        target,reviewer=self.candidate(); await self.read(reviewer); self.submit(reviewer,target)
        original=self.c._read(self.lead)
        self.lead.history=[{'action':'read_workspace','result':original,'before_continuation':True},
                           {'action':'report_blocker','result':{'status':'blocked'}}]
        ctx=self.c._context(self.lead,deliver_messages=False,focused=False)
        focused=focus_research_context(ctx)
        older=focused['recent_history'][0]
        self.assertTrue(older['before_continuation'])
        self.assertTrue(older['result']['context_omitted'])
        self.assertNotIn('content',older['result']['artifacts'][0])
        self.assertEqual(older['result']['verification'][0]['verdict'],'passed')
        self.assertIn('content',original['artifacts'][0])
        self.assertEqual(focused['verification_status'],ctx['verification_status'])
        self.assertEqual(focused['recent_history'][-1],ctx['recent_history'][-1])
        # A current workspace read is never compacted.
        self.lead.history.append({'action':'read_workspace','result':original})
        focused=self.c._context(self.lead,deliver_messages=False)
        self.assertEqual(focused['recent_history'][-1]['result'],original)
        self.assertFalse(self.c._context(reviewer,deliver_messages=False)['recovery_state'])

    async def test_wrong_section_or_producer_reads_do_not_satisfy_range_coverage(self):
        target, reviewer = self.candidate()
        await self.read(self.lead)
        await self.read(reviewer,5,2)  # Same page, different method.
        with self.assertRaisesRegex(PolicyDenied,'ALL cited lines'):
            self.submit(reviewer,target)
        self.assertFalse(self.c._verified(target['id']))
        await self.read(reviewer,2,1)
        await self.read(reviewer,3,1)
        with self.assertRaisesRegex(PolicyDenied,'4'):
            self.submit(reviewer,target)
        await self.read(reviewer,4,1)
        self.submit(reviewer,target)

    async def test_claim_inspection_uses_only_own_read_lines_and_each_claims_citations(self):
        content=answer_content()
        content['answers'][0]['claims'][0]['text'] += ' JSONDecoder.decode accepts only str.'
        target,reviewer=self.candidate(content)
        await self.read(self.lead,1,7)
        before=workflow(self.c,reviewer)['claim_inspection']
        self.assertEqual(before['claims'][0]['citations'][0]['read_excerpt'],'')
        self.assertTrue(before['claims'][0]['citations'][0]['missing_lines'])
        # Surrounding text really was returned, but isn't cited by this claim.
        await self.read(reviewer,1,7)
        events=self.store.events(self.c.id)
        view=workflow(self.c,reviewer)['claim_inspection']
        excerpt=view['claims'][0]['citations'][0]['read_excerpt']
        self.assertIn('Accepts str, bytes',excerpt)
        self.assertNotIn('Accepts only str',excerpt)
        self.assertNotIn('JSONDecodeError',excerpt)  # Another claim's citation.
        self.assertIn('JSONDecodeError',view['claims'][1]['citations'][0]['read_excerpt'])
        self.assertFalse(view['claims'][0]['citations'][0]['missing_lines'])
        self.assertEqual(events,self.store.events(self.c.id))
        fresh=self.c.agents[self.c._verify(self.lead,self.c._publish(self.lead,ANSWER,'Revision',content)['id'])['agent_id']]
        self.assertEqual(workflow(self.c,fresh)['claim_inspection']['claims'][0]['citations'][0]['read_excerpt'],'')
        self.assertNotIn('claim_inspection',workflow(self.c,self.lead))

    async def test_claim_inspection_truncation_snapshot_binding_and_partial_reads(self):
        target,reviewer=self.candidate()
        self.store.event(self.c.id,'TOOL_COMPLETED',{'tool':'web_read','result':{
            'id':SOURCE,'content_sha256':'wrong','lines':[{'line':3,'text':'Wrong snapshot'}]}},reviewer.id)
        await self.read(reviewer,2,1)
        view=workflow(self.c,reviewer)['claim_inspection']['claims'][0]['citations'][0]
        self.assertEqual(view['read_excerpt'],'2: json.loads(s):')
        self.assertEqual(view['missing_lines'],[3])
        self.assertNotIn('Wrong snapshot',json.dumps(view))
        # Large authentic line and candidate exercise view bounds, not read gates.
        self.source['lines']=['Large source '+('x'*2000)]*7
        self.source['content_sha256']=hashlib.sha256('\n'.join(self.source['lines']).encode()).hexdigest()
        self.store.put(self.c.id,'web_source',self.source,'WEB_SOURCE_SAVED')
        content=answer_content();content['answers'][0]['claims']*=10
        large,other=self.candidate(content);await self.read(other,2,3)
        view=workflow(self.c,other)['claim_inspection']
        self.assertTrue(view['omitted_claim_ids'])
        self.assertTrue(view['claims'][0]['citations'][0]['excerpt_truncated'])
        self.assertEqual(len(view['claims'])+len(view['omitted_claim_ids']),11)

    async def test_missing_read_plan_executes_through_normal_permissions_and_accounting(self):
        from aawf.providers import OpenAIProvider
        target, reviewer = self.candidate()
        plan = workflow(self.c,reviewer)['missing_reads']
        self.assertEqual(plan['next_reads'],[{'source_id':SOURCE,'start_line':2,'max_lines':3}])
        self.assertEqual(plan['missing_line_count'],3)  # Overlapping citations deduplicated.
        await self.read(reviewer,3,1)
        plan = workflow(self.c,reviewer)['missing_reads']
        self.assertEqual(plan['next_reads'],[{'source_id':SOURCE,'start_line':2,'max_lines':3}])
        provider=OpenAIProvider('test',1,2,api_key='unused')
        def decision(args):
            return provider._parse_response({'status':'completed','usage':{'input_tokens':10,'output_tokens':5},
                'output':[{'type':'function_call','name':'aawf_web_read','arguments':json.dumps(args)}]})
        read=decision(plan['next_reads'][0])
        allowed=reviewer.tools; reviewer.tools=tuple(n for n in allowed if n!='web_read')
        with self.assertRaises(PolicyDenied): await self.c.dispatch(reviewer,read.action,read.arguments)
        reviewer.tools=allowed
        for args in plan['next_reads']:
            read=decision(args); await self.c.dispatch(reviewer,read.action,read.arguments)
        self.assertEqual(workflow(self.c,reviewer)['missing_reads']['next_reads'],[])
        self.assertEqual(self.c.ledger.tool_calls,2)
        self.assertEqual(self.reader.usage()['requests'],0)
        self.submit(reviewer,target)
        self.assertTrue(self.store.verify_integrity())

    async def test_partial_citation_support_is_not_mistaken_for_host_semantic_validation(self):
        # Fixed controls: a correct answer is not fully supported by an arbitrary
        # source range. Host read coverage alone must not be described as entailment.
        for start,end,expected in [(2,3,'partial_support'),(5,7,'wrong_subject')]:
            content=answer_content()
            content['answers'][1]['claims'][0]['text']='json.loads accepts str, bytes and bytearray, and invalid JSON raises JSONDecodeError.'
            content['answers'][1]['claims'][0]['citations']=[{'source_id':SOURCE,'start_line':start,'end_line':end}]
            target,reviewer=self.candidate(content)
            await self.read(reviewer,2,6)
            report=self.submit(reviewer,target)
            cited=' '.join(LINES[start-1:end])
            self.assertNotIn('JSONDecodeError',cited,expected)
            self.assertEqual(report['verdict'],'passed')
            self.assertIn('not proof of truth',report['research_checks']['limitation'])

    def test_missing_read_plan_chunks_long_unions_and_bounds_feedback(self):
        from aawf.research import missing_reads
        coverage=[{'source_id':SOURCE,'missing_lines':list(range(1,151))},
                  {'source_id':SOURCE,'missing_lines':[1,2,3]}]
        plan=missing_reads(coverage)
        self.assertEqual([r['max_lines'] for r in plan['next_reads']],[60,60,30])
        self.assertEqual(plan['missing_line_count'],150)
        plan=missing_reads([{'source_id':SOURCE,'missing_lines':list(range(1,733,61))}])
        self.assertEqual(len(plan['next_reads']),8)
        self.assertEqual(plan['remaining_read_count'],12)

    async def test_returned_lines_not_requested_count_and_snapshot_hash_control_coverage(self):
        target, reviewer = self.candidate()
        self.store.event(self.c.id, 'TOOL_COMPLETED', {'tool':'web_read', 'result':{
            'id':SOURCE,'content_sha256':self.source['content_sha256'], 'lines':[{'line':2,'text':LINES[1]}],
            'requested_max_lines':60}}, reviewer.id)
        self.store.event(self.c.id, 'TOOL_COMPLETED', {'tool':'web_read', 'result':{
            'id':SOURCE,'content_sha256':'different-snapshot', 'lines':[{'line':3,'text':LINES[2]},{'line':4,'text':LINES[3]}]}}, reviewer.id)
        coverage = read_coverage(self.c,reviewer,target)
        self.assertEqual(coverage[1]['missing_lines'],[3,4])
        with self.assertRaisesRegex(PolicyDenied,'ALL cited lines'): self.submit(reviewer,target)

    async def test_search_snippets_unknown_sources_invalid_ranges_and_forged_metadata_rejected(self):
        for patch in ({'source_id':'search_123'}, {'start_line':True}, {'start_line':0}, {'end_line':99},
                      {'start_line':4,'end_line':2}, {'url':'https://attacker.example.com'}):
            content = answer_content(); content['answers'][0]['claims'][0]['citations'][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.c._publish(self.lead,ANSWER,'Invalid',content)
        content = answer_content(); content['answers'][0]['claims'][0]['citations']=[]
        with self.assertRaises(ValueError): self.c._publish(self.lead,ANSWER,'Uncited',content)

    async def test_missing_question_and_unresolved_answer_cannot_pass_or_complete(self):
        for unresolved in (False,True):
            content = answer_content()
            if unresolved:
                content['answers'][1].update(status='unresolved',claims=[],limitations='Source unavailable')
            else: content['answers'].pop()
            target, reviewer = self.candidate(content)
            await self.read(reviewer)
            with self.assertRaisesRegex(PolicyDenied,'missing or unresolved'): self.submit(reviewer,target)
            await self.c._cancel(self.lead, reviewer.id, 'End fixture review before checking final selection')
            with self.assertRaisesRegex(PolicyDenied,'missing or unresolved'):
                self.c._completion_preflight(self.lead,[target['id']],[])

    async def test_plain_note_cannot_replace_required_research_deliverable(self):
        note = self.c._publish(self.lead,'note','Answer','An uncited answer')
        with self.assertRaisesRegex(PolicyDenied,'research_answer'):
            self.c._completion_preflight(self.lead,[note['id']],[])

    async def test_incomplete_and_unsupported_review_judgments_block_approval(self):
        target, reviewer = self.candidate(); await self.read(reviewer)
        for field, status in [('claim_checks','unsupported'),('claim_checks','unverified'),
                              ('question_checks','incomplete'),('question_checks','unverified')]:
            content = self.review_content(target); content[field][0]['status']=status
            with self.subTest(field=field,status=status), self.assertRaises(PolicyDenied): self.submit(reviewer,target,content)
        content = self.review_content(target); content['claim_checks'].pop()
        with self.assertRaisesRegex(PolicyDenied,'Every research claim'): self.submit(reviewer,target,content)

    async def test_plain_review_note_cannot_replace_structured_assessment(self):
        target, reviewer = self.candidate(); await self.read(reviewer)
        note = self.c._publish(reviewer,'note','Checks','Everything looks good')
        with self.assertRaisesRegex(PolicyDenied,'exactly one'):
            self.c._report(reviewer,'passed',['Checked'],[note['id']],
                           criterion_checks=inspection_checks(self.task,[note['id']]))

    async def test_submission_lists_only_owned_matching_reviews_and_gives_recoverable_ids(self):
        target,reviewer=self.candidate()
        self.assertEqual(workflow(self.c,reviewer)['submission']['review_artifact_ids'],[])
        note=self.c._publish(reviewer,'note','Notes','Independent observations')
        self.assertEqual(workflow(self.c,reviewer)['submission']['review_artifact_ids'],[])
        evidence=self.c._publish(reviewer,REVIEW,'Checks',self.review_content(target))
        other=self.c._publish(self.lead,ANSWER,'Other answer',answer_content())
        fresh=self.c.agents[self.c._verify(self.lead,other['id'])['agent_id']]
        self.assertEqual(workflow(self.c,fresh)['submission']['review_artifact_ids'],[])
        self.assertNotIn('submission',workflow(self.c,self.lead))
        # Historical/mismatched evidence must not become a schema choice.
        mismatch=copy.deepcopy(evidence);mismatch['id']='artifact_mismatch'
        mismatch['content']['target_sha256']='different-content'
        self.store.put(self.c.id,'artifact',mismatch,'ARTIFACT_CREATED',reviewer.id)
        submission=workflow(self.c,reviewer)['submission']
        self.assertEqual(submission['review_artifact_ids'],[evidence['id']])
        self.assertEqual(submission['next_step'],'verification_report')
        # Merely having a compatible review ID never satisfies the read gate.
        with self.assertRaises(PolicyDenied):
            self.c._report(reviewer,'passed',['Checked'],[evidence['id']],
                criterion_checks=inspection_checks(self.task,[evidence['id']]))
        await self.read(reviewer)
        with self.assertRaises(PolicyDenied) as caught:
            self.c._report(reviewer,'passed',['Checked'],[note['id']],
                criterion_checks=inspection_checks(self.task,[note['id']]))
        self.assertIn(evidence['id'],str(caught.exception))
        self.assertNotIn(mismatch['id'],str(caught.exception))
        report=self.c._report(reviewer,'passed',['Checked'],[evidence['id']],
            criterion_checks=inspection_checks(self.task,[evidence['id']]))
        self.assertEqual(report['verdict'],'passed')

    async def test_early_rejection_with_ordinary_owned_evidence_remains_allowed(self):
        target,reviewer=self.candidate()
        note=self.c._publish(reviewer,'note','Blocking defect','Known unsupported assertion')
        report=self.c._report(reviewer,'failed',['Known defect'],[note['id']],
            criterion_checks=inspection_checks(self.task,[note['id']],'failed'))
        self.assertEqual(report['verdict'],'failed')

    async def test_real_controller_pause_resume_retains_citations_and_exact_read_coverage(self):
        review_content = self.review_content
        class Provider:
            def estimate(self, context, limit): return Usage(10,0,.001)
            async def next(self, c, limit):
                own = [a['id'] for a in c['artifact_index'] if a['author']==c['agent']['id']]
                step = c['agent']['step']
                if c['agent']['role']=='verifier':
                    if step in (0,3):
                        action,args = 'call_tool', {'name':'web_read','arguments':{'source_id':SOURCE,'start_line':2 if step==0 else 3,'max_lines':1 if step==0 else 2}}
                    elif step==1:
                        action,args = 'publish_artifact', {'type':REVIEW,'title':'Checks','content':review_content(c['snapshot']['artifact'])}
                    else:
                        action,args = 'verification_report', {'verdict':'passed','findings':['Source supports answers'],'evidence':own,
                            'criterion_checks':inspection_checks(c['validation_requirements'],own)}
                elif step==0:
                    action,args = 'publish_artifact', {'type':ANSWER,'title':'Answer','content':answer_content()}
                elif step==1:
                    action,args = 'request_verification', {'artifact_id':own[0]}
                elif any(r['artifact_id'] in own and r['status']=='passed' for r in c['verification_status']):
                    action,args = 'complete_agent', {'summary':'Done','artifacts':own}
                else: action,args = 'wait', {}
                return Decision(action,args,Usage(5,0,.001))
        for runner in self.c.runners.values(): runner.cancel()
        await asyncio.gather(*self.c.runners.values(),return_exceptions=True)
        task=replace(self.task,budget=Budget(max_steps_per_agent=3))
        self.c=Controller(task,Provider(),self.store,Registry()); enable_web_research(self.c)
        self.store.put(self.c.id,'web_source',self.source,'WEB_SOURCE_SAVED')
        before=await self.c.run()
        self.assertEqual(before.status,'paused')
        self.assertFalse(before.verified)
        state=load_checkpoint(self.store,self.c.id)
        next_c=Controller(task,Provider(),self.store,Registry()); reader=enable_web_research(next_c)
        restore_controller(next_c,state,replace(task.budget,max_steps_per_agent=8))
        self.c=next_c
        after=await self.c.run()
        self.assertEqual(after.status,'completed')
        self.assertTrue(after.verified)
        self.assertEqual(after.agents_used,2)
        self.assertEqual(reader.usage()['requests'],0)
        rows=after.verification_summary[0]['research_checks']['citation_reads']
        self.assertTrue(all(not r['missing_lines'] for r in rows))
        self.assertEqual(len(rows[1]['read_event_ids']),2,'Coverage combines reads before and after continuation')
        self.assertGreater(after.cost['external_cost'],before.cost['external_cost'])
        self.assertEqual(after.cost['tool_calls'],2)
        self.assertTrue(self.store.verify_integrity())

    async def test_false_support_is_a_measured_semantic_limit_not_host_proven_truth(self):
        # Deliberately dishonest/inaccurate reviewer: structural provenance is not entailment.
        content = answer_content(); content['answers'][0]['claims'][0]['text']='json.loads accepts only str.'
        target, reviewer = self.candidate(content); await self.read(reviewer)
        report = self.submit(reviewer,target)
        self.assertEqual(report['verdict'],'passed')
        answer = target['content']['answers'][0]['claims'][0]['text']
        self.assertFalse(all(term in answer for term in ('str','bytes','bytearray')), 'Fixed host oracle must flag this false approval')
        self.assertIn('reviewer judgments',report['research_checks']['limitation'])

    async def test_failed_review_can_report_unsupported_claim_without_complete_reads(self):
        target, reviewer = self.candidate()
        content = self.review_content(target); content['claim_checks'][0].update(status='unsupported',rationale='Wrong method section')
        report = self.submit(reviewer,target,content,verdict='failed')
        self.assertEqual(report['verdict'],'failed')
        self.assertTrue(report['research_checks']['citation_reads'][0]['missing_lines'])

    async def test_review_binding_is_independent_and_candidate_specific(self):
        first, reviewer = self.candidate()
        with self.assertRaises(PolicyDenied): self.c._publish(self.lead,REVIEW,'Forged',self.review_content(first))
        second = self.c._publish(self.lead,ANSWER,'Revision',answer_content())
        with self.assertRaisesRegex(PolicyDenied,'assigned artifact'):
            self.c._publish(reviewer,REVIEW,'Wrong target',self.review_content(second))
        with self.assertRaises(PolicyDenied): self.c._publish(reviewer,ANSWER,'Replace candidate',answer_content())
        other = self.c.agents[self.c._verify(self.lead,second['id'])['agent_id']]
        await self.read(reviewer)
        self.assertTrue(all(row['missing_lines'] for row in read_coverage(self.c,other,second)))
        self.assertNotIn(first['id'],json.dumps(workflow(self.c,other)))

    async def test_duplicate_ids_and_arbitrary_question_keys_are_rejected(self):
        content = answer_content(); content['answers'][1]['question_id']='research_1'
        with self.assertRaises(ValueError): self.c._publish(self.lead,ANSWER,'Duplicate',content)
        target, reviewer = self.candidate()
        content = self.review_content(target); content['claim_checks'][1]['claim_id']=content['claim_checks'][0]['claim_id']
        with self.assertRaises(ValueError): self.c._publish(reviewer,REVIEW,'Duplicate',content)
        content = self.review_content(target); content['question_checks'][0]['question_id']='made-up'
        with self.assertRaises(ValueError): self.c._publish(reviewer,REVIEW,'Unknown',content)

    async def test_human_report_displays_answers_citations_and_separate_judgments_safely(self):
        content=answer_content(); content['answers'][0]['claims'][0]['text'] += ' <script>alert(1)</script>'
        target, reviewer = self.candidate(content); await self.read(reviewer)
        report = self.submit(reviewer,target)
        data = {'task_id':self.c.id,'events':self.store.events(self.c.id), 'artifacts':[target], 'verification':[report],
                'results':[{'status':'completed','answer_or_artifact':{'summary':'Done','artifacts':[target]}}]}
        md, html = report_markdown(data), report_html(data)
        self.assertIn(QUESTIONS[0],md); self.assertIn('lines 2–3',md)
        self.assertIn('reviewer judged **supported**',md); self.assertIn('Host-recorded read coverage',md)
        self.assertNotIn('<script>alert(1)</script>',html)


class ContractTests(unittest.TestCase):
    def test_explicit_part_limits_and_legacy_identity(self):
        from aawf.research import questions, question_requirements, research_contract_hash
        context={'web_research':research_policy({'seed_urls':[URL]})}
        configure_research(context,QUESTIONS)
        old=copy.deepcopy(context);task=Task('Research',context=context)
        self.assertEqual(research_contract_hash(task),digest(questions(task)))
        configure_research(context,QUESTIONS,[])
        self.assertEqual(context,old)
        for bad in (['3: Unknown question'],['No number'],['1: '],['1: A','1: a'],['1: A']*41,'1: Wrong type',[True],
                    [f'1: Part {i}' for i in range(11)]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):configure_research(context,QUESTIONS,bad)
            self.assertEqual(context,old,'Invalid configuration must not mutate an existing contract')
        configure_research(context,QUESTIONS,['2: Name the exception.','1: All input types.'])
        task=replace(task,context=context)
        self.assertEqual(context['research_contract']['version'],3)
        self.assertEqual(question_requirements(task)[0]['question_id'],'research_2')
        self.assertNotEqual(research_contract_hash(task),digest(questions(task)))
        forged=copy.deepcopy(context);forged['research_contract']['requirements'][0]['id']='research_2_part_9'
        with self.assertRaises(ValueError):questions(replace(task,context=forged))

    def test_parts_are_immutable_during_continuation_and_gui_accepts_them(self):
        from dataclasses import asdict
        from types import SimpleNamespace
        base={'request_id':'research-parts','objective':'Research','web_research':{'seed_urls':[URL]},
              'research_questions':QUESTIONS,'research_requirements':['1: Include all input types.']}
        task=validate_request(base)[2]
        self.assertIn('research_1_part_1',[r['id'] for r in requirements(task)])
        other=validate_request({**base,'research_requirements':['1: Only include str.']})[2]
        self.assertNotEqual(contract_hash(task),contract_hash(other))
        with self.assertRaisesRegex(ValueError,'same research question'):
            restore_controller(SimpleNamespace(task=other),{'task':asdict(task)},task.budget)
    def test_gui_opt_in_and_contract_identity(self):
        base = {'request_id':'research-contract','objective':'Research','web_research':{'seed_urls':[URL]},'research_questions':QUESTIONS}
        task = validate_request(base)[2]
        self.assertEqual([r['id'] for r in requirements(task)],['objective','research_1','research_2'])
        changed = validate_request({**base,'research_questions':[QUESTIONS[0]]})[2]
        self.assertNotEqual(contract_hash(task),contract_hash(changed))
        self.assertIsNone(validate_request({'request_id':'ordinary-task','objective':'Plain task'})[2].context['research_contract'])
        for extra in ({'web_research':None}, {'python_sandbox':True}, {'research_questions':['']}, {'research_questions':'text'}):
            with self.assertRaises(ValueError): validate_request({**base,**extra})

    def test_continuation_cannot_silently_change_research_questions(self):
        # Restore checks immutable contract before touching agent accounts or records.
        from dataclasses import asdict
        from types import SimpleNamespace
        context={'web_research':research_policy({'seed_urls':[URL]})}; configure_research(context,QUESTIONS)
        task=Task('Research',context=context)
        state={'task':asdict(task)}
        other=copy.deepcopy(context); configure_research(other,[QUESTIONS[0]])
        controller=SimpleNamespace(task=replace(task,context=other))
        with self.assertRaisesRegex(ValueError,'same research question'):
            restore_controller(controller,state,task.budget)
