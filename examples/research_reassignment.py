"""Controlled research reassignment with optional live lead choice and independent review."""
import argparse
import asyncio
import json
from contextlib import closing
from pathlib import Path

from aawf import Budget, Controller, Decision, Task, Usage
from aawf.config import openai_settings
from aawf.providers import OpenAIProvider
from aawf.research import ANSWER, REVIEW, configure_research
from aawf.research_cases import SOURCE, QUESTIONS, URL, research_cases, source_record
from aawf.store import Store
from aawf.trace import export_trace
from aawf.web_research import WebResearch, research_policy
from examples.program_reassignment import spawn, tool


def original_form(answer):
    return dict(question_id=answer['question_id'], status=answer['status'], limitations=answer['limitations'],
                claims=[dict(text=c['text'], citations=[{k:r[k] for k in ('source_id','start_line','end_line')}
                       for r in c['citations']]) for c in answer['claims']])


class Team:
    def __init__(self, live, live_synthesis=False):
        self.live = live
        self.recovery_calls = 0
        self.live_synthesis = live_synthesis
        self.synthesis_calls = 0

    def synthesizing(self, ctx):
        if not self.live_synthesis or ctx['agent']['role'] != 'lead':
            return False
        workers = ctx['research_workflow']['assigned_questions']
        delivered = any(a['type'] == ANSWER and a['author'] == ctx['agent']['id'] for a in ctx['artifact_index'])
        return not delivered and [a['status'] for a in workers] == ['completed', 'blocked', 'completed']

    def choice(self, ctx):
        if ctx['agent']['role'] != 'lead':
            return False
        assignments = ctx['research_workflow']['assigned_questions']
        return [a['status'] for a in assignments] == ['completed', 'blocked']

    def estimate(self, ctx, limit):
        if self.live and (ctx['agent']['role']=='verifier' or (self.choice(ctx) and self.recovery_calls < 4)
                          or (self.synthesizing(ctx) and self.synthesis_calls < 6)):
            return self.live.estimate(ctx, limit)
        return Usage()

    async def next(self, ctx, limit):
        agent, last = ctx['agent'], ctx['last_result']
        role, step = agent['role'], agent['step']
        if self.live and role=='verifier':
            return await self.live.next(ctx,limit)
        if self.synthesizing(ctx) and self.live:
            if self.synthesis_calls == 6:
                return Decision('report_blocker', {'reason':'Synthesis decision limit reached'})
            self.synthesis_calls += 1
            return await self.live.next(ctx,limit)
        if self.choice(ctx) and self.live:
            if self.recovery_calls == 4:
                return Decision('report_blocker', {'reason':'Recovery decision limit reached'})
            self.recovery_calls += 1
            return await self.live.next(ctx,limit)
        if isinstance(last,dict) and last.get('error'):
            return Decision('report_blocker', {'reason':str(last['error'])})
        if role=='worker':
            question = ctx['research_workflow']['assigned_question']
            if agent['objective'] == 'Investigate the second question' and agent['id']==next(
                    a['id'] for a in ctx['agents'] if a['objective']=='Investigate the second question'):
                return Decision('report_blocker', {'reason':'Investigation interrupted before obtaining evidence.'})
            if step==0:
                return tool('web_read',source_id=SOURCE,start_line=1,max_lines=5)
            if step==1:
                finding=next(row for row in research_cases()[0].content['answers'] if row['question_id']==question)
                return Decision('publish_artifact',dict(type=ANSWER,title='Cited finding',content={'answers':[finding]}))
            return Decision('complete_agent',dict(summary='Cited finding available.',artifacts=[last['id']]))
        if role=='verifier':
            if step==0:
                return tool('web_read',source_id=SOURCE,start_line=1,max_lines=5)
            if step==1:
                target=ctx['snapshot']['artifact']
                answers=target['content']['answers']
                return Decision('publish_artifact',dict(type=REVIEW,title='Review against saved reference',content=dict(
                    target_artifact_id=target['id'],claim_checks=[dict(claim_id=c['id'],status='supported',rationale='Matched saved reference.') for a in answers for c in a['claims']],
                    question_checks=[dict(question_id=a['question_id'],status='complete',rationale='Addresses the requested API behavior.') for a in answers])))
            refs=[last['id']]
            checks=[dict(criterion_id=r['id'],status='passed',method='inspection',rationale='Inspected cited API behavior.',evidence=refs,tool_event_ids=[]) for r in ctx['validation_requirements']]
            return Decision('verification_report',dict(verdict='passed',findings=['Checked both answers.'],evidence=refs,criterion_checks=checks))
        assignments=ctx['research_workflow']['assigned_questions']
        for i,title in enumerate(('Investigate parser and scanner inputs','Investigate the second question')):
            if len(assignments)==i:
                return spawn(title,research_question_id=f'research_{i+1}')
        if self.choice(ctx):
            return spawn('Resolve invalid input behavior',research_question_id='research_2',recover_worker_id=assignments[1]['worker_id'])
        active=[a['worker_id'] for a in assignments if a['status'] not in ('completed','blocked','failed')]
        if active:
            return Decision('wait',dict(agent_ids=active))
        published=[a for a in ctx['artifact_index'] if a['type']==ANSWER]
        final=next((a for a in published if a['author']==agent['id']),None)
        if final:
            status=next(row for row in ctx['verification_status'] if row['artifact_id']==final['id'])
            if status['active_verifier_ids']:
                return Decision('wait',dict(agent_ids=status['active_verifier_ids']))
            if status['status']=='passed':
                return Decision('complete_agent',dict(summary='Both API questions answered.',artifacts=[final['id']]))
            if status['status'] in ('failed','unresolved'):
                return Decision('report_blocker',dict(reason='Independent review did not approve.'))
            return Decision('request_verification',dict(artifact_id=final['id']))
        return Decision('assemble_research_answer', dict(title='Integrated API findings',
                        artifact_ids=[a['id'] for a in published]))


