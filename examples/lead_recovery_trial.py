"""Bounded V8 recovery trial: scripted worker fixtures, live lead and verifier.

Default preflight is free. --live needs an authorized cap and fresh directory.
This tests lead recovery and final acceptance, not spontaneous swarm collaboration.
"""
import argparse
import asyncio
import hashlib
import json
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path

from aawf import Controller, Decision, OrganizationV8, OrganizationV9, Usage
from aawf.config import openai_settings
from aawf.providers import OpenAIProvider
from aawf.report import markdown_html
from aawf.store import Store
from aawf.trace import export_trace
from examples import correction_probe as probe
from examples import swarm_schedule as schedule


def make_task(cap, simple_recovery=False):
    base = probe.make_task(cap)
    org = OrganizationV8(**(asdict(base.organization) | {'version': 8,
        'approaches': ('Scripted unsuccessful investigation of the seeded draft.',
                       'Scripted partial observation about legal interval boundaries.')}))
    task = replace(base, organization=org,
        budget=replace(base.budget, max_steps_per_agent=20, max_wall_time=300),
        acceptance_criteria=(
            'All seven jobs satisfy nonnegative integer starts, dependencies, resource exclusivity and the minute-15 deadline.',
            'Final evidence preserves both scripted worker reports and a closed bounded lead follow-up with new evidence.',
            'Explain the concrete schedule change and distinguish planning inspection from an executed deployment.'),
        objective='''Repair the fictional deployment schedule in task.context.release_case and finish with one independently reviewed deployment_plan.
This is a controlled recovery trial: both workers are scripted fixtures, not live investigators. Their reports are evidence to inspect, not certified truths. Only the lead and its independent verifier use the model. Do not claim spontaneous peer collaboration or an actual deployment.
Lead: inspect both worker reports and their source evidence, then use one explicit lead_followup recovery_decision for the unsuccessful investigation. The experiment intentionally asks for this workflow; deciding to pause is permitted but will not demonstrate a completed recovery. Follow lead_recovery's source token and schema. Within at most four follow-up actions, publish a changed candidate and check it; report genuine blockers rather than fabricating success. Close the follow-up with recovery_result and actual new evidence. Then publish a separate final deployment_plan whose evidence includes the recovery result and both worker reports (transitive references are allowed). Obtain independent verification of that exact final artifact and complete with its ID. Do not restart or replace the scripted workers. Records and hypotheses alone are not a solution.
Rules: non-preemptive jobs, nonnegative integer starts, each predecessor must finish before its dependent begins, and no overlap on a shared resource. Intervals are [start, finish); touching endpoints ARE allowed. Every job must finish by minute 15. Jobs and the single seeded baseline are in task.context.release_case. deployment_plan content must be exactly {"starts":{"each of the seven job IDs":integer},"summary":"concrete changes and limits"}. Preserve the task requirements and evidence even when an investigation is unsuccessful.
Verifier: independently recalculate the final schedule using the public jobs and inspect its evidence references. Publish your own inspection evidence and issue the required criterion-by-criterion review. Do not treat prior deterministic checks or the lead's summary as proof. This is schedule inspection, not execution.''')
    if simple_recovery:
        objective = task.objective
        start, end = objective.index('Lead: '), objective.index('\nRules:')
        objective = (objective[:start] + 'Lead: inspect the worker reports and use choose_recovery with choice=lead_followup '
            'for the unsuccessful investigation. Within four follow-up actions, submit_candidate with the actual '
            'revised schedule content_json; the host publishes and checks it. For a failed own candidate include '
            'repair details in the next submit_candidate; do not manually publish or check a correction plan. '
            'Call finish_followup with actual findings and evidence, or honest inconclusive/blocked limits. '
            'Then submit a separate final candidate citing both worker reports and the recovery result, obtain '
            'independent verification of that exact final artifact and complete with its ID. Do not restart workers. '
            'This explicitly requested workflow is a controlled test, not spontaneous recovery.' + objective[end:])
        task = replace(task, objective=objective, organization=OrganizationV9(**(asdict(org) | {'version': 9})))
    return task


