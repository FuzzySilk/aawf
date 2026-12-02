"""One lead-only synthesis continuation from a saved packing trial and its controller replay."""
import argparse
import asyncio
import json
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from aawf import Controller, Decision, Usage
from aawf.config import openai_settings
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.providers import OpenAIProvider
from aawf.store import Store
from examples.research_decisions import context
from examples.swarm_decisions import ITEMS, integer_answer, optimum


class LeadOnly:
    def __init__(self, provider, capacity):
        self.provider, self.capacity = provider, capacity
        self.called = False

    def prompt(self, ctx):
        if ctx['agent']['role'] != 'lead':
            raise ValueError('Only the saved lead may resume')
        last = ctx['last_result']
        if self.called or not isinstance(last, dict) or not last.get('artifacts'):
            return None
        votes = [a['content']['value'] for a in last['artifacts'] if a['type']=='vote']
        return context(f'Each (weight,value) item {ITEMS} can be taken once. Capacity {self.capacity}. '
                       f'Completed workers proposed {votes}. Check their answers. Publish the maximum value '
                       'as one finding with an integer as content.')

    def estimate(self, ctx, limit):
        prompt = self.prompt(ctx)
        return self.provider.estimate(prompt, limit) if prompt else Usage()

    async def next(self, ctx, limit):
        prompt = self.prompt(ctx)
        last = ctx['last_result']
        if prompt:
            self.called = True
            answer = await self.provider.next(prompt, limit)
            value = integer_answer(answer.arguments.get('content')) if answer.action=='publish_artifact' else None
            if value is None:
                return Decision('report_blocker', {'reason':'No usable synthesis answer.'}, answer.usage)
            return Decision('publish_artifact', dict(type='decision', title='Recovered synthesis',
                            content=value, evidence=[a['id'] for a in last['artifacts']]), answer.usage)
        if isinstance(last, dict) and last.get('type')=='decision':
            return Decision('complete_agent', dict(summary='Delivered recovered answer.', artifacts=[last['id']]))
        if self.called:
            return Decision('report_blocker', {'reason':'The saved synthesis could not be accepted.'})
        return Decision('read_workspace', {'artifact_types':['vote']})


def source_row(directory):
    assessment = json.loads((directory/'assessment.json').read_text(encoding='utf-8'))
    ledger = [json.loads(line) for line in (directory/'decisions.jsonl').read_text(encoding='utf-8').splitlines()]
    matches = [r for r in assessment['rows'] if r['recruitment']=='bounded majority' and r['final'] is None]
    if assessment['fixture']!='packing_v1' or len(matches)!=1:
        raise ValueError('Expected one unfinished adaptive packing synthesis')
    row = matches[0]
    if [e['result'] for e in ledger if e['event']=='completed_condition'].count(row)!=1:
        raise ValueError('Assessment differs from the settled decision ledger')
    prefix = f"recruitment/{row['repeat']-1}/{row['maximum_solvers']}/{row['policy']}/True/"
    settled = [e for e in ledger if e['event']=='charged' and e['condition'].startswith(prefix)]
    charges = {e['condition']:e['usage']['cost'] for e in settled}
    if (len(charges)!=len(settled) or len(charges)!=len(row['calls']) or
            any(abs(charges.get(prefix+f"{c['role']}/{i}",-1)-c['cost'])>1e-8 for i,c in enumerate(row['calls']))):
        raise ValueError('Original role charges are missing, duplicated or inconsistent')
    return row, charges


async def recover(run, checkpoint, destination, provider, cap):
    row, charges = source_row(run)
    with closing(Store.readonly(checkpoint)) as original:
        if not original.verify_integrity() or len({e['task_id'] for e in original.events()})!=1:
            raise ValueError('Expected one intact controller replay')
        task_id = original.events()[0]['task_id']
        state = load_checkpoint(original, task_id)
        workers = [a for a in original.records(task_id,'agent') if a['role']=='worker']
        votes = original.records(task_id,'artifact')
        if (state['status']!='blocked' or len(workers)!=len(row['proposals']) or
                any(a['status']!='completed' for a in workers) or
                {a['author'] for a in votes}!={w['id'] for w in workers} or
                any(a['type']!='vote' for a in votes) or [a['content']['value'] for a in votes]!=row['proposals']):
            raise ValueError('Checkpoint does not match the completed worker submissions')
        destination.mkdir(exist_ok=False)
        store = Store(destination/'trace.sqlite')
        try:
            original.db.backup(store.db)
        except BaseException:
            store.close()
            raise
    with closing(store):
        task = task_from_dict(state['task'])
        budget = replace(task.budget, max_external_cost=cap, max_output_tokens=2048, max_action_retries=0)
        lead = LeadOnly(provider,row['capacity'])
        controller = Controller(task, lead, store, acceptance=lambda task, arts:
                                len(arts)==1 and arts[0]['type']=='decision' and arts[0]['content']==optimum(row['capacity']))
        offset = len(store.events())
        restore_controller(controller,state,budget,note='Read completed votes and synthesize once.')
        result = await controller.run()
        worker_ids = {a['id'] for a in workers}
        worker_events = [e for e in store.events()[offset:] if e['agent_id'] in worker_ids]
        after = store.records(task_id,'agent')
        if (worker_events or workers!=[a for a in after if a['role']=='worker'] or
                any(controller.ledger.accounts[w].cost!=state['accounts'][w]['cost'] for w in worker_ids)
                or not store.verify_integrity()):
            raise RuntimeError('Worker history, roster, accounting or audit changed during continuation')
        report = dict(status=result.status, same_task=result.task_id==task_id, prior_charges=charges,
                      worker_events=len(worker_events), additional_worker_cost=0, lead_cost=result.cost['external_cost'],
                      final=[a['content'] for a in store.records(task_id,'artifact') if a['type']=='decision'],
                      cumulative_condition_cost=sum(charges.values())+result.cost['external_cost'])
        (destination/'assessment.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path)
    p.add_argument('checkpoint',type=Path)
    p.add_argument('--max-cost',required=True,type=float)
    p.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    args=p.parse_args()
    if not 0<args.max_cost<=2:
        p.error('Choose a positive continuation cap up to $2')
    report=asyncio.run(recover(args.run,args.checkpoint,args.run/'lead-continuation',OpenAIProvider(**openai_settings(args)),args.max_cost))
    print(json.dumps(report))
    raise SystemExit(report['status']!='completed')
