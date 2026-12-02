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
from aawf.trace import export_trace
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
    if (row['capacity']!=17 or any(type(v) is not int for v in row['proposals'])
            or [e['result'] for e in ledger if e['event']=='completed_condition'].count(row)!=1):
        raise ValueError('Assessment differs from the settled decision ledger')
    prefix = f"recruitment/{row['repeat']-1}/{row['maximum_solvers']}/{row['policy']}/True/"
    settled = [e for e in ledger if e['event']=='charged' and e['condition'].startswith(prefix)]
    charges = {e['condition']:e['usage']['cost'] for e in settled}
    if (len(charges)!=len(settled) or len(charges)!=len(row['calls']) or
            any(abs(charges.get(prefix+f"{c['role']}/{i}",-1)-c['cost'])>1e-8 for i,c in enumerate(row['calls']))):
        raise ValueError('Original role charges are missing, duplicated or inconsistent')
    return row, charges


def report_saved(run, checkpoint, destination):
    row,charges=source_row(run)
    with closing(Store.readonly(checkpoint)) as original, closing(Store.readonly(destination/'trace.sqlite')) as saved:
        prefix=original.events()
        events=saved.events()
        if not prefix or not original.verify_integrity() or not saved.verify_integrity() or events[:len(prefix)]!=prefix:
            raise ValueError('Continuation does not extend the supplied checkpoint')
        tid=prefix[0]['task_id']
        if events[-1]['event_type']!='CHECKPOINT_SAVED' or events[-1]['task_id']!=tid:
            raise ValueError('Continuation has no settled final checkpoint')
        before,after=load_checkpoint(original,tid),events[-1]['payload']['record']
        workers=[a['id'] for a in original.records(tid,'agent') if a['role']=='worker']
        root=before['root_id']
        tail=events[len(prefix):]
        if (not tail or set(before['accounts'])!=set(after['accounts']) or
                any(e['agent_id'] in workers for e in tail) or any(
                    before['accounts'][w][key]!=after['accounts'][w][key]
                    for w in workers for key in ('cost','tokens','reserved_cost','reserved_tokens'))):
            raise ValueError('Worker activity, membership or accounting changed')
        lead_cost=after['accounts'][root]['cost']-before['accounts'][root]['cost']
        finals=[a['content'] for a in saved.records(tid,'artifact') if a['type']=='decision']
        worker_cost=sum(cost for tag,cost in charges.items() if '/solver/' in tag)
        candidates=', '.join(map(str,finals)) or 'none'
        answers=' and '.join(map(str,row['proposals']))
        lines=['# Saved packing recovery','',f"The continuation **{after['status']}**. The lead published {candidates}. "
               f"The independent grader computed a maximum of {optimum(row['capacity'])}.",'',
               f"The original paid trial recorded worker answers of {answers}. The controller replay "
               f"preserved {len(workers)} completed workers. The continuation extends that replay's exact audit prefix.",
               '',f'- Original worker charges: USD {worker_cost:.7f}.',
               '- Additional worker calls, tokens and charges: zero.',
               f'- Additional lead charge: USD {lead_cost:.7f}.',
               f'- Original condition plus continuation: USD {sum(charges.values())+lead_cost:.7f}.',
               '', 'The original synthesis charge is included. Scripted controller routing uses no API credit.']
        (destination/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
        export_trace(saved,tid,destination/'trace.html')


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
        cost_delta = sum(controller.ledger.accounts[w].cost-state['accounts'][w]['cost'] for w in worker_ids)
        token_delta = sum(controller.ledger.accounts[w].tokens-state['accounts'][w]['tokens'] for w in worker_ids)
        if (worker_events or workers!=[a for a in after if a['role']=='worker'] or
                cost_delta or token_delta
                or not store.verify_integrity()):
            raise RuntimeError('Worker history, roster, accounting or audit changed during continuation')
        report = dict(status=result.status, same_task=result.task_id==task_id, prior_charges=charges,
                      worker_events=len(worker_events), additional_worker_cost=cost_delta, additional_worker_tokens=token_delta,
                      lead_cost=result.cost['external_cost'],
                      final=[a['content'] for a in store.records(task_id,'artifact') if a['type']=='decision'],
                      cumulative_condition_cost=sum(charges.values())+result.cost['external_cost'])
        (destination/'assessment.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path)
    p.add_argument('checkpoint',type=Path)
    p.add_argument('--max-cost',type=float)
    p.add_argument('--report-only',action='store_true',help='Verify and render saved evidence without calling a model')
    p.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    args=p.parse_args()
    destination=args.run/'lead-continuation'
    if args.report_only:
        report_saved(args.run,args.checkpoint,destination)
        raise SystemExit(0)
    if args.max_cost is None or not 0<args.max_cost<=2:
        p.error('Choose a positive continuation cap up to $2')
    report=asyncio.run(recover(args.run,args.checkpoint,destination,OpenAIProvider(**openai_settings(args)),args.max_cost))
    report_saved(args.run,args.checkpoint,destination)
    print(json.dumps(report))
    raise SystemExit(report['status']!='completed')
