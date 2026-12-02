"""Fit a small advisory model from paired observed runs; evaluate on separate task families."""
import argparse
import asyncio
import json
from pathlib import Path

from aawf.spawn_advice import fit, heuristic, prediction
from examples.research_decisions import Session, context
from examples.swarm_decisions import integer_answer


# Family split is fixed before collecting outcomes. No answer or provider output is a model feature.
FAMILIES=(
    ('train','warehouse','received units','returned units',-1),
    ('train','events','confirmed seats','new bookings',1),
    ('held_out','printing','pages printed','rejected pages',-1),
    ('held_out','journey','minutes underway','delay minutes',1),
)


async def collect(session):
    rows=[]
    for f,(split,family,left,right,sign) in enumerate(FAMILIES):
        for variation in range(3):
            n,m=57+7*f+variation, 8+f+2*variation
            private=variation!=0
            shared=f'{left}: {n}.'+(f' {right}: {m}.' if not private else '')
            question=f'Compute {left} {"minus" if sign<0 else "plus"} {right}.'
            metadata=dict(independence=.9,expected_information_gain=.25 if not private else .85,
                          task_size=.45 if variation!=2 else .9,uncertainty=.6 if private else .2,
                          coordination_cost=.07,execution_cost=.10)
            row=dict(split=split,family=family,variation=variation,metadata=metadata,expected=n+sign*m)
            async def ask(goal,stage,reference):
                if session is None:
                    return reference
                decision=await session.call(context(goal+' Publish one finding with integer content. '
                    'When a required input is missing publish unknown.'),[family,variation,stage])
                return integer_answer(decision.arguments.get('content')) if decision and decision.action=='publish_artifact' else None
            for branch in (('direct','spawn') if (f+variation)%2==0 else ('spawn','direct')):
                before=session.spent if session else 0
                extra=''
                if branch=='spawn':
                    note=await ask(f'Your worksheet shows {right}: {m}. Report {right}.','worker',m)
                    extra=f' The worker reported {right}: {note}.'
                value=await ask(question+' '+shared+extra,branch,row['expected'] if extra or not private else None)
                cost=session.spent-before if session else (.02 if branch=='spawn' else .01)
                row[branch]=dict(answer=value,accepted=value==row['expected'],cost=cost,
                                 utility=int(value==row['expected'])-cost)
            rows.append(row)
            if session:
                session.record(dict(event='paired_outcome',row=row))
    return rows


def evaluate(rows):
    training=[r for r in rows if r['split']=='train']
    held=[r for r in rows if r['split']=='held_out']
    if not held or {r['family'] for r in training}&{r['family'] for r in held}:
        raise ValueError('Held-out task families must be disjoint')
    model=fit(training)
    results={}
    for label in ('heuristic','learned','admissible_learned'):
        choices=[]
        for r in held:
            allowed=heuristic(r['metadata'])>0
            predicted=prediction(model,r['metadata'])>0
            spawn=allowed if label=='heuristic' else predicted and (allowed or label=='learned')
            choices.append(r['spawn' if spawn else 'direct'])
        results[label]=dict(accepted=sum(r['accepted'] for r in choices),tasks=len(held),
                            cost=sum(r['cost'] for r in choices),total_utility=sum(r['utility'] for r in choices))
    return model,results


async def run(args):
    session=Session(args) if args.live else None
    rows=await collect(session)
    model,results=evaluate(rows)
    if session:
        (args.output/'adviser.json').write_text(json.dumps(model,indent=2),encoding='utf-8')
        (args.output/'assessment.json').write_text(json.dumps(dict(rows=rows,results=results,cost=session.spent),indent=2),encoding='utf-8')
    print(json.dumps(dict(model=model,results=results)))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--live',action='store_true')
    p.add_argument('--output',type=Path)
    p.add_argument('--max-cost',type=float)
    p.set_defaults(probe='spawn-adviser',model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    args=p.parse_args()
    if args.live and (not args.output or not args.max_cost):
        p.error('Provide fresh output and aggregate cap')
    asyncio.run(run(args))
