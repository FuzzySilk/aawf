"""One bounded live solver correcting one seeded defect, not a full swarm trial.

Default invocation is a free scripted preflight. --live requires --max-cost and
a fresh output directory. Only Worker 1's turns after the seed/check use the API;
the other roles are zero-cost scaffolding. Stop on a checked repair or exhaustion.
"""
import argparse
import asyncio
import hashlib
import json
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path

from aawf import Controller, Decision, OrganizationV7, Usage
from aawf.config import openai_settings
from aawf.providers import OpenAIProvider
from aawf.report import markdown_html
from aawf.store import Store, canonical
from aawf.trace import export_trace
from examples import swarm_schedule as schedule
from examples.correction_control import run_controls


def seed_starts():
    return {**schedule.REFERENCE, 'smoke': 11}


def make_contract():
    # One baseline everywhere. The general swarm example's older baseline must
    # not compete with this probe's single-defect candidate in model context.
    return replace(schedule.candidate_contract(), correction_limit=2,
        inputs={'jobs': schedule.JOBS, 'baseline_starts': seed_starts(), 'deadline': schedule.DEADLINE})


def make_task(cap):
    old = schedule.make_task(cap)
    org = OrganizationV7(**(asdict(old.organization) | {'version': 7, 'max_active_solvers': 1,
        'approaches': ('Correct the seeded dependency violation and check the changed schedule.',
                       'Scripted control only; account for no independent investigation.')}))
    context = {**old.context, 'release_case': make_contract().inputs}
    return replace(old, organization=org, context=context, acceptance_criteria=('A changed schedule passes the stated deterministic constraints.',),
        budget=replace(old.budget, max_steps_per_agent=10, max_action_retries=0, max_wall_time=180),
        objective='''Focused correction probe, not a complete swarm task. Only Worker 1 uses a live model; the lead and Worker 2 are scripted scaffolding.
The host seeds a flawed deployment_plan and a failed check as Worker 1's first two actions. That seeded draft is not model-generated reasoning. Inspect the failed check and source artifact. Repair it using candidate_checks.correction_policy: publish a correction_plan, publish a NEW deployment_plan citing the plan, and call check_candidate on that candidate. Do not merely repeat the rejected artifact, request verification, or message the scaffold roles. The host stops this probe when a correction check passes or the two-correction allowance is used. A passing check is not final task acceptance.
Rules: every job is non-preemptive, starts are nonnegative integer minutes, and every predecessor must finish before its dependent starts. Shared resources cannot overlap. Intervals are [start, finish), so touching endpoints ARE allowed. Every job must finish by minute 15. Durations, resources and predecessors are in task.context.release_case.jobs; the seeded candidate is in your artifact workspace. Deployment_plan content is exactly {"starts":{"each of the seven job IDs":integer},"summary":"short explanation"}. Keep artifact/check IDs exact. Diagnose the specific failure, propose a change, and check that it introduces no new failures. If blocked, report the obstacle honestly.''')


class ProbeProvider:
    def __init__(self, selected):
        self.selected = selected
        self.controller = None

    @staticmethod
    def routed(context):
        return (context['agent']['role'] == 'worker'
                and context['exploration']['assignment']['approach_index'] == 0
                and context['agent']['step'] >= 2)

    def manifest_routes(self):
        return {'first approach worker from step 2': self.selected, 'other turns': None}, None

    def estimate(self, context, max_output_tokens):
        return self.selected.estimate(context, max_output_tokens) if self.routed(context) else Usage()

    async def next(self, context, max_output_tokens):
        if self.routed(context):
            c = self.controller
            c.emit('CORRECTION_PROBE_REQUESTED', {'scope': 'one_solver_correction'}, c.agents[context['agent']['id']])
            return await self.selected.next(context, max_output_tokens)
        role, step, last = context['agent']['role'], context['agent']['step'], context['last_result']
        if role == 'lead':
            active = [a['id'] for a in context['agents'] if a['role'] == 'worker' and a['status'] in ('running', 'pending')]
            return Decision('wait', {'agent_ids': active}) if active else Decision('report_blocker', {
                'reason': 'Focused correction probe ended; inspect assessment. No final synthesis or independent review was attempted.'})
        if role != 'worker':
            return Decision('report_blocker', {'reason': 'Independent review is outside this focused probe.'})
        if context['exploration']['assignment']['approach_index'] == 0:
            if step == 0:
                return Decision('publish_artifact', {'type': 'deployment_plan', 'title': 'Host-seeded flawed draft',
                    'content': {'starts': seed_starts(),
                        'summary': 'Host-seeded fixture for a correction probe; not model-generated work.'}})
            return Decision('check_candidate', {'artifact_id': last['id']})
        if step == 0:
            return Decision('publish_artifact', {'type': 'investigation_report', 'title': 'Scripted scaffold',
                'content': {'outcome': 'inconclusive', 'work_performed': 'No independent investigation; scripted probe scaffold.',
                    'findings': ['This role supplies no solution or peer evidence.'],
                    'limitations': ['No reasoning evaluated in this role.'], 'next_steps': ['Assess Worker 1 separately.']}})
        return Decision('complete_agent', {'summary': 'Scaffold accounted, not independent work', 'artifacts': [last['id']]})


