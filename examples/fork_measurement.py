"""Matched worker decisions with and without a real parent context fork."""
import argparse
import asyncio
import json
from pathlib import Path

from aawf import Budget, Controller, Decision, Features, Task, Usage
from aawf.config import openai_settings
from aawf.providers import OpenAIProvider
from aawf.store import Store
from examples.research_decisions import context
from examples.swarm_decisions import integer_answer


CASES={'inventory':('Report received minus shipped.',{'received':48,'shipped':19},29),
       'capacity':('Report seats minus committed seats.',{'seats':65,'committed':38},27)}


class ForkProvider:
    def __init__(self,case,live):
        self.goal,self.facts,self.expected=CASES[case]
        self.live=live
        self.archive=None
        self.attempts=0

    def prompt(self,ctx):
        last=ctx['last_result']
        if (ctx['agent']['role']!='worker' or self.attempts>=2 or
                isinstance(last,dict) and last.get('type')=='answer'):
            return None
        packet=context(self.goal+' Use the inherited facts if available; otherwise read the archive by its ID. '
                       'Publish one finding with integer content.')
        packet.update(snapshot=ctx['snapshot'],artifact_index=[{'id':self.archive,'type':'archive','title':'Archive'}])
        if isinstance(last,dict) and 'artifacts' in last:
            packet['last_result']=last
        return packet

    def estimate(self,ctx,limit):
        packet=self.prompt(ctx)
        return self.live.estimate(packet,limit) if self.live and packet else Usage()

    async def next(self,ctx,limit):
        last=ctx['last_result']
        if ctx['agent']['role']=='worker':
            if isinstance(last,dict) and last.get('type')=='answer':
                return Decision('complete_agent',dict(summary='Submitted answer.',artifacts=[last['id']]))
            packet=self.prompt(ctx)
            if packet is None:
                return Decision('report_blocker',{'reason':'No answer in two worker calls.'})
            self.attempts+=1
            if self.live:
                d=await self.live.next(packet,limit)
            elif ctx['snapshot'].get('known_facts') or isinstance(last,dict) and last.get('artifacts'):
                d=Decision('publish_artifact',dict(content=self.expected))
            else:
                d=Decision('read_artifacts',dict(artifact_ids=[self.archive]))
            if d.action=='publish_artifact':
                return Decision(d.action,dict(type='answer',title='Worker result',
                                             content=integer_answer(d.arguments.get('content'))),d.usage)
            if d.action in ('read_workspace','read_artifacts'):
                return d
            return Decision('report_blocker',{'reason':'Unexpected decision.'},d.usage)
        if self.archive is None:
            if not isinstance(last,dict) or last.get('type')!='archive':
                return Decision('publish_artifact',dict(type='archive',title='Archive',content=self.facts))
            self.archive=last['id']
            metadata=dict(reason_for_spawn='Compute the balance',success_condition='Return integer',dependency='Archive',
                          existing_agent_overlap='None',independence=1,expected_information_gain=1,task_size=1,
                          uncertainty=1,coordination_cost=.1,execution_cost=.1)
            return Decision('spawn_agent',dict(objective=self.goal,metadata=metadata,context_mode='fork',
                            snapshot=dict(known_facts=self.facts,relevant_artifacts=[self.archive])))
        workers=[a for a in ctx['agents'] if a['role']=='worker']
        if any(a['status'] in ('running','pending','waiting') for a in workers):
            return Decision('wait',dict(agent_ids=[a['id'] for a in workers]))
        answers=[a['id'] for a in ctx['artifact_index'] if a['type']=='answer']
        if not answers or isinstance(last,dict) and last.get('error'):
            return Decision('report_blocker',dict(reason='No accepted answer.'))
        return Decision('complete_agent',dict(summary='Returned worker result.',artifacts=answers))


async def run(args):
    args.output.mkdir(parents=True,exist_ok=False)
    live=OpenAIProvider(**openai_settings(args)) if args.live else None
    rows=[]
    for case,order in [('inventory',(True,False)),('capacity',(False,True))]:
        for enabled in order:
            task=Task('Compute the archived balance',require_verification=False,
                      features=Features(context_forking=enabled,verification=False),
                      budget=Budget(max_agents=2,max_tokens=150000,max_external_cost=args.max_cost/4,
                                    max_output_tokens=1200,max_steps_per_agent=10,max_action_retries=0))
            provider=ForkProvider(case,live)
            store=Store(args.output/f'{case}-{enabled}.sqlite')
            try:
                c=Controller(task,provider,store,acceptance=lambda _,arts:len(arts)==1 and arts[0]['content']==CASES[case][2])
                result=await c.run()
                ids={a.id for a in c.agents.values() if a.role=='worker'}
                reads=sum(e['event_type']=='ARTIFACTS_READ' and e['agent_id'] in ids for e in store.events(c.id))
                rows.append(dict(case=case,fork=enabled,status=result.status,reads=reads,calls=provider.attempts,
                                 cost=result.cost,integrity=store.verify_integrity()))
            finally:
                store.close()
    (args.output/'assessment.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
    print(json.dumps(rows))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--live',action='store_true')
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--max-cost',type=float,default=0)
    p.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    args=p.parse_args()
    if args.live and not 0<args.max_cost<=2:
        p.error('Set a positive aggregate cap up to $2')
    asyncio.run(run(args))