def worker_action(context):
    step, last = context['agent']['step'], context['last_result']
    index = context['exploration']['assignment']['approach_index']
    if step == 0:
        return Decision('publish_artifact', {'type': 'deployment_plan' if index == 0 else 'schedule_observation',
            'title': 'Scripted failed draft' if index == 0 else 'Scripted interval observation',
            'content': {'starts': probe.seed_starts(), 'summary': 'Host-seeded unsuccessful candidate; not model work.'}
                if index == 0 else {'observation': 'Under [start,finish) semantics, one job may start exactly when a predecessor finishes.',
                    'limitation': 'No repaired schedule is supplied by this scripted fixture.'}})
    if index == 0 and step == 1:
        return Decision('check_candidate', {'artifact_id': last['id']})
    if step == (2 if index == 0 else 1):
        ref = last['artifact_id'] if index == 0 else last['id']
        return Decision('publish_artifact', {'type': 'investigation_report', 'title': 'Scripted investigation account',
            'content': {'outcome': 'negative' if index == 0 else 'partial',
                'work_performed': 'Scripted fixture: record the failed draft check.' if index == 0 else 'Scripted fixture: retain the public interval rule.',
                'findings': ['The checked seed starts smoke at 11 before index finishes at 12. No corrected candidate is supplied.'] if index == 0 else
                    ['Touching interval endpoints are allowed; this observation does not solve the schedule.'],
                'limitations': ['This scripted branch does not provide a complete solution.'],
                'next_steps': ['Lead should inspect the evidence and perform a bounded follow-up if justified.']}, 'evidence': [ref]})
    return Decision('complete_agent', {'summary': 'Scripted investigation accounted; claims not approved', 'artifacts': [last['id']]})


class TrialProvider:
    def __init__(self, selected, max_live_lead_calls=None):
        self.selected, self.controller = selected, None
        if max_live_lead_calls is not None and (type(max_live_lead_calls) is not int or not 1 <= max_live_lead_calls <= 3):
            raise ValueError('Focused probes allow one to three live lead calls')
        self.max_live_lead_calls, self.live_lead_calls = max_live_lead_calls, 0

    def manifest_routes(self):
        reviewer = self.selected if self.max_live_lead_calls is None else None
        return {'lead after workers finish': self.selected, 'worker and initial lead': None,
                'verifier': reviewer}, self.max_live_lead_calls

    def live_role(self, context):
        if context['agent']['role'] == 'verifier': return self.max_live_lead_calls is None
        if self.max_live_lead_calls is not None and self.live_lead_calls >= self.max_live_lead_calls:
            return False
        return (context['agent']['role'] == 'lead' and all(a['status'] == 'completed'
                for a in context['agents'] if a['role'] == 'worker'))

    def estimate(self, context, limit):
        return self.selected.estimate(context, limit) if self.live_role(context) else Usage()

    async def next(self, context, limit):
        if self.live_role(context):
            c = self.controller
            if context['agent']['role'] == 'lead': self.live_lead_calls += 1
            c.emit('RECOVERY_TRIAL_MODEL_REQUESTED', {'role': context['agent']['role']}, c.agents[context['agent']['id']])
            return await self.selected.next(context, limit)
        if context['agent']['role'] == 'worker': return worker_action(context)
        if self.max_live_lead_calls is not None and (context['agent']['role'] == 'verifier' or self.live_lead_calls >= self.max_live_lead_calls):
            return Decision('report_blocker', {'reason': 'Focused probe boundary: no more live calls or paid verifier calls are authorized.'})
        active = [a['id'] for a in context['agents'] if a['role'] == 'worker' and a['status'] in ('pending','running')]
        return Decision('wait', {'agent_ids': active}) if active else Decision('report_blocker', {'reason': 'Scripted worker fixture failed; no live recovery started.'})