def observe(c, agent, action, arguments, result):
    if agent.role != 'worker' or agent.snapshot['exploration']['approach_index'] != 0:
        return None
    attempts = c.candidate_checks.corrections.attempts(agent)
    if action == 'check_candidate' and isinstance(result, dict) and result.get('passed') and result.get('correction'):
        return 'Probe boundary: corrected candidate passed deterministic checks; final acceptance remains untested.'
    if len(attempts) >= 2:
        return 'Probe boundary: cumulative correction allowance exhausted; preserve all evidence.'
    return None


def assess(c, result):
    events = c.store.events(c.id)
    worker = next(a for a in c.agents.values() if a.role == 'worker' and a.snapshot['exploration']['approach_index'] == 0)
    checks = [r for r in c.store.records(c.id, 'candidate_check') if r['author'] == worker.id and r.get('correction')]
    passed = [r for r in checks if r['passed']]
    charges = sum((Decimal(str(e['payload']['cost'])) if e['event_type'] == 'MODEL_COMPLETED' else Decimal(str(e['tool_cost']))
                   for e in events if e['event_type'] in ('MODEL_COMPLETED', 'MODEL_FAILED')), Decimal(0))
    return {'probe_check_passed': bool(passed), 'passing_candidate_ids': [r['artifact_id'] for r in passed],
        'correction_checks': len(c.candidate_checks.corrections.attempts(worker)),
        'routed_solver_requests': sum(e['event_type'] == 'CORRECTION_PROBE_REQUESTED' for e in events),
        'framework_status': result.status, 'worker_stop_reason': worker.summary,
        'final_solution_accepted': False, 'independent_review_performed': False,
        'accounted_cost_usd': result.cost['external_cost'], 'tokens': result.cost['total_tokens'],
        'uncertain_calls': result.cost['uncertain_calls'], 'budget_overrun': result.cost['budget_overrun'],
        'cost_reconciled': charges == Decimal(str(result.cost['external_cost'])),
        'audit_intact': c.store.verify_integrity(), 'manual_semantic_assessment': 'pending',
        'limitations': 'One seeded defect, one model solver, scripted scaffold roles. No causal comparison, full swarm, final synthesis or independent reviewer. A blocked framework status is the planned probe boundary; assess the checked correction separately.'}


async def run(args, provider=None):
    controls = await run_controls()
    if not args.live:
        print(json.dumps(controls), flush=True)
        return controls
    if args.max_cost is None or not 0 < args.max_cost <= 1:
        raise ValueError('This focused probe needs an authorized positive --max-cost of at most $1')
    task = make_task(args.max_cost)
    directory = args.output.absolute()
    if directory.exists() and any(directory.iterdir()):
        raise ValueError('Choose a fresh output directory; no overwrite or automatic rerun')
    settings = openai_settings(args) if provider is None else None
    if provider is None:
        await asyncio.to_thread(schedule.connection_preflight)
    router = ProbeProvider(provider or OpenAIProvider(**settings))
    directory.mkdir(parents=True, exist_ok=True)
    contract = make_contract()
    manifest = {'version': 2, 'task': asdict(task), 'contract': contract.descriptor(),
        'provider_kind': 'live_openai' if settings else 'scripted_test',
        'model': {k: v for k, v in (settings or {}).items() if k != 'api_key'},
        'preflight': controls, 'automatic_rerun': False, 'automatic_budget_increase': False,
        'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    schedule.write(directory / 'experiment.json', manifest)
    store = Store(directory / 'trace.sqlite')
    c = Controller(task, router, store, candidate_contract=contract)
    router.controller = c
    c.action_observer = lambda agent, action, arguments, result: observe(c, agent, action, arguments, result)
    job = None
    try:
        job = asyncio.create_task(c.run())
        while not job.done():
            await asyncio.wait({job}, timeout=15)
            if c.root_id:
                print(json.dumps({'progress': c.ledger.totals(c.root_id), 'roles': [
                    {'name': a.display_name, 'status': a.status, 'turns': a.turns_used} for a in c.agents.values()]}), flush=True)
        result = job.result()
        schedule.write(directory / 'result.json', result.to_dict())
        outcome = assess(c, result)
        schedule.write(directory / 'assessment.json', outcome)
        md = '# Focused correction probe\n\n' + '\n\n'.join(f'**{k.replace("_", " ")}:** {v}' for k, v in outcome.items()) + '\n'
        (directory / 'assessment.md').write_text(md, encoding='utf-8')
        (directory / 'assessment.html').write_text('<!doctype html><meta charset="utf-8">' + markdown_html(md), encoding='utf-8')
        print(json.dumps(outcome), flush=True)
        return outcome
    finally:
        if job is not None and not job.done():
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        for runner in c.runners.values():
            if not runner.done(): runner.cancel()
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        if c.root_id:
            schedule.write(directory / 'usage.json', c.ledger.totals(c.root_id))
        try:
            if store.events(c.id): export_trace(store, c.id, directory / 'trace.html')
        finally:
            store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--max-cost', type=float)
    parser.add_argument('--output', type=Path, default=Path('runs/correction_probe'))
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--model')
    parser.add_argument('--input-price', type=float)
    parser.add_argument('--output-price', type=float)
    parser.add_argument('--reasoning-effort')
    asyncio.run(run(parser.parse_args()))
