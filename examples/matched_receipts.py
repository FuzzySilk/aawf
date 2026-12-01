"""Six matched-budget runs on a three-depot receipt reconciliation task."""
import argparse
import asyncio
from contextlib import closing
import json
from pathlib import Path

from aawf import Budget
from aawf.benchmarks import Case, ScriptedProvider
from aawf.config import openai_settings
from examples.swarm_schedule import connection_preflight
from aawf.evaluation import run_evaluations
from aawf.providers import OpenAIProvider
from aawf.store import Store


def fixture():
    values = {'east':[12,-3,2], 'north':[8,1,-4], 'west':[15,-8,3]}
    inputs = [dict(id=k,operation='sum',values=v,question='Return net received units after the three signed adjustments.') for k,v in values.items()]
    expected = {'findings':[{'id':'east','value':11},{'id':'north','value':5},{'id':'west','value':10}]}
    return Case('depot_receipts','Reconcile signed inventory receipt adjustments at three depots. Report net units for each depot.',inputs,expected)


async def run(args):
    cap = args.max_cost
    if args.live and (cap is None or not 0 < cap <= 2):
        raise ValueError('Choose a positive total experiment cap up to $2.')
    case = fixture()
    if args.live:
        settings = openai_settings(args)
        connection_preflight()
        factory = lambda: OpenAIProvider(**settings)
    else:
        factory = ScriptedProvider
    args.output.mkdir(parents=True,exist_ok=False)
    budget = Budget(max_external_cost=(cap/6 if args.live else 1),max_tokens=120000,max_steps_per_agent=16,
                    max_agents=5,max_wall_time=120,max_output_tokens=1600,max_action_retries=1)
    result = await run_evaluations(args.output,[case],factory,repetitions=2,budget=budget,
                                   provider_label='gpt-5.4/medium' if args.live else 'scripted')
    expected = {v['id']:v['value'] for v in case.expected['findings']}
    with closing(Store.readonly(args.output/'traces.sqlite')) as store:
        if not store.verify_integrity():
            raise ValueError('Comparison trace integrity failed.')
        for row in result['rows']:
            task = row['task_id']
            workers = {a['id'] for a in store.records(task,'agent') if a['role']=='worker'}
            useful = set()
            for a in store.records(task,'artifact'):
                body = a['content']
                if a['author'] in workers and isinstance(body,dict) and isinstance(body.get('findings'),list):
                    for v in body['findings']:
                        if isinstance(v,dict) and isinstance(v.get('id'),str) and v['id'] in expected and v.get('value')==expected[v['id']]:
                            useful.add(v['id'])
            row['worker_items_matching_host_key'] = len(useful)
            row['uncertain_calls'] = store.records(task,'result')[-1]['cost']['uncertain_calls']
    summary = {}
    for mode in ('single','fixed','adaptive'):
        rows = [r for r in result['rows'] if r['variant']==mode]
        summary[mode] = dict(completed_correct=sum(int(r['quality']) for r in rows),trials=len(rows),
                             cost=sum(r['external_cost'] for r in rows),seconds=[round(r['wall_clock_time'],2) for r in rows],
                             worker_items=[r['worker_items_matching_host_key'] for r in rows],statuses=[r['status'] for r in rows],
                             uncertain_calls=sum(r['uncertain_calls'] for r in rows))
    report = dict(model=result['provider'],per_run_cost_cap=budget.max_external_cost,summary=summary,rows=result['rows'],
        limitations='Two repetitions of one task; worker matches measure correct intermediate output, not causal reuse. Single has no independent review.')
    (args.output/'comparison.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(summary,indent=2))


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--live',action='store_true')
    p.add_argument('--max-cost',type=float)
    p.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,request_timeout=70,env_file=None)
    asyncio.run(run(p.parse_args()))
