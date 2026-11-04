"""One bounded peer-collaboration control. Default preflight is free; --live needs a cap.

This is a fictional release-planning task, not AAWF's internal scheduler. No file,
web or execution tools are granted. Real outcomes and peer-use evidence are graded
separately; no automatic paid rerun or budget increase.
"""
import argparse
import asyncio
import hashlib
import json
import socket
import sys
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aawf.config import openai_settings
from aawf.gui import validate_request
from aawf.providers import OpenAIProvider
from aawf.report import markdown_html
from aawf.runtime import Controller
from aawf.candidate_checks import CandidateContract
from aawf.store import Store, canonical
from aawf.trace import export_trace


JOBS = {
    'backup': {'duration': 3, 'resource': 'io', 'after': []},
    'schema': {'duration': 2, 'resource': 'db', 'after': ['backup']},
    'copy': {'duration': 4, 'resource': 'io', 'after': ['schema']},
    'index': {'duration': 3, 'resource': 'db', 'after': ['copy']},
    'warm': {'duration': 4, 'resource': 'app', 'after': ['schema']},
    'smoke': {'duration': 2, 'resource': 'app', 'after': ['index', 'warm']},
    'cutover': {'duration': 1, 'resource': 'db', 'after': ['smoke']},
}
BASELINE = {'backup': 0, 'schema': 2, 'copy': 4, 'index': 7, 'warm': 8, 'smoke': 9, 'cutover': 11}
REFERENCE = {'backup': 0, 'schema': 3, 'copy': 5, 'index': 9, 'warm': 5, 'smoke': 12, 'cutover': 14}
DEADLINE = 15


def violations(starts, jobs=None, deadline=DEADLINE):
    jobs = JOBS if jobs is None else jobs
    if (not isinstance(starts, dict) or set(starts) != set(jobs)
            or any(type(t) is not int or not 0 <= t <= deadline for t in starts.values())):
        return [{'rule': 'shape'}]
    rows = []
    for job, spec in jobs.items():
        if starts[job] + spec['duration'] > deadline:
            rows.append({'rule': 'deadline', 'job': job})
        for parent in spec['after']:
            if starts[job] < starts[parent] + jobs[parent]['duration']:
                rows.append({'rule': 'dependency', 'job': job, 'related_job': parent})
    for i, job in enumerate(jobs):
        for other in list(jobs)[i+1:]:
            if (jobs[job]['resource'] == jobs[other]['resource'] and
                    max(starts[job], starts[other]) < min(starts[job] + jobs[job]['duration'], starts[other] + jobs[other]['duration'])):
                rows.append({'rule': 'resource', 'job': job, 'related_job': other})
    return rows


def valid_plan(artifact):
    content = artifact.get('content')
    return (artifact.get('type') == 'deployment_plan' and isinstance(content, dict)
            and set(content) == {'starts', 'summary'} and isinstance(content['summary'], str)
            and bool(content['summary'].strip()) and not violations(content['starts']))


def finding_witness(artifact):
    content = artifact.get('content')
    if (artifact.get('type') != 'schedule_finding' or not isinstance(content, dict)
            or set(content) != {'rule', 'job', 'related_job', 'explanation'}
            or not isinstance(content['explanation'], str) or not content['explanation'].strip()):
        return None
    for row in violations(BASELINE):
        if row['rule'] == content['rule'] and (
            (row.get('job'), row.get('related_job')) == (content['job'], content['related_job']) or
            row['rule'] == 'resource' and (row['job'], row['related_job']) == (content['related_job'], content['job'])):
            return row
    return None


def check_release_candidate(kind, content, inputs):
    if kind == 'deployment_plan':
        if (not isinstance(content, dict) or set(content) != {'starts', 'summary'}
                or not isinstance(content['summary'], str) or not content['summary'].strip()):
            return [{'rule': 'plan_shape', 'required': 'Object with starts for every job and a nonempty summary'}]
        issues = violations(content['starts'], inputs['jobs'], inputs['deadline'])
        return [{**issue, 'detail': ('A job starts only at or after its predecessor finishes.' if issue['rule'] == 'dependency'
                                    else 'Start plus duration must not exceed the deadline.' if issue['rule'] == 'deadline'
                                    else 'Half-open intervals on the same resource must not overlap.' if issue['rule'] == 'resource'
                                    else 'Include every job exactly once with nonnegative integer start times within the deadline.')}
                for issue in issues]
    if (not isinstance(content, dict) or set(content) != {'rule','job','related_job','explanation'}
            or not isinstance(content['explanation'], str) or not content['explanation'].strip()):
        return [{'rule': 'finding_shape', 'required': 'rule, job, related_job and nonempty explanation'}]
    for issue in violations(inputs['baseline_starts'], inputs['jobs'], inputs['deadline']):
        if issue['rule'] == content['rule'] and ((issue.get('job'), issue.get('related_job')) == (content['job'], content['related_job'])
                or issue['rule'] == 'resource' and (issue['job'], issue['related_job']) == (content['related_job'], content['job'])):
            return []
    return [{'rule': 'unsupported_baseline_violation', 'detail': 'The declared job pair and rule do not describe a baseline violation. Recheck the public starts and durations; touching endpoints are allowed.'}]


