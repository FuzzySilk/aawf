"""Replay saved independent solver decisions through actual AAWF admission and completion."""
import argparse
import asyncio
import json
from pathlib import Path

from aawf import Budget, Controller, Decision, Features, Task, Usage
from aawf.store import Store
from examples.swarm_decisions import optimum, recruit


class RecordedDecisions:
    def __init__(self, row):
        self.row = row
        self.final = None

    def estimate(self, context, limit):
        return Usage()

    async def next(self, context, limit):
        actor = context['agent']
        last = context['last_result']
        if actor['role'] == 'worker':
            if isinstance(last, dict) and last.get('type') == 'vote':
                return Decision('complete_agent', dict(summary='Submitted the recorded investigation.',
                                                       artifacts=[last['id']]))
            index = int(actor['objective'].split()[-1]) - 1
            return Decision('publish_artifact', dict(type='vote', title=actor['objective'],
                                                    content={'value':self.row['proposals'][index]}))
        workers = [a for a in context['agents'] if a['role'] == 'worker']
        if any(a['status'] != 'completed' for a in workers):
            return Decision('wait', dict(agent_ids=[a['id'] for a in workers if a['status'] != 'completed']))
        if workers and (not isinstance(last, dict) or 'artifacts' not in last) and not self.final:
            if not (isinstance(last, dict) and last.get('type') == 'decision'):
                return Decision('read_workspace', dict(artifact_types=['vote']))
        votes = [a['content']['value'] for a in last.get('artifacts', []) if isinstance(a, dict)] if isinstance(last, dict) else []
        if (self.row['recruitment'] != 'fixed' and not self.final and len(votes) == len(workers)
                and recruit(votes, self.row['maximum_solvers'])):
            meta = dict(reason_for_spawn='Collect one additional independent attempt', success_condition='Return a vote',
                        dependency='Public fixture', existing_agent_overlap='Independent validation', independence=1,
                        expected_information_gain=1, task_size=1, uncertainty=1, coordination_cost=.1, execution_cost=.1)
            return Decision('spawn_agent', dict(objective=f'Independent attempt {len(workers)+1}', metadata=meta,
                            context_mode='fresh', duplication_mode='independent_validation'))
        if isinstance(last, dict) and last.get('type') == 'decision':
            self.final = last['id']
        if self.final:
            if isinstance(last, dict) and 'error' in last:
                return Decision('report_blocker', dict(reason='The host rejected the recorded final decision.'))
            return Decision('complete_agent', dict(summary='Delivered recorded synthesis.', artifacts=[self.final]))
        if self.row['final'] is None:
            return Decision('report_blocker', dict(reason='The recorded synthesis did not return a usable answer.'))
        return Decision('publish_artifact', dict(type='decision', title='Recorded synthesis',
                        content=self.row['final'], evidence=[a['id'] for a in last['artifacts']]))


async def replay(row, output):
    if row['policy'] != 'isolated':
        raise ValueError('Membership replay expects independent initial attempts')
    fixed = row['recruitment'] == 'fixed'
    limit = row['maximum_solvers']
    task = Task('Replay independent packing decisions', budget=Budget(max_agents=1+limit, max_external_cost=0),
                features=Features(mode='fixed' if fixed else 'adaptive', verification=False, peer_messaging=False),
                require_verification=False, fixed_subtasks=tuple(f'Independent attempt {n+1}' for n in range(limit)) if fixed else ())
    store = Store(output)
    try:
        c = Controller(task, RecordedDecisions(row), store,
                       acceptance=lambda task, artifacts: len(artifacts)==1 and artifacts[0]['content']==optimum(row['capacity']))
        result = await c.run()
        workers = [a for a in c.agents.values() if a.role=='worker']
        return dict(status=result.status, worker_count=len(workers), completed_workers=sum(a.status=='completed' for a in workers),
                    audit_intact=store.verify_integrity(), accounted_cost=result.cost['external_cost'])
    finally:
        store.close()


async def main(args):
    rows = json.loads((args.run/'assessment.json').read_text(encoding='utf-8'))['rows']
    args.output.mkdir(parents=True, exist_ok=False)
    for index, row in enumerate(rows):
        result = await replay(row, args.output/f'trial_{index}.sqlite')
        print(index, result, flush=True)
        if not (result['worker_count'] == result['completed_workers'] == row['realized_solvers']
                and result['audit_intact'] and (result['status']=='completed') == row['accepted']):
            raise ValueError('Replay does not match the recorded trial')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('run', type=Path)
    p.add_argument('--output', required=True, type=Path)
    asyncio.run(main(p.parse_args()))
