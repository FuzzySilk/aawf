"""Bounded follow-up to a real, suboptimal worker vote on the packing fixture."""
import argparse
import asyncio
import json
from contextlib import closing
from pathlib import Path

from aawf.store import Store
from examples.research_decisions import Session, context
from examples.swarm_decisions import ITEMS, optimum


def inspect_votes(directory):
    with closing(Store.readonly(directory/'trace.sqlite')) as store:
        events = store.events()
        if not store.verify_integrity() or len({e['task_id'] for e in events})!=1:
            raise ValueError('Expected an intact packing trace')
        tid = events[0]['task_id']
        workers = {a['id'] for a in store.records(tid,'agent') if a['role']=='worker' and a['status']=='completed'}
        artifacts = store.records(tid,'artifact')
        votes = [a for a in artifacts if a['type']=='vote' and a['author'] in workers]
        finals = [a for a in artifacts if a['type']=='decision' and a['content']=={'value':optimum(17)}]
        if len(finals)!=1 or set(finals[0]['evidence'])!={a['id'] for a in votes}:
            raise ValueError('Expected a synthesis citing the original votes')
        failed = [a for a in votes if type(a['content']['value']) is int and a['content']['value']!=optimum(17)]
        if len(failed)!=1:
            raise ValueError('Expected exactly one numeric, suboptimal vote')
        return failed[0], finals[0]


def witness(indices):
    if not isinstance(indices,list) or any(type(i) is not int or not 0<=i<len(ITEMS) for i in indices):
        return False
    return (len(set(indices))==len(indices) and sum(ITEMS[i][0] for i in indices)<=17
            and sum(ITEMS[i][1] for i in indices)==optimum(17))


async def run(args):
    failed, final = inspect_votes(args.run)
    session = Session(args)
    prompt = context(f"A worker claimed maximum value {failed['content']['value']} for {ITEMS} "
                     "(weight,value) pairs with capacity 17 and each item available once. "
                     "Investigate the failed claim. Publish one finding with the list of zero-based indices "
                     "of an optimal feasible subset as JSON content.")
    decision = await session.call(prompt,'bounded_correction')
    candidate = decision.arguments.get('content') if decision and decision.action=='publish_artifact' else None
    if isinstance(candidate,str):
        try:
            candidate=json.loads(candidate)
        except ValueError:
            candidate=None
    report=dict(original_vote=failed['id'], accepted_final=final['id'], indices=candidate,
                corrected=witness(candidate), cost=session.spent)
    (args.output/'assessment.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--max-cost',required=True,type=float)
    p.set_defaults(probe='packing-correction',model='gpt-5.4',reasoning_effort='medium',input_price=2.5,
                   output_price=15,env_file=None,request_timeout=90)
    print(asyncio.run(run(p.parse_args())))