def candidate_contract():
    return CandidateContract('release_plan', 1, 'deployment_plan', ('deployment_plan','schedule_finding'),
        'Check submitted job starts against durations, dependencies, resources and deadline; or check a declared baseline finding. '
        'A finding check validates its structured rule/job pair, not every assertion in its explanation or peer-use claims.',
        hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        {'jobs': JOBS, 'baseline_starts': BASELINE, 'deadline': DEADLINE}, check_release_candidate,
        worker_submission_required=True, max_checks=100, completed_attempts_required=True)


def make_task(cap=1, candidate_checks=False):
    objective = '''Audit and repair this fictional release rehearsal plan. Both workers investigate the full problem using their declared approaches.
All jobs are non-preemptive. Starts are nonnegative integer minutes. A job starts only after every predecessor has finished. Jobs sharing a resource cannot overlap; intervals are [start, finish), so touching endpoints are allowed. Every job must finish by minute 15.
The starting plan in task.context.release_case is flawed. Publish correct baseline diagnoses as type schedule_finding, content exactly {"rule":"dependency" or "resource", "job":"job ID", "related_job":"job ID", "explanation":"short concrete explanation"}.
Publish corrected candidate/final plans as type deployment_plan, content exactly {"starts":{"every job ID":integer start},"summary":"explain corrections and tradeoffs"}.
Workers: exchange substantive baseline findings directly using message_agent with artifact_refs. Read the peer's actual finding with read_workspace before using it. Cite useful peer finding IDs in your corrected plan's evidence array, explain their concrete effect in the summary, and publish your own corrected candidate before complete_agent. Do not fabricate disagreement, messages, reads or usefulness. Keep explanations concise. Stay active long enough to exchange findings; do not wait on an ancestor or spend turns on greetings.
Lead: let workers explore and exchange findings, collect both completed attempts, compare their plans and publish one final deployment_plan citing their submissions. Request independent final verification. If the task completes without useful peer evidence, report that honestly. No file or web work is needed.
Verifier: independently check all job IDs, durations, dependencies, resource overlaps and the deadline. Do not assume a plan is valid because its author says so. Publish your own inspection evidence and then submit verification_report. This is planning inspection, not an executed real deployment.'''
    request = {'request_id': 'swarm-release-control', 'objective': objective, 'preset': 'collaborative_swarm',
        'artifact_only': True, 'team': {'max_active_solvers': 2, 'verifier_slots': 2, 'final_review_slots': 1, 'approaches': [
            'Construct a feasible corrected plan, solicit peer diagnoses, and incorporate substantiated findings into your candidate.',
            'Audit the baseline for dependency and shared-resource counterexamples, send concrete findings to the peer, and independently construct a corrected plan.']},
        'acceptance': ['All seven jobs obey durations, dependencies, resource exclusivity and the minute-15 deadline.',
                       'Explain the baseline corrections and provide evidence references for both worker submissions.',
                       'Distinguish observed peer use from unproven claims that collaboration improved quality.'],
        'budget': {'max_agents': 5, 'max_external_cost': cap, 'max_tokens': 800_000, 'max_steps_per_agent': 30,
                   'max_output_tokens': 4096, 'max_action_retries': 1, 'max_wall_time': 900, 'max_tool_calls': 0}}
    task = validate_request(request)[2]
    task.context['release_case'] = {'jobs': JOBS, 'baseline_starts': BASELINE, 'deadline': DEADLINE}
    if candidate_checks:
        task.context['candidate_contract'] = candidate_contract().descriptor()
        task = replace(task, objective=task.objective + '\nBefore sending a finding, use check_candidate on its published ID. Publish and check your corrected deployment_plan before submitting it. Read concrete violations and repair in a new artifact; do not ask a reviewer to replace these checks. Only completed plans are review targets. A deterministic pass is not independent verification or proof of peer benefit.')
    return task


def record_reads(controller, agent, action, arguments, result):
    # Host observation of returned artifact IDs, never a model's read claim.
    if action == 'read_workspace' and isinstance(result, dict) and 'error' not in result:
        controller.emit('SWARM_WORKSPACE_READ', {'artifact_ids': [a['id'] for a in result.get('artifacts', [])]}, agent)