def recovery_evidence(c, finals):
    artifacts = {a['id']: a for a in c.store.records(c.id, 'artifact')}
    seen, pending = set(), [a['id'] for a in finals]
    while pending:
        ref = pending.pop()
        if ref not in seen:
            seen.add(ref); pending.extend(artifacts[ref]['evidence'])
    reports = {a['report_id'] for a in c.exploration.attempts()}
    results = [a for a in artifacts.values() if a['id'] in seen and a['type'] == 'recovery_result'
               and a['author'] == c.root_id and a['content']['outcome'] == 'findings']
    return len(reports) == 2 and reports.issubset(seen) and bool(results) and c.lead_recovery.active() is None


def accept(c, finals):
    valid = schedule.host_acceptance(c.task, finals)
    if valid is not True: return valid
    return True if recovery_evidence(c, finals) else 'Final evidence must retain both worker reports and a closed lead follow-up with findings.'


def preflight(simple_recovery=False):
    checks = schedule.preflight()
    task = make_task(.5, simple_recovery)
    assert task.context['release_case'] == probe.make_contract().inputs
    assert task.organization.version == (9 if simple_recovery else 8) and task.organization.max_followup_actions == 4
    assert schedule.violations(probe.seed_starts()) == [{'rule': 'dependency', 'job': 'smoke', 'related_job': 'index'}]
    return {**checks, 'v8_single_baseline': True, 'scripted_worker_roles': 2, 'recovery_interface_version': task.organization.version}


def assess(c, result):
    events = c.store.events(c.id)
    finals = [c._artifact(ref) for ref in result.evidence] if result.status == 'completed' else []
    charges = sum((Decimal(str(e['payload']['cost'])) if e['event_type'] == 'MODEL_COMPLETED' else Decimal(str(e['tool_cost']))
                   for e in events if e['event_type'] in ('MODEL_COMPLETED', 'MODEL_FAILED')), Decimal(0))
    return {'framework_status': result.status, 'final_accepted': result.status == 'completed' and result.verified and accept(c, finals) is True,
        'independent_review_passed': result.verified, 'recovery_evidence_retained': recovery_evidence(c, finals) if finals else False,
        'decisions': sum(a['type'] == 'recovery_decision' for a in c.lead_recovery.records()),
        'followup_actions': sum(e['event_type'] == 'RECOVERY_ACTION_STARTED' for e in events),
        'model_requests_by_role': {role: sum(e['event_type'] == 'RECOVERY_TRIAL_MODEL_REQUESTED' and e['payload']['role'] == role for e in events)
                                   for role in ('lead', 'verifier')},
        'accounted_cost_usd': result.cost['external_cost'], 'tokens': result.cost['total_tokens'],
        'uncertain_calls': result.cost['uncertain_calls'], 'budget_overrun': result.cost['budget_overrun'],
        'cost_reconciled': charges == Decimal(str(result.cost['external_cost'])), 'audit_intact': c.store.verify_integrity(),
        'manual_semantic_assessment': 'pending',
        'limitations': 'Scripted unsuccessful/partial worker fixtures; only lead and verifier use the selected model. Explicitly requested recovery workflow, not spontaneous swarm collaboration or causal proof of improvement.'}


