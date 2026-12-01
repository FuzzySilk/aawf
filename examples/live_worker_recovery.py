"""Bounded V9 exploration with actual live workers; default preflight is free."""
import argparse
import asyncio
import hashlib
import json
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path

from aawf import Controller, Decision
from aawf.budgets import BudgetExceeded
from aawf.config import openai_settings
from aawf.providers import OpenAIProvider
from aawf.report import markdown_html
from aawf.store import Store
from aawf.trace import export_trace
from examples import lead_recovery_trial as trial


def make_task(cap):
    base = trial.make_task(cap, simple_recovery=True)
    return replace(base,
        organization=replace(base.organization, max_active_solvers=2, approaches=(
            'Investigate dependency ordering and counterexamples in the proposed schedule.',
            'Investigate shared-resource intervals and deadline feasibility; challenge unsupported claims.')),
        budget=replace(base.budget, max_wall_time=600),
        acceptance_criteria=(
            'All seven jobs satisfy integer starts, dependencies, resource exclusivity and the minute-15 deadline.',
            'Final evidence preserves both completed worker investigation reports and every submitted contribution, including rejected alternatives.',
            'Explain concrete changes, disagreements and remaining limits; distinguish inspection from execution.'),
        objective='''Inspect and repair the fictional deployment schedule in task.context.release_case. All roles use the selected model; no worker findings or outcomes are scripted. The supplied baseline is task input, not a model-generated artifact.
Workers: follow your assigned approach, inspect the public rules, and publish useful evidence. You may message the other worker directly when a concrete finding or question would help; use the host agent IDs and names. Do not wait for agreement or keep exchanging acknowledgments. Each worker must complete with exactly one investigation_report and any own submitted artifacts. Choose the truthful outcome: candidate, partial, negative, inconclusive or blocked. A negative result refutes only the investigated approach. Partial, negative or inconclusive work can be useful; you need not solve the whole task or invent a failure. Candidate reports require your own checked deployment_plan. Use ordinary publication and check_candidate as a worker; follow correction guidance only for a failed own candidate. Account honestly for limits and finish, rather than repeatedly polling peers.
Lead: let workers finish their investigations; inspect their actual reports and evidence. Treat worker assertions as hypotheses, including confident ones. Preserve both reports and all submitted contributions in the final evidence graph, explaining rejection or reuse without presenting rejected claims as true. Use choose_recovery to record reuse_evidence or a bounded lead_followup when appropriate; pause is allowed. Do not manufacture a follow-up if a supported solution already exists. If opening a follow-up, submit_candidate with the actual revised schedule (automatic check), then finish_followup with findings or honest limits. Close it before requesting review. Submit a separate final deployment_plan, request independent verification of that exact artifact, wait for the review, and complete only when all acceptance checks pass. Do not restart or replace workers or alter budgets. This is a small declared-approach experiment, not evidence of spontaneous collaboration.
Rules: jobs are non-preemptive; starts are nonnegative integer minutes. Every predecessor must finish before its dependent starts. Jobs sharing a resource cannot overlap; [start,finish) intervals allow touching endpoints. All jobs must finish by minute 15. Read durations, resources, dependencies and baseline_starts from task.context.release_case. A deployment_plan has exactly {"starts":{"each of seven job IDs":integer},"summary":"changes, evidence use and limits"}. This is planning inspection, not an executed deployment.
Verifier: independently recalculate the exact final schedule and inspect its cited evidence. Publish your own inspection evidence and criterion-by-criterion verdict. Do not trust a previous check or the lead summary as proof. Report evidence you did not inspect and reject unsupported claims.''')


class BoundedProvider:
    """Single-loop, shared API-call allowance; dollar reservations remain host-owned."""
    def __init__(self, selected, limit):
        if type(limit) is not int or not 1 <= limit <= 40:
            raise ValueError('Set an explicit total API-call limit from 1 to 40')
        self.selected, self.limit, self.controller = selected, limit, None
        self.calls = {'lead': 0, 'worker': 0, 'verifier': 0}

    def manifest_routes(self):
        return {role: self.selected for role in self.calls}, self.limit

    @property
    def total(self): return sum(self.calls.values())

    def estimate(self, context, limit):
        if context['agent']['role'] not in self.calls or self.total >= self.limit:
            raise BudgetExceeded('Live-worker trial reached its authorized shared API-call boundary')
        return self.selected.estimate(context, limit)

    async def next(self, context, limit):
        role = context['agent']['role']
        if role not in self.calls or self.total >= self.limit:
            return Decision('report_blocker', {'reason':'Shared API-call boundary reached; preserve work for host assessment.'})
        self.calls[role] += 1
        c = self.controller
        c.emit('LIVE_WORKER_MODEL_REQUESTED', {'role':role}, c.agents[context['agent']['id']])
        return await self.selected.next(context, limit)


