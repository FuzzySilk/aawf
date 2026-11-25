"""Preview a saved handoff review for free; --live requires its exact checkpoint ID."""
import argparse
import asyncio
import json
import shutil
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from aawf.config import openai_settings
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.providers import OpenAIProvider
from aawf.runtime import Controller
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status, source_snapshot
from aawf.store import Store
from aawf.tools import FileWorkspace, Registry
from aawf.trace import export_trace
from examples.import_handoff_repair import assess_delivery
from examples.live_worker_recovery import BoundedProvider
from examples.log_report_team import write
from examples.swarm_schedule import connection_preflight
from examples.todo_debug_team import assess_program


def prepare(store, directory, cap, calls):
    result = json.loads((directory / 'result.json').read_text(encoding='utf-8'))
    state = load_checkpoint(store, result['task_id'])
    task = task_from_dict(state['task'])
    if (state['status'] not in ('paused', 'failed') or result['status'] != state['status']
            or not task.context.get('reviewed_program_summary')
            or (task.context.get('host_acceptance') or {}).get('profile') != 'task_import_delivery_v1'
            or task.budget.max_action_retries or getattr(task.organization, 'worker_slots', None) != 0):
        raise ValueError('Expected a saved, lead-only import handoff with reviewed delivery and no API retries')
    saved = task.context['execution_environment']
    sandbox = sandbox_status(saved['profile'], saved['image_id'])
    if not sandbox['ready']:
        raise ValueError(sandbox['message'])
    if sandbox['execution_environment'] != saved:
        raise ValueError('The Docker environment differs from the one saved with this candidate')
    if not (directory / 'files').is_dir():
        raise ValueError('Saved source directory is missing')
    workspace = FileWorkspace(directory / 'files')
    _, _, digest = source_snapshot(workspace.root)
    matches = [a['id'] for a in store.records(state['id'], 'artifact') if a['type'] == 'program'
               and a['author'] == state['root_id'] and a['content'].get('source_snapshot_sha256') == digest]
    if len(matches) != 1:
        raise ValueError('Expected one lead program manifest matching the saved source')
    target = matches[0]
    reviews = [r for r in store.records(state['id'], 'verification') if r['artifact_id'] == target]
    approved = bool(reviews and reviews[-1]['verdict'] == 'passed')
    if state['status'] == 'failed' and not approved:
        raise ValueError('A failed trial needs a passing review of the current target before focused finalization')
    runner = DockerPython(workspace, saved['image_id'], saved)
    settings = json.loads((directory / 'provider.json').read_text(encoding='utf-8'))
    saved_settings = {k: settings[k] for k in ('model', 'reasoning_effort', 'input_price', 'output_price', 'timeout')}
    provider = BoundedProvider(OpenAIProvider(api_key='offline-estimate', **saved_settings), calls)
    c = Controller(task, provider, store, Registry(workspace.tools() + runner.tools()))
    provider.controller = c
    budget = replace(task.budget, max_external_cost=cap)
    note = (f'The current saved program {target} already passed independent review. Select it for final '
        'delivery if eligible. Host acceptance still runs.' if approved else
        f'Continue independent review and final delivery of {target}, '
        'the program matching the saved files. The earlier verdict concerns an older snapshot. Use the '
        'review for the current target, then deliver its exact summary if it passes. Report any actual defect.')
    restore_controller(c, state, budget, note=note)
    enable_program_workflow(c, workspace)
    root = c.agents[c.root_id]
    estimate = provider.estimate(c._context(root, deliver_messages=False), budget.max_output_tokens)
    available_tokens, available_cost = c.ledger.remaining(root.id)
    if estimate.cost > available_cost or estimate.tokens > available_tokens:
        raise ValueError(f'Next lead reservation requires {estimate.tokens} tokens and ${estimate.cost:.5f}; '
                         f'{available_tokens} tokens and ${available_cost:.5f} available')
    events = store.events(c.id)
    checkpoint = next(e['event_id'] for e in reversed(events) if e['event_type'] == 'CHECKPOINT_SAVED')
    prior = dict.fromkeys(provider.calls, 0)
    for e in events:
        if e['event_type'] == 'LIVE_WORKER_MODEL_REQUESTED':
            prior[e['payload']['role']] += 1
    facts = dict(checkpoint=checkpoint, target=target, target_already_reviewed=approved,
                 model=settings['model'], reasoning=settings['reasoning_effort'],
                 prior_calls=prior, additional_call_cap=calls, cumulative_cost_cap=cap,
                 already_spent=c.ledger.totals(root.id)['external_cost'], next_reservation=estimate.cost)
    return c, workspace, saved_settings, facts


async def run(args):
    directory = args.directory
    database = directory / 'trace.sqlite'
    with closing(Store.readonly(database)) as saved, closing(Store(':memory:')) as preview:
        saved.db.backup(preview.db)
        _, _, settings, facts = prepare(preview, directory, args.max_cost, args.max_live_calls)
    print(json.dumps(facts), flush=True)
    if not args.live:
        return
    if args.checkpoint != facts['checkpoint']:
        raise ValueError('Use the checkpoint ID from the free preview to start this continuation')
    live = openai_settings(argparse.Namespace(**{k: v for k, v in settings.items() if k != 'timeout'},
                                              request_timeout=settings['timeout']))
    connection_preflight()
    archive = directory / 'continuations' / facts['checkpoint']
    archive.mkdir(parents=True, exist_ok=False)
    with closing(Store(database)) as store:
        if store.events()[-1]['event_id'] != facts['checkpoint']:
            raise ValueError('Checkpoint changed after preflight')
        c, workspace, current_settings, current = prepare(store, directory, args.max_cost, args.max_live_calls)
        if current != facts or current_settings != settings:
            raise ValueError('Saved continuation inputs changed after preflight')
        for name in ('result.json', 'assessment.json', 'trace-report.md'):
            shutil.copy2(directory / name, archive / name)
        c.provider.selected = OpenAIProvider(**live)
        c.emit('PROGRAM_REVIEW_CONTINUATION', facts)
        result = await c.run()
        write(directory / 'result.json', result.to_dict())
        export_trace(store, c.id, directory / 'trace.html')
        calls = {role: past + c.provider.calls[role] for role, past in facts['prior_calls'].items()}
        assessment, files = assess_program(c, workspace, result, calls)
        assess_delivery(assessment, files, store.events(c.id), result.to_dict())
        finals = result.answer_or_artifact.get('artifacts', []) if result.status == 'completed' else []
        assessment['continuation'] = {**facts, 'session_calls': c.provider.calls,
            'delivered_saved_target': [a['id'] for a in finals] == [facts['target']],
            'session_cost': result.cost['external_cost'] - facts['already_spent']}
        write(directory / 'assessment.json', assessment)
        print(json.dumps({k:assessment[k] for k in ('status', 'verified', 'host_passed', 'calls', 'cost',
            'integrity', 'final_summary_matches_manifest', 'reviewer_read_final_before_passing')}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--max-cost', type=float, required=True, help='Cumulative cap including all prior charges')
    parser.add_argument('--max-live-calls', type=int, required=True, help='Additional calls shared by lead and verifier')
    parser.add_argument('--checkpoint', help='Exact checkpoint ID printed by preview')
    parser.add_argument('--live', action='store_true')
    asyncio.run(run(parser.parse_args()))