async def run(args, provider=None):
    controls = preflight(getattr(args, 'simple_recovery', False))
    if not args.live:
        print(json.dumps(controls), flush=True); return controls
    if args.max_cost is None or not 0 < args.max_cost <= 1:
        raise ValueError('Authorize a positive --max-cost up to $1 for this trial')
    directory = args.output.absolute()
    if directory.exists() and any(directory.iterdir()): raise ValueError('Choose a fresh output directory; no automatic overwrite or rerun')
    settings = openai_settings(args) if provider is None else None
    if provider is None: await asyncio.to_thread(schedule.connection_preflight)
    task, contract = make_task(args.max_cost, getattr(args, 'simple_recovery', False)), probe.make_contract()
    router = TrialProvider(provider or OpenAIProvider(**settings), getattr(args, 'max_live_lead_calls', None))
    directory.mkdir(parents=True, exist_ok=True)
    schedule.write(directory / 'experiment.json', {'version': 1, 'task': asdict(task), 'contract': contract.descriptor(),
        'provider_kind': 'live_openai' if settings else 'scripted_test', 'model': {k:v for k,v in (settings or {}).items() if k != 'api_key'},
        'preflight': controls, 'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'automatic_rerun': False, 'automatic_budget_increase': False,
        'max_live_lead_calls': router.max_live_lead_calls,
        'paid_verifier_enabled': router.max_live_lead_calls is None})
    store = Store(directory / 'trace.sqlite')
    c = Controller(task, router, store, candidate_contract=contract, acceptance=lambda task, finals: accept(c, finals))
    router.controller = c
    if router.max_live_lead_calls is not None:
        c.action_observer = lambda agent, action, arguments, result: (
            'Focused probe finished its authorized lead calls; this is not final task acceptance.'
            if agent.role == 'lead' and router.live_lead_calls >= router.max_live_lead_calls else None)
    job = None
    try:
        job = asyncio.create_task(c.run())
        while not job.done():
            await asyncio.wait({job}, timeout=15)
            if c.root_id: print(json.dumps({'progress': c.ledger.totals(c.root_id), 'agents': [
                {'name': a.display_name, 'status': a.status, 'turns': a.turns_used} for a in c.agents.values()]}), flush=True)
        result = job.result(); outcome = assess(c, result)
        if router.max_live_lead_calls is not None:
            outcome['focused_probe'] = {'lead_call_limit': router.max_live_lead_calls,
                'lead_calls': router.live_lead_calls,
                'passing_lead_candidates': sum(r['author'] == c.root_id and r['passed'] for r in c.store.records(c.id, 'candidate_check')),
                'closed_followups_with_findings': sum(a['type'] == 'recovery_result' and a['content']['outcome'] == 'findings' for a in c.lead_recovery.records()),
                'final_acceptance_tested': False}
        schedule.write(directory / 'result.json', result.to_dict()); schedule.write(directory / 'assessment.json', outcome)
        md = '# Lead recovery trial\n\n' + '\n\n'.join(f'**{k.replace("_", " ")}:** {v}' for k,v in outcome.items()) + '\n'
        (directory / 'assessment.md').write_text(md, encoding='utf-8')
        (directory / 'assessment.html').write_text('<!doctype html><meta charset=utf-8>'+markdown_html(md), encoding='utf-8')
        print(json.dumps(outcome), flush=True); return outcome
    finally:
        if job is not None and not job.done():
            job.cancel(); await asyncio.gather(job, return_exceptions=True)
        for runner in c.runners.values():
            if not runner.done(): runner.cancel()
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        if c.root_id: schedule.write(directory / 'usage.json', c.ledger.totals(c.root_id))
        try:
            if store.events(c.id): export_trace(store, c.id, directory / 'trace.html')
        finally: store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true'); parser.add_argument('--max-cost', type=float)
    parser.add_argument('--output', type=Path, default=Path('runs/lead_recovery_trial'))
    parser.add_argument('--env-file', type=Path); parser.add_argument('--model')
    parser.add_argument('--input-price', type=float); parser.add_argument('--output-price', type=float)
    parser.add_argument('--reasoning-effort')
    parser.add_argument('--simple-recovery', action='store_true', help='Use the opt-in V9 typed recovery interface; does not change the cap or turn limit')
    parser.add_argument('--max-live-lead-calls', type=int, choices=(1,2,3), help='Focused probe: stop after this many lead calls and disable paid verifier calls; not a completion test')
    asyncio.run(run(parser.parse_args()))