def evidence_retained(c, finals):
    seen, pending = set(), [a['id'] for a in finals]
    while pending:
        ref = pending.pop()
        if ref not in seen:
            seen.add(ref); pending.extend(c._artifact(ref)['evidence'])
    attempts = c.exploration.attempts()
    return (len(attempts) == 2 and len({a['agent_id'] for a in attempts}) == 2
            and all(a.get('investigation_accounted') and a['report_id'] in seen
                    and set(a['artifacts']).issubset(seen) for a in attempts))


def accept(c, finals):
    contract=c.candidate_checks.contract
    if (len(finals)!=1 or finals[0]['type']!=contract.deliverable_type or
            contract.checker(finals[0]['type'],finals[0]['content'],contract.inputs)):
        return 'Final deployment_plan must satisfy every release constraint'
    return True if evidence_retained(c, finals) else 'Final evidence must retain both accounted investigations and submitted contributions'


def preflight(profile='baseline'):
    if profile not in ('baseline','complementary','failed-approach'): raise ValueError('Unknown trial profile')
    task = make_task(1)
    if task.context['release_case'] != trial.probe.make_contract().inputs:
        raise ValueError('Candidate contract and task inputs differ')
    checks={**trial.preflight(True), 'profile':profile,'scripted_worker_roles':0, 'live_roles':['lead','worker','verifier'],
            'forced_worker_outcomes':False, 'followup_required_for_acceptance':False,
            'max_active_solvers':task.organization.max_active_solvers, 'api_calls':0}
    if profile=='complementary':
        from examples import complementary_evidence as peer
        checks.update(peer.preflight())
    if profile=='failed-approach':
        from examples import failed_approach
        checks.update(failed_approach.preflight())
    return checks


def assess(c, result, router):
    events = c.store.events(c.id)
    finals = [c._artifact(ref) for ref in result.evidence] if result.status == 'completed' else []
    charges = sum((Decimal(str(e['payload']['cost'] if e['event_type']=='MODEL_COMPLETED' else e['tool_cost']))
                   for e in events if e['event_type'] in ('MODEL_COMPLETED','MODEL_FAILED')), Decimal(0))
    attempts = c.exploration.attempts(); workers = {a.id for a in c.agents.values() if a.role=='worker'}
    records = c.lead_recovery.records()
    return {'framework_status':result.status,
        'final_accepted':result.status=='completed' and result.verified and accept(c, finals) is True,
        'independent_review_passed':result.verified, 'worker_evidence_retained':evidence_retained(c,finals),
        'worker_outcomes':[{'worker_id':a['agent_id'],'outcome':a['outcome'],'report_id':a['report_id']} for a in attempts],
        'all_workers_accounted':len(attempts)==len(workers)==2,
        'recovery_choices':[a['content']['choice'] for a in records if a['type']=='recovery_decision'],
        'closed_followup_outcomes':[a['content']['outcome'] for a in records if a['type']=='recovery_result'],
        'worker_peer_messages':sum(e['event_type']=='MESSAGE_SENT' and e['payload']['record']['from'] in workers
            and e['payload']['record']['to'] in workers for e in events),
        'model_requests_by_role':router.calls, 'model_calls':router.total, 'call_cap':router.limit,
        'accounted_cost_usd':result.cost['external_cost'],'tokens':result.cost['total_tokens'],
        'uncertain_calls':result.cost['uncertain_calls'],'budget_overrun':result.cost['budget_overrun'],
        'audit_intact':c.store.verify_integrity(), 'cost_reconciled':charges==Decimal(str(result.cost['external_cost'])),
        'manual_semantic_assessment':'pending',
        'limitations':'One small shared-input experiment with declared approaches. Retention and message counts do not establish useful influence or causality. Success without a follow-up does not validate recovery; inspect outcomes separately.'}


