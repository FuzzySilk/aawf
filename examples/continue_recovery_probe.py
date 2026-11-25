"""Read-only preflight or explicitly bounded continuation of a settled V9 probe."""
import argparse
import asyncio
import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from aawf import Controller, Decision, OrganizationV9
from aawf.budgets import BudgetExceeded
from aawf.config import openai_settings
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.providers import OpenAIProvider
from aawf.report import markdown_html
from aawf.store import Store, canonical
from aawf.trace import export_trace
from examples import lead_recovery_trial as trial


class FinalizationProvider:
    """One session-wide call allowance shared by lead and independent reviewers."""
    def __init__(self, selected, limit):
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError('Finalization requires an explicit one-to-ten-call total allowance')
        self.selected, self.limit, self.controller = selected, limit, None
        self.calls = {'lead': 0, 'verifier': 0}

    @property
    def live_lead_calls(self): return self.calls['lead']

    def manifest_routes(self):
        return {role: self.selected for role in self.calls}, self.limit

    @property
    def total_calls(self): return sum(self.calls.values())

    def estimate(self, context, limit):
        if context['agent']['role'] not in self.calls:
            raise BudgetExceeded('Finalization cannot restart worker fixtures')
        if self.total_calls >= self.limit:
            raise BudgetExceeded('Finalization reached its authorized session-wide API call limit')
        return self.selected.estimate(context, limit)

    async def next(self, context, limit):
        role = context['agent']['role']
        # Another role may have used the last slot since estimation. Refuse before
        # invoking the provider; returning known zero usage releases its reservation.
        if role not in self.calls or self.total_calls >= self.limit:
            return Decision('report_blocker', {'reason': 'Finalization API call allowance exhausted; preserve saved work.'})
        self.calls[role] += 1  # No await between checking and consuming the slot.
        c = self.controller
        c.emit('RECOVERY_TRIAL_MODEL_REQUESTED', {'role': role}, c.agents[context['agent']['id']])
        return await self.selected.next(context, limit)


def prepare(directory, max_cost=None, *, finalize=False):
    """No credentials, network, events or output writes."""
    directory = Path(directory).absolute()
    manifest = json.loads((directory / 'experiment.json').read_text(encoding='utf-8'))
    if manifest.get('max_live_lead_calls') not in (1, 2, 3) or manifest.get('paid_verifier_enabled') is not False:
        raise ValueError('Continue only a saved focused probe with paid review disabled')
    store = Store.readonly(directory / 'trace.sqlite')
    try:
        tasks = [r[0] for r in store.db.execute('SELECT DISTINCT task_id FROM events')]
        if len(tasks) != 1: raise ValueError('Expected one saved probe task')
        state = load_checkpoint(store, tasks[0])
        task = task_from_dict(state['task'])
        if not isinstance(task.organization, OrganizationV9) or task.budget.max_action_retries != 0:
            raise ValueError('Focused continuation requires V9 with automatic action retries disabled')
        workers = [a for a in state['agents'] if a['role'] == 'worker']
        if len(workers) != 2 or any(a['status'] != 'completed' for a in workers):
            raise ValueError('Both scripted workers must be completed; continuation must not rerun fixtures')
        budget = task.budget if max_cost is None else replace(task.budget, max_external_cost=max_cost)
        if not 0 < budget.max_external_cost <= 1:
            raise ValueError('Provide a positive cumulative cap up to $1 for this focused probe')
        c = Controller(task, None, store, candidate_contract=trial.probe.make_contract())
        restore_controller(c, state, budget)
        calls = sum(e['event_type'] == 'RECOVERY_TRIAL_MODEL_REQUESTED' and e['agent_id'] == c.root_id for e in store.events(c.id))
        role_calls = {role: sum(e['event_type'] == 'RECOVERY_TRIAL_MODEL_REQUESTED' and
                               e['payload'].get('role') == role for e in store.events(c.id))
                      for role in ('lead', 'verifier')}
        facts = {'task_id': c.id, 'checkpoint_sha256': hashlib.sha256(canonical(state).encode()).hexdigest(),
            'prior_live_lead_calls': calls, 'prior_live_calls_by_role': role_calls,
            'spent_usd': c.ledger.totals(c.root_id)['external_cost'],
            'total_cost_cap': budget.max_external_cost, 'worker_ids': [a['id'] for a in workers],
            'open_followup': c.lead_recovery.context(c.agents[c.root_id])['open_followup'],
            'api_calls': 0, 'model': {key: manifest.get('model', {}).get(key) for key in
                ('model', 'input_price', 'output_price', 'reasoning_effort')}}
        if finalize:
            artifacts = {a['id']: a for a in store.records(c.id, 'artifact')}
            checked = {r['artifact_id'] for r in store.records(c.id, 'candidate_check')
                       if r['author'] == c.root_id and r['passed']}
            closures = []
            for a in c.lead_recovery.records():
                if a['type'] != 'recovery_result' or a['content']['outcome'] != 'findings': continue
                seen, pending = set(), [a['id']]
                while pending:
                    ref = pending.pop()
                    if ref not in seen:
                        seen.add(ref); pending.extend(artifacts[ref]['evidence'])
                if checked & seen: closures.append(a['id'])
            if facts['open_followup'] or not closures:
                raise ValueError('Finalization requires a closed follow-up with a checked lead candidate')
            facts['checked_candidate_ids'] = sorted(checked)
            facts['closed_followup_ids'] = closures
        return state, budget, manifest, facts
    finally:
        store.close()


