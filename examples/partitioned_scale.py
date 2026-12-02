"""Measure exact inventory exception lists on the same 32 independent records at each size."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import random
import time
from threading import Lock

from aawf import Budget, Controller, Decision, Features, OrganizationV3, Task, Usage
from aawf.artifact_protocol import NAME
from aawf.config import openai_settings
from aawf.providers import OpenAIProvider
from aawf.store import Store, canonical


def records(seed):
    rng = random.Random(seed)
    rows = []
    for site in range(1,33):
        limit = rng.randrange(5,15)
        final = rng.randrange(3,17)
        revisions = [(1,rng.randrange(3,17)), (2,final), (2,final)]
        rng.shuffle(revisions)
        rows.append(dict(site=site, minimum=limit, revisions=revisions))
    return rows


def expected(rows):
    return [r['site'] for r in rows if max(r['revisions'],key=lambda pair:pair[0])[1] < r['minimum']]


class Focused(OpenAIProvider):
    def __init__(self, **settings):
        super().__init__(**settings)
        self.lock = Lock()
        self.in_flight = self.request_peak = 0

    def _request(self, context, max_output_tokens):
        with self.lock:
            self.in_flight += 1
            self.request_peak = max(self.request_peak, self.in_flight)
        try:
            return super()._request(context, max_output_tokens)
        finally:
            with self.lock:
                self.in_flight -= 1

    def _payload(self, ctx, limit):
        payload = super()._payload(ctx,limit)
        payload['tools'] = [t for t in payload['tools'] if t['name']==NAME]
        payload['input'] = ctx['task']['objective']
        payload['instructions'] = 'Publish one finding with content_format=json and content encoding a JSON list of integers. An empty list is valid.'
        return payload


class Team:
    def __init__(self, shards, live):
        self.shards, self.live = shards, live
        self.active = self.peak = self.bytes = self.calls = 0
        self.collected = {}

    def prompt(self, ctx):
        index = int(ctx['agent']['objective'].split()[-1])
        return {'agent':{'role':'worker'}, 'tools':[], 'task':{'objective':
            'For each site select the highest revision number. The revision pairs are [version, inventory]. '
            'Repeated versions are duplicate observations. Return the sorted site IDs whose latest inventory is strictly below minimum. Records: '
            +canonical(self.shards[index])}}

    def estimate(self, ctx, limit):
        if self.live and ctx['agent']['role']=='worker' and ctx['agent']['step']==0:
            return self.live.estimate(self.prompt(ctx),limit)
        return Usage()

    async def next(self, ctx, limit):
        agent, last = ctx['agent'], ctx['last_result']
        if agent['role']=='worker':
            index=int(agent['objective'].split()[-1])
            if agent['step']==0:
                prompt=self.prompt(ctx)
                self.bytes+=len(prompt['task']['objective'].encode())
                self.active+=1
                self.calls+=1
                self.peak=max(self.active,self.peak)
                try:
                    if self.live:
                        return await self.live.next(prompt,limit)
                    await asyncio.sleep(.05)
                    return Decision('publish_artifact',dict(type='finding',title='Exception list',content=expected(self.shards[index])))
                finally:
                    self.active-=1
            if isinstance(last,dict) and 'id' in last:
                return Decision('complete_agent',dict(summary='Submitted site exceptions.',artifacts=[last['id']]))
            return Decision('report_blocker',dict(reason='Missing publication.'))
        workers=[a for a in ctx['agents'] if a['role']=='worker']
        active=[a['id'] for a in workers if a['status'] not in ('completed','blocked','failed','budget_exhausted')]
        if active:
            return Decision('wait',dict(agent_ids=active))
        if any(a['status']!='completed' for a in workers):
            return Decision('report_blocker',dict(reason='Some shards did not finish.'))
        if isinstance(last,dict) and last.get('type')=='combined':
            return Decision('complete_agent',dict(summary='Merged site exceptions.',artifacts=[last['id']]))
        if isinstance(last,dict) and last.get('error'):
            return Decision('report_blocker',dict(reason='Host rejected the merge.'))
        if isinstance(last,dict) and 'unavailable_ids' in last:
            for a in last['artifacts']:
                self.collected[a['author']]=a['content']
        missing=[a['id'] for a in ctx['artifact_index'] if a['author'] not in self.collected and a['author']!=agent['id']]
        if missing:
            return Decision('read_artifacts',dict(artifact_ids=missing[:20]))
        return Decision('publish_artifact',dict(type='combined',title='Per-shard exceptions',content=self.collected))


async def trial(size, repeat, directory, live, cap):
    if live:
        live.request_peak = 0
    rows=records(731+repeat)
    shards=[rows[i::size] for i in range(size)]
    team=Team(shards,live)
    org=OrganizationV3(population='fixed',workers=size,worker_slots=size,verifier_slots=0,
                       verification='disabled',communication='isolated',max_active_solvers=size)
    task=Task('Identify all inventory exceptions across the 32 sites.',features=Features(mode='fixed',verification=False),
              fixed_subtasks=tuple(f'Reconcile shard {i}' for i in range(size)),require_verification=False,organization=org,
              context={'artifact_only':True},budget=Budget(max_agents=size+1,max_external_cost=cap,max_tokens=800000,max_output_tokens=1600,
                                                        max_wall_time=240,max_steps_per_agent=100,max_action_retries=0))
    start=time.monotonic()
    with closing(Store(directory/f'{repeat}-{size}.sqlite')) as store:
        def accepted(_, artifacts):
            targets={a.id:expected(shards[int(a.objective.split()[-1])]) for a in controller.agents.values() if a.role=='worker'}
            return len(artifacts)==1 and canonical(artifacts[0]['content'])==canonical(targets)
        controller=Controller(task,team,store,acceptance=accepted)
        result=await controller.run()
        correct=sum(canonical(team.collected.get(w.id))==canonical(expected(shards[int(w.objective.split()[-1])]))
                    for w in controller.agents.values() if w.role=='worker')
        return dict(size=size, repeat=repeat, status=result.status, correct_shards=correct, calls=team.calls,
                    peak=team.peak, request_peak=live.request_peak if live else None,
                    seconds=round(time.monotonic()-start,3), prompt_bytes=team.bytes,
                    charged=result.cost['external_cost'], uncertain=result.cost['uncertain_calls'], audit=store.verify_integrity())


def justified(rows, small, large):
    # Paired workload and exact correctness. Greater cost needs a measured benefit on both repeats.
    for repeat in (0,1):
        a=next(r for r in rows if r['size']==small and r['repeat']==repeat)
        b=next(r for r in rows if r['size']==large and r['repeat']==repeat)
        if (b['status']!='completed' or b['correct_shards']!=large or not a['audit'] or not b['audit']
                or a['uncertain'] or b['uncertain'] or b['charged']>2.5*a['charged']
                or (a['status']=='completed' and b['seconds']>.8*a['seconds'])):
            return False
    return True


async def main(args):
    if args.live and not 0<args.max_cost<=2:
        raise ValueError('Choose a positive cap up to $2.')
    args.output.mkdir(parents=True,exist_ok=False)
    live=Focused(**openai_settings(args)) if args.live else None
    rows=[]
    # Reverse order on the second pair to reduce warm-up/order bias.
    schedule = [(4,0),(8,0),(8,1),(4,1),(16,0),(16,1),(32,0),(32,1)]
    if args.large_pair:
        schedule = [(16,0),(32,0),(32,1),(16,1)]
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=32))
    for size, repeat in schedule:
        if live and not args.large_pair and size>=16 and not justified(rows,size//4,size//2):
            print(f'Stopping before {size}: smaller teams did not meet the paired quality/latency and cost gate.')
            break
        cap=max(0,args.max_cost-sum(r['charged'] for r in rows))
        if live and (cap<=0 or any(r['uncertain'] for r in rows)):
            break
        row=await trial(size,repeat,args.output,live,cap)
        rows.append(row)
        print(json.dumps(row),flush=True)
        (args.output/'assessment.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
        if not live and row['status']!='completed':
            raise ValueError('Scripted control failed')
        if args.large_pair and (not row['audit'] or row['uncertain'] or row['calls'] != size):
            break


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--live',action='store_true')
    p.add_argument('--large-pair',action='store_true',help='Directly compare 16 and 32 workers on both seeds, within the same total cap.')
    p.add_argument('--max-cost',type=float,default=0)
    p.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    asyncio.run(main(p.parse_args()))
