"""Read-only preflight, or bounded finalization of a saved live-worker trial."""
import argparse
import asyncio
import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from aawf import Controller, OrganizationV9
from aawf.config import openai_settings, request_timeout
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.providers import OpenAIProvider
from aawf.report import markdown_html
from aawf.store import Store, canonical
from aawf.trace import export_trace
from examples import live_worker_recovery as trial


class FinalizationProvider(trial.BoundedProvider):
    def __init__(self, selected, limit):
        if type(limit) is not int or not 1 <= limit <= 10:
            raise ValueError('Authorize one to ten additional calls shared by lead and verifier')
        super().__init__(selected, limit)
        self.calls = {'lead': 0, 'verifier': 0}


def contract_for(profile):
    base = trial.trial.probe.make_contract()
    if profile == 'baseline': return base
    if profile == 'complementary':
        from examples import complementary_evidence as peer
        return peer.contract(base)
    if profile == 'failed-approach':
        from examples import failed_approach
        return failed_approach.contract(base)
    raise ValueError('Unsupported saved trial profile')


def completion_note(target):
    return (f'The final artifact {target} has passed independent review. Inspect the saved review and '
            'complete_agent with this exact artifact if the task is ready. All host checks still apply.')


def prepare(directory, max_cost=None, timeout=None):
    """Inspect without credentials, network, event changes or output writes."""
    directory = Path(directory).absolute()
    manifest = json.loads((directory / 'experiment.json').read_text(encoding='utf-8'))
    if manifest.get('kind') != 'live_worker_recovery':
        raise ValueError('Expected a saved live-worker trial')
    contract = contract_for(manifest.get('profile', 'baseline'))
    if canonical(manifest.get('contract')) != canonical(contract.descriptor()):
        raise ValueError('Saved candidate contract no longer matches its implementation')
    store = Store.readonly(directory / 'trace.sqlite')
    try:
        ids = [r[0] for r in store.db.execute('SELECT DISTINCT task_id FROM events')]
        if len(ids) != 1: raise ValueError('Expected exactly one saved task')
        state = load_checkpoint(store, ids[0]); task = task_from_dict(state['task'])
        if state['status'] == 'completed':
            raise ValueError('The saved trial is already completed')
        if not isinstance(task.organization, OrganizationV9) or task.budget.max_action_retries != 0:
            raise ValueError('Requires V9 and no automatic action retries')
        workers = [a for a in state['agents'] if a['role'] == 'worker']
        if len(workers) != 2 or any(a['status'] != 'completed' for a in workers):
            raise ValueError('Both workers must already be completed')
        all_reviewers = [a for a in state['agents'] if a['role'] == 'verifier']
        reviewers = [a for a in all_reviewers if a['status'] != 'completed']
        if (manifest.get('profile') == 'failed-approach' and not reviewers
                and all_reviewers and all(a['status'] == 'completed' for a in all_reviewers)):
            reviewers = [all_reviewers[-1]]  # A call boundary can fall between review and final submission.
        if len(reviewers) != 1:
            raise ValueError('Requires exactly one unfinished assigned verifier')
        reviewer = reviewers[0]; target = reviewer['verification_target']
        artifacts = {a['id']: a for a in store.records(ids[0], 'artifact')}
        checked = {r['artifact_id'] for r in store.records(ids[0], 'candidate_check')
                   if r['author'] == state['root_id'] and r['passed']}
        if target not in checked or artifacts[target]['author'] != state['root_id']:
            raise ValueError('Assigned review must target an existing checked lead draft')
        budget = task.budget if max_cost is None else replace(task.budget, max_external_cost=max_cost)
        if not 0 < budget.max_external_cost <= 2:
            raise ValueError('Set a positive cumulative cap up to $2 for this focused continuation')
        c = Controller(task, None, store, candidate_contract=contract)
        restore_controller(c, state, budget)
        if c.lead_recovery.context(c.agents[c.root_id])['open_followup']:
            raise ValueError('Close the lead follow-up before finalization')
        if trial.accept(c, [artifacts[target]]) is not True:
            raise ValueError('Saved draft must satisfy the contract and retain both investigations')
        replace_final = False
        if manifest.get('profile') == 'failed-approach':
            from aawf.recovery_finalization import require
            from aawf.diagnostics import CompletionDenied
            c.task.context['recovery_finalization'] = {'version': 1}
            try:
                require(c, c.agents[c.root_id], [target])
            except CompletionDenied:
                replace_final = True
            if replace_final and len(c.agents) >= budget.max_agents:
                raise ValueError('A separate final needs an unused lifetime reviewer slot')
        events = store.events(c.id)
        calls = {role: sum(e['event_type'] == 'LIVE_WORKER_MODEL_REQUESTED' and
                          e['payload'].get('role') == role for e in events)
                 for role in ('lead', 'worker', 'verifier')}
        old_timeout = request_timeout(manifest.get('model', {}).get('timeout', 30))
        previous = [e for e in events if e['event_type'] == 'LIVE_WORKER_CONTINUATION']
        if previous: old_timeout = request_timeout(previous[-1]['payload']['request_timeout_seconds'])
        totals = c.ledger.totals(c.root_id)
        facts = {'task_id': c.id, 'profile': manifest.get('profile', 'baseline'),
            'requires_new_final': replace_final,
            'target_review_passed': c._verified(target),
            'checkpoint_sha256': hashlib.sha256(canonical(state).encode()).hexdigest(),
            'prior_calls_by_role': calls, 'spent_usd': totals['external_cost'],
            'prior_uncertain_calls': totals['uncertain_calls'], 'total_cost_cap': budget.max_external_cost,
            'worker_ids': [a['id'] for a in workers], 'reviewer_id': reviewer['id'], 'target_id': target,
            'previous_timeout_seconds': old_timeout,
            'request_timeout_seconds': request_timeout(old_timeout if timeout is None else timeout),
            'api_calls': 0,
            'model': {k: manifest.get('model', {}).get(k) for k in
                      ('model', 'input_price', 'output_price', 'reasoning_effort')}}
        if facts['target_review_passed'] and not replace_final and manifest.get('provider_kind') == 'live_openai':
            # Context assembly syncs work items, so run it only on an in-memory copy.
            preview = Store(':memory:')
            try:
                store.db.backup(preview.db)
                projected = Controller(task, None, preview, candidate_contract=contract)
                restore_controller(projected, state, budget, note=completion_note(target))
                model = OpenAIProvider(api_key='offline-estimate', **facts['model'])
                context = projected._context(projected.agents[projected.root_id], deliver_messages=False)
                estimate = model.estimate(context, budget.max_output_tokens)
                facts['projected_lead_reservation_usd'] = estimate.cost
                facts['remaining_total_allowance_usd'] = round(budget.max_external_cost - totals['external_cost'], 10)
            finally:
                preview.close()
        return state, budget, manifest, facts
    finally:
        store.close()