async def run(args, provider=None):
    profile=getattr(args,'profile','baseline')
    controls = preflight(profile)
    if not args.live:
        print(json.dumps(controls),flush=True); return controls
    ceiling = 2 if profile == 'failed-approach' else 1
    if args.max_cost is None or not 0 < args.max_cost <= ceiling:
        raise ValueError(f'Authorize a positive total cost cap up to ${ceiling}')
    router = BoundedProvider(None, args.max_live_calls)
    directory = args.output.absolute()
    if directory.exists(): raise ValueError('Use a fresh output directory; no automatic overwrite or rerun')
    settings = openai_settings(args) if provider is None else None
    if settings is not None: settings.setdefault('timeout', 30)
    if settings: await asyncio.to_thread(trial.schedule.connection_preflight)
    router.selected = provider if provider is not None else OpenAIProvider(**settings)
    task, contract = make_task(args.max_cost), trial.probe.make_contract()
    if profile=='complementary':
        from examples import complementary_evidence as peer
        contract=peer.contract(contract); task=peer.task(task,contract)
    if profile=='failed-approach':
        from examples import failed_approach
        contract=failed_approach.contract(contract); task=failed_approach.task(task,contract)
        task=replace(task, context={**task.context, 'recovery_finalization': {'version': 1}},
            objective=task.objective + '\nLead: When changing course because a worker disproved a restriction, '
            'name that worker as the source of the follow-up. Cite any supporting partial findings too. '
            'Choose the source from the actual findings. A complete solution may still be reused.')
    directory.mkdir(parents=True, exist_ok=False)
    trial.schedule.write(directory/'experiment.json', {'version':1,'kind':'live_worker_recovery','profile':profile,'task':asdict(task),
        'contract':contract.descriptor(),'provider_kind':'live_openai' if settings else 'scripted_test',
        'model':{k:v for k,v in (settings or {}).items() if k!='api_key'},'preflight':controls,
        'max_live_calls':router.limit,'automatic_rerun':False,'automatic_budget_increase':False,
        'runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
    store=Store(directory/'trace.sqlite')
    c=Controller(task,router,store,candidate_contract=contract,acceptance=lambda task, finals: accept(c,finals))
    if profile=='complementary':
        c.action_observer=lambda agent,action,arguments,result: peer.record_reads(c,agent,action,arguments,result)
    router.controller=c; job=None
    try:
        job=asyncio.create_task(c.run())
        while not job.done():
            await asyncio.wait({job},timeout=15)
            if c.root_id: print(json.dumps({'usage':c.ledger.totals(c.root_id),'calls':router.calls}),flush=True)
        result=job.result(); outcome=assess(c,result,router)
        if profile=='complementary': outcome.update(peer.assess(c,result))
        if profile=='failed-approach': outcome.update(failed_approach.assess(c,result,live_provider=settings is not None))
        trial.schedule.write(directory/'result.json',result.to_dict()); trial.schedule.write(directory/'assessment.json',outcome)
        md='# Live-worker recovery trial\n\n'+'\n\n'.join(f'**{k.replace("_"," ")}:** {v}' for k,v in outcome.items())+'\n'
        (directory/'assessment.md').write_text(md,encoding='utf-8')
        (directory/'assessment.html').write_text('<!doctype html><meta charset=utf-8>'+markdown_html(md),encoding='utf-8')
        print(json.dumps(outcome),flush=True); return outcome
    finally:
        try:
            if job is not None and not job.done(): job.cancel(); await asyncio.gather(job,return_exceptions=True)
            for runner in c.runners.values():
                if not runner.done(): runner.cancel()
            await asyncio.gather(*c.runners.values(),return_exceptions=True)
            if c.root_id: trial.schedule.write(directory/'usage.json',c.ledger.totals(c.root_id))
            if store.events(c.id): export_trace(store,c.id,directory/'trace.html')
        finally: store.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true'); parser.add_argument('--max-cost',type=float)
    parser.add_argument('--profile',choices=('baseline','complementary','failed-approach'),default='baseline')
    parser.add_argument('--max-live-calls',type=int,help='Required for live execution; shared across all roles, at most 40')
    parser.add_argument('--output',type=Path,default=Path('runs/live_worker_recovery'))
    parser.add_argument('--env-file',type=Path); parser.add_argument('--model')
    parser.add_argument('--input-price',type=float); parser.add_argument('--output-price',type=float)
    parser.add_argument('--reasoning-effort')
    parser.add_argument('--request-timeout',type=float)
    asyncio.run(run(parser.parse_args()))