async def run(args, provider=None):
    directory = Path(args.directory).absolute()
    finalize = getattr(args, 'finalize', False)
    count = getattr(args, 'max_live_calls', None) if finalize else args.additional_lead_calls
    if finalize:
        FinalizationProvider(None, count)  # Validate before credentials or mutation.
    elif type(count) is not int or not 1 <= count <= 3:
        raise ValueError('Authorize one to three additional live lead calls')
    if not finalize and getattr(args, 'max_live_calls', None) is not None:
        raise ValueError('--max-live-calls requires --finalize')
    state, budget, original, facts = prepare(directory, getattr(args, 'max_cost', None), finalize=finalize)
    facts.update(paid_verifier_enabled=finalize, finalization=finalize)
    if finalize:
        facts.update(session_live_call_cap=count,
                     cumulative_live_call_cap=sum(facts['prior_live_calls_by_role'].values()) + count)
    else:
        facts.update(additional_lead_call_cap=count, cumulative_lead_call_cap=facts['prior_live_lead_calls'] + count)
    if not args.live:
        print(json.dumps(facts), flush=True); return facts
    settings = None
    if provider is None:
        model = original['model']
        settings = openai_settings(SimpleNamespace(env_file=getattr(args, 'env_file', None),
            model=model['model'], input_price=model['input_price'], output_price=model['output_price'],
            reasoning_effort=model.get('reasoning_effort')))
        await asyncio.to_thread(trial.schedule.connection_preflight)
    lock = directory / 'lead_recovery_continuation.lock'
    handle = lock.open('x', encoding='utf-8')  # A stale lock requires host inspection, never silent deletion.
    handle.close()
    store, c, job = None, None, None
    try:
        # Recheck after acquiring our continuation lock; never apply a stale preflight.
        current, _, _, _ = prepare(directory, budget.max_external_cost, finalize=finalize)
        if canonical(current) != canonical(state): raise ValueError('Checkpoint changed after preflight')
        store = Store(directory / 'trace.sqlite')
        selected = provider if provider is not None else OpenAIProvider(**settings)
        router = FinalizationProvider(selected, count) if finalize else trial.TrialProvider(selected, count)
        c = Controller(task_from_dict(state['task']), router, store,
            candidate_contract=trial.probe.make_contract(), acceptance=lambda task, finals: trial.accept(c, finals))
        router.controller = c
        note = ('The checked repair and closed follow-up remain saved. Continue to final acceptance: submit a separate final '
            'candidate retaining both worker reports and the closed follow-up, request independent verification of that exact '
            'artifact, wait for review, then complete only if the original checks allow it. Do not restart workers or repeat '
            'the completed follow-up. Independent reviewer calls are enabled within the shared session call cap and cumulative '
            'budget. Existing checked candidates: ' + ', '.join(facts['checked_candidate_ids']) +
            '; closed follow-ups: ' + ', '.join(facts['closed_followup_ids'])) if finalize else (
            'The host now supports read_artifacts(artifact_ids=[...]) for exact multi-ID lookup. '
            'The earlier combined-ID search was a literal substring query and returned no artifacts. '
            'Preserve your existing recovery decision and remaining actions. This continuation has an explicit additional-call cap; no paid review.')
        restore_controller(c, state, budget, note=note)
        if not finalize:
            c.action_observer = lambda agent, action, arguments, result: (
                'Focused continuation reached its authorized additional lead calls; preserve work for host reassessment.'
                if agent.role == 'lead' and router.live_lead_calls >= count else None)
        history = directory / 'continuations'
        history.mkdir(exist_ok=True)
        number = 1
        while (history / f'{number:04d}').exists(): number += 1
        archive = history / f'{number:04d}'
        archive.mkdir(); before = archive / 'before'; before.mkdir()
        for path in directory.iterdir():
            if path.is_file() and path.suffix in ('.json', '.md', '.html'):
                shutil.copy2(path, before / path.name)
        metadata = {**facts, 'kind': 'recovery_finalization' if finalize else 'focused_probe_continuation', 'provider_kind': 'live_openai' if settings else 'scripted_test',
            'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'automatic_rerun': False, 'automatic_budget_increase': False}
        trial.schedule.write(archive / 'continuation.json', metadata)
        c.emit('RECOVERY_PROBE_CONTINUATION', metadata)
        job = asyncio.create_task(c.run())
        while not job.done():
            await asyncio.wait({job}, timeout=15)
            progress = {'usage': c.ledger.totals(c.root_id), 'session_live_lead_calls': router.live_lead_calls}
            if finalize: progress.update(session_live_calls=router.total_calls, session_live_calls_by_role=router.calls)
            print(json.dumps(progress), flush=True)
        result = job.result(); outcome = trial.assess(c, result)
        outcome['focused_probe'] = {'additional_call_cap': count, 'session_live_lead_calls': router.live_lead_calls,
            'prior_live_lead_calls': facts['prior_live_lead_calls'],
            'cumulative_live_lead_calls': outcome['model_requests_by_role']['lead'],
            'session_cost_usd': round(outcome['accounted_cost_usd'] - facts['spent_usd'], 10),
            'passing_lead_candidates': sum(r['author'] == c.root_id and r['passed'] for r in store.records(c.id, 'candidate_check')),
            'closed_followups_with_findings': sum(a['type'] == 'recovery_result' and a['content']['outcome'] == 'findings' for a in c.lead_recovery.records()),
            'final_acceptance_tested': False}
        if finalize:
            outcome.pop('focused_probe')
            outcome['finalization'] = {'session_call_cap': count, 'session_live_calls_by_role': router.calls,
                'session_live_calls': router.total_calls, 'session_cost_usd': round(outcome['accounted_cost_usd'] - facts['spent_usd'], 10),
                'final_acceptance_passed': outcome['final_accepted'], 'paid_verifier_enabled': True}
        trial.schedule.write(directory / 'result.json', result.to_dict())
        trial.schedule.write(directory / 'assessment.json', outcome)
        md = ('# Recovery finalization\n\n' if finalize else '# Focused recovery continuation\n\n') + '\n\n'.join(f'**{k}:** {v}' for k,v in outcome.items()) + '\n'
        (directory / 'assessment.md').write_text(md, encoding='utf-8')
        (directory / 'assessment.html').write_text('<!doctype html><meta charset=utf-8>'+markdown_html(md), encoding='utf-8')
        trial.schedule.write(archive / 'outcome.json', outcome)
        print(json.dumps(outcome), flush=True); return outcome
    finally:
        try:
            if c is not None:
                if job is not None and not job.done(): job.cancel(); await asyncio.gather(job, return_exceptions=True)
                for runner in c.runners.values():
                    if not runner.done(): runner.cancel()
                await asyncio.gather(*c.runners.values(), return_exceptions=True)
                if c.root_id and job is not None:
                    trial.schedule.write(directory / 'usage.json', c.ledger.totals(c.root_id))
                    export_trace(store, c.id, directory / 'trace.html')
        finally:
            try:
                if store is not None: store.close()
            finally:
                lock.unlink()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--additional-lead-calls', type=int, choices=(1,2,3), default=3)
    parser.add_argument('--finalize', action='store_true', help='Explicitly enable independent review and final acceptance of a saved checked repair')
    parser.add_argument('--max-live-calls', type=int, choices=range(1,11), help='Required with --finalize: total additional API calls shared across lead and reviewers')
    parser.add_argument('--max-cost', type=float, help='Cumulative cap including previous spending; defaults to saved cap')
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--live', action='store_true')
    asyncio.run(run(parser.parse_args()))