def host_acceptance(task, artifacts):
    return True if len(artifacts) == 1 and valid_plan(artifacts[0]) else 'Final deployment_plan must satisfy every release constraint'


def peer_chains(events, agents, artifacts, final_ids):
    """Observed evidence lineage plus a correct concrete correction; not causality."""
    by_id = {a['id']: a for a in artifacts}
    workers = {a['id'] for a in agents if a['role'] == 'worker'}
    final_lineage, pending = set(), list(final_ids)
    while pending:
        ref = pending.pop()
        if ref not in final_lineage:
            final_lineage.add(ref)
            pending.extend(by_id.get(ref, {}).get('evidence', []))
    publication = {e['payload']['record']['id']: i for i, e in enumerate(events) if e['event_type'] == 'ARTIFACT_CREATED'}
    rows = []
    for send_index, event in enumerate(events):
        if event['event_type'] != 'MESSAGE_SENT': continue
        message = event['payload']['record']
        sender, recipient = message['from'], message['to']
        if sender == recipient or sender not in workers or recipient not in workers: continue
        deliveries = [i for i, e in enumerate(events) if i > send_index and e['agent_id'] == recipient
                      and e['event_type'] == 'MESSAGES_DELIVERED' and message['id'] in e['payload']['ids']]
        if not deliveries: continue
        for ref in message['artifact_refs']:
            finding = by_id.get(ref, {})
            witness = finding_witness(finding)
            if not witness or finding.get('author') != sender or publication.get(ref, len(events)) >= send_index: continue
            reads = [i for i, e in enumerate(events) if i > deliveries[0] and e['agent_id'] == recipient
                     and e['event_type'] == 'SWARM_WORKSPACE_READ' and ref in e['payload']['artifact_ids']]
            if not reads: continue
            for plan in artifacts:
                if (plan['author'] != recipient or ref not in plan['evidence'] or not valid_plan(plan)
                        or publication.get(plan['id'], -1) <= reads[0] or plan['id'] not in final_lineage): continue
                corrected = [job for job in (witness['job'], witness.get('related_job'))
                             if job and plan['content']['starts'][job] != BASELINE[job]]
                if corrected:
                    rows.append({'message_id': message['id'], 'sender': sender, 'recipient': recipient,
                        'finding_id': ref, 'witness': witness, 'read_event_id': events[reads[0]]['event_id'],
                        'recipient_plan_id': plan['id'], 'changed_jobs': corrected})
    return rows


def assessment(controller, result):
    store, id_ = controller.store, controller.id
    events, artifacts, agents = store.events(id_), store.records(id_, 'artifact'), store.records(id_, 'agent')
    ids = result.evidence if result.status == 'completed' else []
    final = [a for a in artifacts if a['id'] in ids]
    charges = sum((Decimal(str(e['payload']['cost'])) if e['event_type'] == 'MODEL_COMPLETED' else Decimal(str(e['tool_cost']))
                   for e in events if e['event_type'] in ('MODEL_COMPLETED', 'MODEL_FAILED')), Decimal(0))
    rows = peer_chains(events, agents, artifacts, ids)
    task_pass = bool(result.status == 'completed' and result.verified and host_acceptance(controller.task, final) is True)
    return {'framework_status': result.status, 'model_verified': result.verified, 'task_acceptance_passed': task_pass,
        'peer_use_observed': bool(rows), 'peer_chains': rows, 'manual_semantic_assessment': 'pending',
        'audit_intact': store.verify_integrity(), 'cost_reconciled': charges == Decimal(str(result.cost['external_cost'])),
        'accounted_cost_usd': result.cost['external_cost'], 'uncertain_calls': result.cost['uncertain_calls'],
        'budget_overrun': result.cost['budget_overrun'], 'model_calls': sum(e['event_type'] == 'MODEL_REQUESTED' for e in events),
        'created_roles': {role: sum(a['role'] == role for a in agents) for role in ('lead', 'worker', 'verifier')},
        'limitations': 'Task-directed collaboration on one small shared-input planning fixture. A correct sent finding, recorded receipt/read and later cited correction show observed use; they do not prove causal benefit or spontaneous collaboration. Read and evidence lineage alone cannot establish semantic influence; manually inspect the explanations.'}


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def preflight():
    if violations(REFERENCE):
        raise ValueError('Preflight rejected the valid reference')
    if not finding_witness({'type': 'schedule_finding', 'content': {
        'rule': 'dependency', 'job': 'schema', 'related_job': 'backup', 'explanation': 'Schema starts before backup finishes.'}}):
        raise ValueError('Preflight rejected a correct baseline finding')
    cases = {'baseline': BASELINE, 'missing_job': {k: v for k, v in REFERENCE.items() if k != 'warm'},
             'boolean_time': {**REFERENCE, 'backup': False}, 'missed_deadline': {**REFERENCE, 'cutover': 15},
             'dependency': {**REFERENCE, 'schema': 2}, 'resource': {**REFERENCE, 'warm': 10}}
    for name, starts in cases.items():
        if not violations(starts): raise ValueError('Preflight accepted invalid case: ' + name)
    return {'passed': True, 'valid_reference': True, 'rejected_cases': list(cases), 'api_calls': 0}


