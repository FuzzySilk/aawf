"""Run the eight-solver packing control through AAWF with bounded concurrent admission."""
import argparse
import asyncio
import json
from pathlib import Path

from aawf import Budget, Controller, Decision, Features, OrganizationV3, Task, Usage
from aawf.config import openai_settings
from aawf.providers import OpenAIProvider
from aawf.store import Store
from examples.research_decisions import context
from examples.swarm_decisions import ITEMS, integer_answer, optimum


class PackingProvider:
    def __init__(self, live=None):
        self.live = live

    def prompt(self, ctx):
        agent, last = ctx['agent'], ctx['last_result']
        if agent['role'] == 'worker' and not (isinstance(last, dict) and last.get('type') == 'vote'):
            role, values = 'solver', []
        elif agent['role'] == 'lead' and isinstance(last, dict) and 'artifacts' in last:
            role, values = 'synthesis', [a['content']['value'] for a in last['artifacts']]
        else:
            return None
        return context(f'Each (weight,value) item {ITEMS} can be taken at most once. Capacity 17. '
                       'Maximize total value. Publish one finding whose content is only the integer maximum. '
                       f'Your job is {role}. Candidate values available to you: {values}. Check them yourself.')

    def estimate(self, ctx, limit):
        prompt = self.prompt(ctx)
        return self.live.estimate(prompt, limit) if self.live and prompt else Usage()

    async def next(self, ctx, limit):
        prompt = self.prompt(ctx)
        worker = ctx['agent']['role'] == 'worker'
        last = ctx['last_result']
        if prompt:
            if self.live:
                reply = await self.live.next(prompt, limit)
                value = integer_answer(reply.arguments.get('content')) if reply.action == 'publish_artifact' else None
                usage = reply.usage
            else:
                value, usage = optimum(17), Usage()
            return Decision('publish_artifact', dict(type='vote' if worker else 'decision', title='Packing result',
                            content={'value':value}, evidence=[] if worker else [a['id'] for a in last['artifacts']]), usage)
        if isinstance(last, dict) and last.get('type') in ('vote','decision'):
            return Decision('complete_agent', dict(summary='Submitted packing result.', artifacts=[last['id']]))
        active = [a['id'] for a in ctx['agents'] if a['role']=='worker' and a['status'] not in ('completed','blocked','failed')]
        if active:
            return Decision('wait', dict(agent_ids=active))
        return Decision('read_workspace', dict(artifact_types=['vote']))


async def run(args):
    args.output.mkdir(parents=True, exist_ok=False)
    org = OrganizationV3(population='fixed', workers=8, worker_slots=8, communication='isolated',
                         verification='disabled', verifier_slots=0, max_active_solvers=2)
    task = Task('Solve the packing fixture independently', fixed_subtasks=tuple(f'Packing solver {i+1}' for i in range(8)),
                budget=Budget(max_agents=9, max_external_cost=args.max_cost, max_output_tokens=1000,
                              max_tokens=500000, max_wall_time=360), context={'artifact_only': True},
                features=Features(mode='fixed', verification=False), require_verification=False, organization=org)
    provider = PackingProvider(OpenAIProvider(**openai_settings(args)) if args.live else None)
    store = Store(args.output/'trace.sqlite')
    try:
        controller = Controller(task, provider, store, acceptance=lambda task, artifacts:
                                len(artifacts)==1 and artifacts[0]['type']=='decision' and artifacts[0]['content']['value']==optimum(17))
        result = await controller.run()
        report = dict(status=result.status, workers=[a.status for a in controller.agents.values() if a.role=='worker'],
                      votes=[a['content']['value'] for a in store.records(controller.id,'artifact') if a['type']=='vote'],
                      integrity=store.verify_integrity(),cost=result.cost)
        (args.output/'assessment.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps(report))
        return report
    finally:
        store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--max-cost', type=float, default=0)
    parser.set_defaults(model='gpt-5.4', reasoning_effort='medium', input_price=2.5, output_price=15,
                        env_file=None, request_timeout=90)
    args = parser.parse_args()
    if args.live and not 0 < args.max_cost <= 2:
        parser.error('Live mode requires an explicit positive cap up to $2')
    report = asyncio.run(run(args))
    raise SystemExit(0 if report['status']=='completed' and report['integrity'] else 1)
