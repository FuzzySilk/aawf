"""Free scheduling correction controls. No model, credentials, network or live mode.

Run: python -m examples.correction_control
This drives real host actions with scripted candidates. It measures enforcement,
not model reasoning or useful swarm collaboration. JSON is written to stdout.
"""
import asyncio
import json
import tempfile
import time
from dataclasses import asdict, replace
from pathlib import Path

from aawf import Controller, OrganizationV7
from aawf.diagnostics import CompletionDenied
from aawf.store import Store
from examples import swarm_schedule as schedule


class NoModel:
    def estimate(self, context, max_output_tokens):
        raise AssertionError('This control must not request a model')

    async def next(self, context, max_output_tokens):
        raise AssertionError('This control must not request a model')


async def scenario(repair):
    task = schedule.make_task(cap=0)
    task = replace(task, organization=OrganizationV7(**(asdict(task.organization) | {'version': 7})))
    contract = replace(schedule.candidate_contract(), correction_limit=2)
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / 'trace.sqlite')
        c = Controller(task, NoModel(), store, candidate_contract=contract)
        c.started = time.monotonic()
        try:
            lead = c._new_agent(task.objective, role='lead'); c.root_id = lead.id
            worker = c._new_agent(task.objective, lead, snapshot={'exploration': c.exploration.assignment(0)})
            for runner in c.runners.values(): runner.cancel()
            await asyncio.gather(*c.runners.values(), return_exceptions=True)
            for agent in c.agents.values():
                agent.status = 'running'; c._save_agent(agent, 'CONTROL_AGENT_READY')

            async def publish(kind, content, evidence=()):
                return await c.dispatch(worker, 'publish_artifact', {'type': kind, 'title': 'Offline control',
                    'content': content, 'evidence': list(evidence)})

            async def check(artifact):
                return await c.dispatch(worker, 'check_candidate', {'artifact_id': artifact['id']})

            # One late phase starts before its predecessor finishes. Touching
            # endpoints in REFERENCE are legal; no deadline extension is needed.
            bad = {'starts': {**schedule.REFERENCE, 'smoke': 11}, 'summary': 'Candidate for deterministic inspection.'}
            original = await publish('deployment_plan', bad)
            failure = await check(original)
            assert not failure['passed']
            initial_rules = sorted({v['rule'] for v in failure['violations']})
            rejected = None
            checks = []
            for attempt in range(2):
                plan = await publish('correction_plan', {'check_id': failure['id'],
                    'diagnosis': 'Smoke starts before index completes.',
                    'change': 'Move smoke to the predecessor finish and recheck the cutover boundary.',
                    'expected_result': 'All dependency, resource and deadline checks pass.'}, [failure['artifact_id']])
                starts = dict(schedule.REFERENCE) if repair == 'correct' else {**schedule.REFERENCE, 'smoke': 10 - attempt}
                content = {'starts': starts, 'summary': 'Candidate for deterministic inspection.'}
                if repair == 'unchanged': content = bad
                try:
                    candidate = await publish('deployment_plan', content, [plan['id']])
                except CompletionDenied as exc:
                    rejected = exc.diagnosis['category']; break
                failure = await check(candidate)
                checks.append(failure['passed'])
                if failure['passed']:
                    # Repeated delivery of the check request is a cache hit.
                    assert (await check(candidate))['cached']
                    break
            if repair == 'ineffective':
                try:
                    await publish('correction_plan', {'check_id': failure['id'], 'diagnosis': 'Still invalid',
                        'change': 'Try again', 'expected_result': 'Pass'}, [failure['artifact_id']])
                except CompletionDenied as exc:
                    rejected = exc.diagnosis['category']
                else:
                    raise AssertionError('Correction limit did not stop another attempt')
            used = len(c.candidate_checks.corrections.attempts(worker))
            expected = {'correct': (1, [True], None), 'unchanged': (0, [], 'correction_unchanged'),
                        'ineffective': (2, [False, False], 'correction_limit_reached')}[repair]
            assert (used, checks, rejected) == expected
            assert c.final is None and not c._verified(original['id'])
            assert store.verify_integrity()
            return {'case': repair, 'control_passed': True, 'initial_rules': initial_rules,
                'correction_checks': used, 'check_passes': checks, 'denial': rejected,
                'final_solution_accepted': False, 'model_calls': 0,
                'accounted_api_cost': c.ledger.totals(lead.id)['external_cost']}
        finally:
            for runner in c.runners.values(): runner.cancel()
            await asyncio.gather(*c.runners.values(), return_exceptions=True)
            store.close()


async def run_controls():
    return {'kind': 'scripted_host_controls', 'model_reasoning_evaluated': False,
            'cases': [await scenario(mode) for mode in ('correct', 'unchanged', 'ineffective')]}


if __name__ == '__main__':
    print(json.dumps(asyncio.run(run_controls()), indent=2))