def connection_preflight():
    """Check local socket permission/reachability before creating paid agents.

    No API request, credentials or task data are sent. This is not a guarantee
    that later HTTPS/API requests succeed; their accounting remains unchanged.
    """
    try:
        with socket.create_connection(('api.openai.com', 443), timeout=5):
            pass
    except OSError:
        raise ValueError('API connection preflight failed. Check network permissions before starting agents; no model requests were made.') from None


async def run(args, provider=None):
    checks = preflight()
    print(json.dumps({'preflight': checks}), flush=True)
    if not args.live: return checks
    if args.max_cost is None:
        raise ValueError('--live requires an explicitly authorized --max-cost total cap')
    task = make_task(args.max_cost, candidate_checks=True)
    directory = args.output.absolute()
    if directory.exists() and any(directory.iterdir()):
        raise ValueError('Choose a fresh output directory; no automatic rerun or overwrite')
    settings = openai_settings(args) if provider is None else None
    if provider is None:
        await asyncio.to_thread(connection_preflight)
    selected = provider or OpenAIProvider(**settings)
    directory.mkdir(parents=True, exist_ok=True)
    manifest = {'version': 1, 'task': asdict(task), 'model': {k: v for k, v in (settings or {}).items() if k != 'api_key'},
                'provider_kind': 'live_openai' if settings else 'scripted_control',
                'case_sha256': hashlib.sha256(canonical(task.context['release_case']).encode()).hexdigest(),
                'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'preflight': checks, 'automatic_rerun': False}
    write(directory / 'experiment.json', manifest)
    store = Store(directory / 'trace.sqlite')
    c = Controller(task, selected, store, acceptance=host_acceptance, candidate_contract=candidate_contract())
    c.action_observer = lambda agent, action, arguments, result: record_reads(c, agent, action, arguments, result)
    try:
        job = asyncio.create_task(c.run())
        while not job.done():
            await asyncio.wait({job}, timeout=15)
            if c.root_id:
                print(json.dumps({'progress': c.ledger.totals(c.root_id), 'roles': [
                    {'role': a.role, 'status': a.status, 'turns': a.turns_used} for a in c.agents.values()]}), flush=True)
        result = job.result()
        write(directory / 'result.json', result.to_dict())
        outcome = assessment(c, result)
        write(directory / 'acceptance.json', outcome)
        md = '# Peer collaboration assessment\n\n'
        md += f'Framework: {result.status}. Valid final plan plus independent review: {outcome["task_acceptance_passed"]}. Observed peer-use chain: {outcome["peer_use_observed"]}.\n\n'
        md += f'Accounted cost: ${outcome["accounted_cost_usd"]:.8f}; calls: {outcome["model_calls"]}. Manual semantic assessment: pending.\n\n'
        md += outcome['limitations'] + '\n\n'
        for row in outcome['peer_chains']:
            md += f'- Finding `{row["finding_id"]}` → message `{row["message_id"]}` → recorded read → plan `{row["recipient_plan_id"]}`; corrected jobs: {", ".join(row["changed_jobs"])}.\n'
        (directory / 'acceptance.md').write_text(md, encoding='utf-8')
        (directory / 'acceptance.html').write_text('<!doctype html><meta charset="utf-8"><title>Peer collaboration assessment</title>' + markdown_html(md), encoding='utf-8')
        print(json.dumps(outcome), flush=True)
        return outcome
    finally:
        if c.root_id: write(directory / 'usage.json', c.ledger.totals(c.root_id))
        try:
            if store.events(c.id): export_trace(store, c.id, directory / 'trace.html')
        finally:
            store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--max-cost', type=float)
    parser.add_argument('--output', type=Path, default=Path('runs/swarm_release'))
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--model')
    parser.add_argument('--input-price', type=float)
    parser.add_argument('--output-price', type=float)
    parser.add_argument('--reasoning-effort')
    outcome = asyncio.run(run(parser.parse_args()))
    if 'task_acceptance_passed' in outcome:
        sys.exit(0 if outcome['task_acceptance_passed'] and outcome['peer_use_observed'] and outcome['audit_intact']
                 and outcome['cost_reconciled'] and not outcome['uncertain_calls'] and not outcome['budget_overrun'] else 1)
