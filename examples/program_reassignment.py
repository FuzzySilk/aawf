"""Exercise a tested worker handoff, a blocked assignment and independent final review."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from aawf import Budget, Controller, Decision, Task, Usage
from aawf.config import openai_settings
from aawf.providers import OpenAIProvider
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status
from aawf.store import Store
from aawf.tools import FileWorkspace, Registry
from aawf.trace import export_trace


CORE='Repair the negative-input behavior in core.py'
BLOCKED='Integrate formatting in display.py'
REPLACEMENT='Finish the blocked display.py formatting assignment'
FILES={'core.py':'def magnitude(n):\n    return n\n','display.py':'def display(n):\n    return str(n)\n',
       'test_core.py':'import unittest\nfrom core import magnitude\nclass Core(unittest.TestCase):\n def test_negative(self): self.assertEqual(magnitude(-3),3)\n',
       'test_display.py':'import unittest\nfrom display import display\nclass Display(unittest.TestCase):\n def test_negative(self): self.assertEqual(display(-3),"value=3")\n',
       'README.md':'Import display from display.py and call display(number). Run python -m unittest discover.\n'}
CHECK='from display import display\nassert [display(n) for n in (-7,0,4)] == ["value=7","value=0","value=4"]\nprint("independent cases passed")'


def tool(name,**kwargs):
    return Decision('call_tool',dict(name=name,arguments=kwargs))


def spawn(objective,**kwargs):
    meta=dict(reason_for_spawn='Separate file assignment',success_condition='Pass focused regression',
              dependency='Shared starting source',existing_agent_overlap='No active owner',independence=1,
              expected_information_gain=1,task_size=1,uncertainty=1,coordination_cost=.1,execution_cost=.1)
    return Decision('spawn_agent',dict(objective=objective,metadata=meta,**kwargs))


class Team:
    def __init__(self, reviewer=None, live_recovery=False):
        self.reviewer=reviewer
        self.final=None
        self.live_recovery=live_recovery
        self.lead_choices=[]

    def choosing_replacement(self, ctx):
        if not self.live_recovery or ctx['agent']['role'] != 'lead':
            return False
        workers = [a for a in ctx['agents'] if a['role'] == 'worker']
        return len(workers) == 2 and [a['status'] for a in workers] == ['completed', 'blocked']

    def estimate(self,ctx,limit):
        return self.reviewer.estimate(ctx,limit) if self.reviewer and (ctx['agent']['role']=='verifier' or (self.choosing_replacement(ctx) and len(self.lead_choices)<4)) else Usage()

    async def next(self,ctx,limit):
        agent,last=ctx['agent'],ctx['last_result']
        if self.choosing_replacement(ctx):
            if len(self.lead_choices) >= 4:
                return Decision('report_blocker', dict(reason='Live recovery choice limit reached.'))
            choice = await self.reviewer.next(ctx, limit)
            self.lead_choices.append(choice.action)
            return choice
        if self.reviewer and agent['role']=='verifier':
            return await self.reviewer.next(ctx,limit)
        if isinstance(last,dict) and (last.get('error') or last.get('success') is False):
            return Decision('report_blocker',dict(reason=str(last)[:1000]))
        step=agent['step']
        if agent['role']=='worker':
            workers = [row for row in ctx['agents'] if row['role'] == 'worker']
            if len(workers) >= 2 and agent['id'] == workers[1]['id']:
                return Decision('report_blocker',dict(reason='Fixture stops this worker before it edits display.py.'))
            first=agent['id']==workers[0]['id']
            if step==0:
                return (tool('edit_file',path='core.py',old_text='return n',new_text='return abs(n)') if first else
                        tool('write_file',path='display.py',content='from core import magnitude\ndef display(n):\n    return f"value={magnitude(n)}"\n'))
            if step==1:
                return tool('run_tests',pattern='test_core.py' if first else 'test_display.py')
            if step==2:
                return Decision('publish_artifact',dict(type='handoff',title='Tested module',content=agent['objective']))
            return Decision('complete_agent',dict(summary='Focused tests passed.',artifacts=[last['id']]))
        if agent['role']=='verifier':
            paths=list(FILES)
            if step<len(paths):
                return tool('read_file',path=paths[step])
            if step==len(paths):
                return tool('run_tests')
            if step==len(paths)+1:
                return tool('run_check',code=CHECK)
            if step==len(paths)+2:
                return Decision('publish_artifact',dict(type='inspection',title='Independent checks',content='Full suite and three independent display cases passed.'))
            evidence=[last['id']]
            checks=[dict(criterion_id=r['id'],status='passed',method='execution',rationale='Verified with separate executable cases.',
                         evidence=evidence,tool_event_ids=[ctx['execution_evidence'][-1]['event_id']]) for r in ctx['validation_requirements']]
            return Decision('verification_report',dict(verdict='passed',findings=['Reviewed the integrated program.'],evidence=evidence,criterion_checks=checks))
        roster={a['objective']:a for a in ctx['agents'] if a['role']=='worker'}
        if CORE not in roster:
            return spawn(CORE,files=['core.py'])
        if BLOCKED not in roster:
            return spawn(BLOCKED,files=['display.py'])
        active=[a['id'] for a in roster.values() if a['status'] not in ('completed','blocked','failed')]
        if active:
            return Decision('wait',dict(agent_ids=active))
        if sum(a['role']=='worker' for a in ctx['agents']) < 3:
            return spawn(REPLACEMENT,recover_worker_id=roster[BLOCKED]['id'])
        if self.final:
            if any(a['role']=='verifier' and a['status'] not in ('completed','failed','blocked') for a in ctx['agents']):
                return Decision('wait',{})
            return Decision('complete_program',dict(artifact_id=self.final,summary='Integrated and verified.'))
        if isinstance(last,dict) and last.get('type')=='program':
            self.final=last['id']
            return Decision('request_verification',dict(artifact_id=self.final))
        if isinstance(last,dict) and last.get('success'):
            return Decision('publish_program',dict(title='Magnitude formatter',summary='Formats the absolute value of a number.'))
        return tool('run_tests')


async def run(args):
    state=sandbox_status()
    if not state['ready']:
        raise ValueError(state['message'])
    args.output.mkdir(parents=True,exist_ok=False)
    ws=FileWorkspace(args.output/'files')
    for path,content in FILES.items():
        ws.write(path,content)
    runner=DockerPython(ws,state['image_id'],state['execution_environment'])
    task=Task('Deliver display(n) returning value= followed by the nonnegative magnitude. Preserve tested work. If a worker blocks, delegate only its outstanding assignment to a replacement. Independently inspect all files and test the integrated program.',
              context=dict(python_sandbox=True,execution_environment=state['execution_environment'],required_files=list(FILES)),
              budget=Budget(max_agents=5,max_external_cost=args.max_cost,max_tokens=400000,max_output_tokens=4096,max_wall_time=300))
    store=Store(args.output/'trace.sqlite')
    try:
        team=Team(OpenAIProvider(**openai_settings(args)) if args.live else None, args.live_recovery)
        c=Controller(task,team,store,Registry(ws.tools()+runner.tools()))
        enable_program_workflow(c,ws)
        result=await c.run()
        events=store.events(c.id)
        workers=[a.id for a in c.agents.values() if a.role=='worker']
        first=workers[0] if workers else None
        blocked=workers[1] if len(workers)>1 else None
        replacement=workers[2] if len(workers)==3 else None
        handoff=next((h for h in store.records(c.id,'file_handoff') if h['from']==first),{})
        core_hash=hashlib.sha256(ws.read('core.py').encode()).hexdigest()
        writes=[e for e in events if e['event_type']=='TOOL_COMPLETED' and e['payload']['tool'] in ('write_file','edit_file')
                and e['payload']['result'].get('changed')]
        transfers=[e['payload'] for e in events if e['event_type']=='BLOCKED_ASSIGNMENT_REPLACED']
        tested=any(e['agent_id']==first and e['event_type']=='TOOL_COMPLETED' and e['payload']['tool']=='run_tests'
                   and e['payload']['result']['success'] and any(f['path']=='core.py' and f['sha256']==core_hash
                   for f in e['payload']['result']['files']) for e in events)
        evidence=dict(status=result.status,verified=result.verified,worker_tested=tested,
                      retained=handoff.get('files',{}).get('core.py')==core_hash,
                      edits=[(e['agent_id'],e['payload']['result']['path']) for e in writes],
                      transfers=transfers,live_lead_choices=team.lead_choices,usage=result.cost,audit=store.verify_integrity())
        evidence['passed']=(result.status=='completed' and result.verified and tested and evidence['retained']
                            and evidence['edits']==[(first,'core.py'),(replacement,'display.py')]
                            and transfers==[dict(blocked_worker=blocked,replacement=replacement,files=['display.py'])]
                            and evidence['audit'])
        (args.output/'assessment.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
        export_trace(store,c.id,args.output/'trace.html')
        print(json.dumps(evidence))
        return evidence['passed']
    finally:
        store.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--live',action='store_true',help='Use GPT-5.4 for independent review')
    p.add_argument('--live-recovery',action='store_true',help='Give the recovery decision to the live lead for up to four calls')
    p.add_argument('--max-cost',type=float,default=0)
    p.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    args=p.parse_args()
    if args.live_recovery and not args.live:
        p.error('--live-recovery requires --live')
    if args.live and not 0<args.max_cost<=2:
        p.error('Provide a positive cap up to $2')
    raise SystemExit(not asyncio.run(run(args)))