async def run(args, provider=None):
    directory = Path(args.directory).absolute()
    router = FinalizationProvider(None, args.max_live_calls)
    state, budget, manifest, facts = prepare(directory, args.max_cost, args.request_timeout)
    facts.update(session_call_cap=router.limit,
                 cumulative_call_cap=sum(facts['prior_calls_by_role'].values()) + router.limit)
    if not args.live:
        print(json.dumps(facts), flush=True); return facts
    settings = None
    if provider is None:
        if manifest.get('provider_kind') != 'live_openai':
            raise ValueError('Cannot turn a scripted fixture into a paid continuation')
        settings = openai_settings(SimpleNamespace(env_file=getattr(args, 'env_file', None),
            **facts['model'], request_timeout=facts['request_timeout_seconds']))
        await asyncio.to_thread(trial.trial.schedule.connection_preflight)
    lock = directory / 'live_worker_continuation.lock'
    with lock.open('x', encoding='utf-8'): pass
    store, c, job = None, None, None
    try:
        current, _, current_manifest, _ = prepare(directory, budget.max_external_cost, facts['request_timeout_seconds'])
        if canonical(current) != canonical(state) or canonical(current_manifest) != canonical(manifest):
            raise ValueError('Saved run changed after preflight')
        store = Store(directory / 'trace.sqlite')
        router.selected = provider if provider is not None else OpenAIProvider(**settings)
        def accept_final(task, finals):
            ids = [a['id'] for a in finals]
            if facts['requires_new_final']:
                if len(ids) != 1 or ids[0] == facts['target_id']:
                    return 'This continuation requires one separate final artifact'
            elif ids != [facts['target_id']]:
                return 'Focused finalization must retain the saved review target'
            return trial.accept(c, finals)
        c = Controller(task_from_dict(state['task']), router, store,
            candidate_contract=contract_for(facts['profile']), acceptance=accept_final)
        router.controller = c
        note = (
            'Continue the existing independent review and final acceptance. Both worker investigations are completed '
            'and must not rerun. The saved draft is ' + facts['target_id'] + '; its assigned reviewer is ' +
            facts['reviewer_id'] + '. The same reviewer is resumed with prior history; the previous failed request '
            'executed no action and its uncertain usage remains charged. Lead: wait for that review and complete '
            'with this exact draft only if all original acceptance checks pass. Do not republish it or request '
            'replacement reviewers. Verifier: independently inspect evidence and report the truthful verdict; '
            'continuation does not imply approval. If review fails, preserve findings for host assessment.')
        if facts['requires_new_final']:
            note = ('Preserve both completed workers and their evidence; do not rerun them. The existing reviewer '
                + facts['reviewer_id'] + ' must finish its honest review of the old draft ' + facts['target_id']
                + '. That draft is not the final deliverable. Lead: wait for this review, inspect its findings, '
                'then submit one separate final candidate citing the closed recovery result, both worker reports '
                'and their contributions. The host requires this finalization. Request a fresh independent review '
                'of the new exact artifact; old approval cannot transfer. Complete only after that review and '
                'all original acceptance checks pass. Do not open new recovery work or manufacture a negative-source '
                'decision to alter the historical metric. Verifiers: inspect only your assigned target independently. '
                'Prior charges, reports and limits are retained; this continuation does not imply approval.')
        elif facts['target_review_passed']:
            note = completion_note(facts['target_id'])
        restore_controller(c, state, budget, note=note)
        if facts['profile'] == 'failed-approach':
            c.task.context['recovery_finalization'] = {'version': 1}
        def review_gate(agent, artifact):
            if not facts['requires_new_final']:
                return (
                    True if artifact['id'] == facts['target_id'] and c.agents[facts['reviewer_id']].status
                    not in {'failed', 'cancelled', 'blocked', 'paused', 'budget_exhausted'}
                    else 'This continuation only resumes the existing draft and assigned reviewer')
            if c.agents[facts['reviewer_id']].status != 'completed':
                return 'Finish the saved draft review before requesting a new final review'
            if artifact['id'] == facts['target_id']:
                return 'The old follow-up draft cannot be the separate final'
            targets = {a.verification_target for a in c.agents.values() if a.role == 'verifier'
                       and a.id != facts['reviewer_id']}
            return True if not targets or targets == {artifact['id']} else 'This continuation permits only one new final review target'
        c.review_gate = review_gate
        if facts['profile'] == 'complementary':
            from examples import complementary_evidence as peer
            c.action_observer = lambda agent, action, arguments, result: peer.record_reads(c, agent, action, arguments, result)
        history = directory / 'continuations'; history.mkdir(exist_ok=True)
        number = 1
        while (history / f'{number:04d}').exists(): number += 1
        archive = history / f'{number:04d}'; archive.mkdir()
        before = archive / 'before'; before.mkdir()
        for path in directory.iterdir():
            if path.is_file() and path.suffix in ('.json', '.md', '.html'):
                shutil.copy2(path, before / path.name)
        metadata = {**facts, 'kind': 'live_worker_finalization',
            'provider_kind': 'live_openai' if settings else 'scripted_test',
            'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'automatic_rerun': False, 'automatic_budget_increase': False}
        trial.trial.schedule.write(archive / 'continuation.json', metadata)
        c.emit('LIVE_WORKER_CONTINUATION', metadata)
        if facts['profile'] == 'failed-approach' and not state['task']['context'].get('recovery_finalization'):
            c.emit('RECOVERY_FINALIZATION_ENABLED', {'version': 1, 'reason': 'Enforce the original separate-final requirement; prior events and candidate contract remain unchanged'})
        job = asyncio.create_task(c.run())
        while not job.done():
            await asyncio.wait({job}, timeout=15)
            print(json.dumps({'usage': c.ledger.totals(c.root_id), 'session_calls': router.calls}), flush=True)
        result = job.result(); outcome = trial.assess(c, result, router)
        if facts['profile'] == 'complementary': outcome.update(peer.assess(c, result))
        if facts['profile'] == 'failed-approach':
            from examples import failed_approach
            outcome.update(failed_approach.assess(c, result, live_provider=settings is not None and manifest['provider_kind'] == 'live_openai'))
        outcome['finalization'] = {'session_calls_by_role': dict(router.calls), 'session_call_cap': router.limit,
            'session_cost_usd': round(outcome['accounted_cost_usd'] - facts['spent_usd'], 10),
            'prior_uncertain_calls': facts['prior_uncertain_calls'],
            'new_uncertain_calls': outcome['uncertain_calls'] - facts['prior_uncertain_calls'],
            'request_timeout_seconds': facts['request_timeout_seconds'],
            'resumed_reviewer_id': facts['reviewer_id'], 'saved_target_id': facts['target_id']}
        outcome['model_requests_by_role'] = {role: count + router.calls.get(role, 0)
                                            for role, count in facts['prior_calls_by_role'].items()}
        outcome['model_calls'] = sum(outcome['model_requests_by_role'].values())
        outcome['call_cap'] = facts['cumulative_call_cap']
        for name, value in [('result.json', result.to_dict()), ('assessment.json', outcome)]:
            trial.trial.schedule.write(directory / name, value)
        md = '# Saved worker trial finalization\n\n' + '\n\n'.join(f'**{k}:** {v}' for k, v in outcome.items()) + '\n'
        (directory / 'assessment.md').write_text(md, encoding='utf-8')
        (directory / 'assessment.html').write_text('<!doctype html><meta charset=utf-8>' + markdown_html(md), encoding='utf-8')
        trial.trial.schedule.write(archive / 'outcome.json', outcome)
        print(json.dumps(outcome), flush=True); return outcome
    finally:
        try:
            if c is not None:
                if job is not None and not job.done(): job.cancel(); await asyncio.gather(job, return_exceptions=True)
                for runner in c.runners.values():
                    if not runner.done(): runner.cancel()
                await asyncio.gather(*c.runners.values(), return_exceptions=True)
                if c.root_id and job is not None:
                    trial.trial.schedule.write(directory / 'usage.json', c.ledger.totals(c.root_id))
                    export_trace(store, c.id, directory / 'trace.html')
        finally:
            try:
                if store is not None: store.close()
            finally:
                lock.unlink()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--max-live-calls', type=int, required=True, choices=range(1, 11))
    parser.add_argument('--max-cost', type=float, help='Cumulative cap, including all prior uncertain charges')
    parser.add_argument('--request-timeout', type=float, help='Socket timeout; defaults to saved configuration')
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--live', action='store_true')
    asyncio.run(run(parser.parse_args()))