async def run(args):
    ctx={'web_research':research_policy({'seed_urls':[URL],'max_requests':2,'search':False})}
    configure_research(ctx,QUESTIONS)
    task=Task('Keep the first completed cited finding. If the other investigator blocks, delegate only its unanswered question to a replacement. Verify both final answers against the saved API reference.',
              context=ctx,budget=Budget(max_agents=5,max_tokens=400000,max_external_cost=args.max_cost,max_wall_time=300,max_output_tokens=4096))
    gold=research_cases()[0].content['answers']
    def oracle(_, artifacts):
        return (len(artifacts)==1 and [original_form(row) for row in artifacts[0]['content']['answers']]==gold)
    args.output.mkdir(parents=True,exist_ok=False)
    with closing(Store(args.output/'trace.sqlite')) as store:
        team=Team(OpenAIProvider(**openai_settings(args)) if args.live else None, args.live_synthesis)
        c=Controller(task,team,store,acceptance=oracle)
        for item in WebResearch(c).tools():
            if item.name in ('web_sources','web_find','web_read'):
                c.tools.register(item)
        store.put(c.id,'web_source',source_record(),'WEB_SOURCE_SAVED')
        result=await c.run()
        workers=[a for a in c.agents.values() if a.role=='worker']
        artifacts=store.records(c.id,'artifact')
        findings=[a for a in artifacts if a['type']==ANSWER and a['author']!=c.root_id]
        finals=[a for a in artifacts if a['type']==ANSWER and a['author']==c.root_id]
        reviews=store.records(c.id,'verification')
        final=finals[-1] if finals else {}
        events=store.events(c.id)
        transfers=[e['payload'] for e in events if e['event_type']=='BLOCKED_ASSIGNMENT_REPLACED']
        retained=(len(findings)==2 and len(workers)==3 and [a['author'] for a in findings]==[workers[0].id,workers[2].id]
                  and final.get('evidence')==[f['id'] for f in findings] and final['content']['answers']==[f['content']['answers'][0] for f in findings])
        scoped=len(workers)==3 and transfers==[dict(blocked_worker=workers[1].id,replacement=workers[2].id,question_id='research_2')]
        checked=[r['question_id'] for review in reviews if review['artifact_id']==final.get('id') and review['verdict']=='passed'
                 for r in review['research_checks']['question_checks'] if r['status']=='complete']
        assessment=dict(status=result.status,retained=retained,scoped=scoped,verified_questions=checked,
                        live_recovery_calls=team.recovery_calls,live_synthesis_calls=team.synthesis_calls,usage=result.cost,integrity=store.verify_integrity())
        assessment['passed']=bool(result.status=='completed' and result.verified and retained and scoped and sorted(checked)==['research_1','research_2'] and assessment['integrity'])
        (args.output/'assessment.json').write_text(json.dumps(assessment,indent=2),encoding='utf-8')
        export_trace(store,c.id,args.output/'trace.html')
        print(json.dumps(assessment))
        return assessment['passed']


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--live',action='store_true')
    p.add_argument('--live-synthesis',action='store_true',help='Also let the live lead select and integrate the final findings')
    p.add_argument('--max-cost',type=float,default=0)
    p.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    args=p.parse_args()
    if args.live_synthesis and not args.live:
        p.error('--live-synthesis requires --live')
    if args.live and not 0<args.max_cost<=2:
        p.error('Use a positive cap up to $2')
    raise SystemExit(not asyncio.run(run(args)))
