"""Reproducible two-worker control. Default: free Docker preflight; --live: one paid run.

Run from the full source checkout. Reference fixtures never enter agent workspaces.
No automatic paid rerun, budget increase, or edits to the generated program.
"""
import argparse
import asyncio
import hashlib
import json
import sys
import tempfile
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aawf.acceptance_profiles import LOG_REPORT_CHECKS
from aawf.config import openai_settings
from aawf.gui import validate_request
from aawf.program_cases import ProgramCase
from aawf.program_evaluation import grade_program
from aawf.providers import OpenAIProvider
from aawf.report import markdown_html
from aawf.runtime import Controller
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status, source_snapshot, source_zip
from aawf.store import Store, canonical
from aawf.tools import FileWorkspace, Registry
from aawf.trace import export_trace


REQUEST_PATH = Path(__file__).with_suffix('.json')


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def case_for(request):
    return ProgramCase('log_report_team', request['objective'], tuple(request['acceptance']),
                       tuple(request['required_files']), tuple(request['fixed_subtasks']), LOG_REPORT_CHECKS)


async def fixtures(case, environment):
    from tests.test_host_acceptance_docker import FILES
    results = []
    for mutation in ('correct', 'bad_line_number', 'drop_zero_levels', 'utf8_traceback'):
        with tempfile.TemporaryDirectory(prefix='aawf-team-control-') as directory:
            workspace = FileWorkspace(Path(directory))
            files = dict(FILES)
            for module in ('log_reader', 'log_summary', 'log_report'):
                files['test_' + module + '.py'] = ('import unittest\nclass Smoke(unittest.TestCase):\n'
                    ' def test_import(self): __import__(' + repr(module) + ')\n')
            original = dict(files)
            if mutation == 'bad_line_number':
                files['log_reader.py'] = files['log_reader.py'].replace("f'line {i}: invalid log record'", "'line 1: invalid log record'")
            elif mutation == 'drop_zero_levels':
                files['log_summary.py'] = files['log_summary.py'].replace('levels=levels,services=', 'levels={k:v for k,v in levels.items() if v},services=')
            elif mutation == 'utf8_traceback':
                files['log_report.py'] = files['log_report.py'].replace('except (ValueError,OSError) as e:',
                    'except (ValueError,OSError) as e:\n        if isinstance(e,UnicodeError): raise')
            if mutation != 'correct' and files == original:
                raise ValueError('Control mutation did not change source')
            for name, text in files.items():
                workspace.write(name, text)
            grade = await grade_program(case, workspace, DockerPython(workspace, environment['image_id'], environment))
            if not grade['producer_suite_pass'] or grade['host_behavior_pass'] is not (mutation == 'correct'):
                raise ValueError('Host control failed: ' + mutation + ' / ' + str(grade['category']))
            results.append({'fixture': mutation, 'grade': grade})
    return results


def worker_evidence(events, agents, artifacts, handoffs, final_manifest, assignments, environment):
    """Conservative exact-retention evidence, not a semantic attribution score."""
    hashes = {r['path']: r['sha256'] for r in final_manifest}
    rows = []
    workers = [a for a in agents if a['role'] == 'worker']
    for worker in workers:
        own = [e for e in events if e['agent_id'] == worker['id']]
        handoff = next((h for h in reversed(handoffs) if h['from'] == worker['id']), None)
        files = handoff['files'] if handoff else {}
        writes = {e['payload']['result']['path']: e['payload']['result']['sha256'] for e in own
                  if e['event_type'] == 'TOOL_COMPLETED' and e['payload'].get('tool') in ('write_file', 'edit_file')}
        expected = next((group for group in assignments if set(group) == set(files)), None)
        tests = []
        for e in own:
            p = e['payload']; result = p.get('result', {})
            if e['event_type'] != 'TOOL_COMPLETED' or p.get('tool') != 'run_tests' or result.get('success') is not True:
                continue
            tested = {f['path']: f['sha256'] for f in result.get('files', [])}
            selection = result.get('test_selection', {})
            patterns = ['test*.py'] + [p for p in files if p.startswith('test_')]
            if (files and result.get('execution_environment') == environment
                    and selection.get('start_directory') == '.' and selection.get('pattern') in patterns
                    and all(tested.get(p) == sha for p, sha in files.items())):
                tests.append(e['event_id'])
        evidence = [a['id'] for a in artifacts if handoff and a['id'] in handoff['artifact_ids']
                    and a['author'] == worker['id']]
        retained = bool(files) and all(sha and hashes.get(p) == sha and writes.get(p) == sha for p, sha in files.items())
        rows.append({'agent_id': worker['id'], 'assigned_files': expected, 'handoff_files': files,
                     'test_event_ids': tests, 'handoff_artifact_ids': evidence,
                     'unchanged_in_final': retained,
                     'passed': bool(worker['status'] == 'completed' and expected and retained and tests and evidence)})
    groups = [tuple(sorted(r['assigned_files'])) for r in rows if r['assigned_files']]
    passed = (len(rows) == len(assignments) and all(r['passed'] for r in rows)
              and sorted(groups) == sorted(tuple(sorted(g)) for g in assignments))
    return {'passed': passed, 'workers': rows,
            'limitation': 'Checks exact retained worker bytes, recorded tests and handoffs. Lead-modified files require separate review; this is not semantic proof of contribution quality.'}


async def assess(directory, case, task, workspace, runner, store, result):
    events = store.events(result.task_id)
    artifacts = store.records(result.task_id, 'artifact')
    _, manifest, digest = source_snapshot(workspace.root)
    grade = await grade_program(case, workspace, runner)
    workers = worker_evidence(events, store.records(result.task_id, 'agent'), artifacts,
        store.records(result.task_id, 'file_handoff'), manifest, task.context['fixed_file_assignments'],
        task.context['execution_environment'])
    charges = sum((Decimal(str(e['payload']['cost'])) if e['event_type'] == 'MODEL_COMPLETED'
                   else Decimal(str(e['tool_cost'])) for e in events if e['event_type'] in ('MODEL_COMPLETED', 'MODEL_FAILED')), Decimal(0))
    reconciled = charges == Decimal(str(result.cost['external_cost']))
    host = [h for h in store.records(result.task_id, 'host_acceptance') if h['source_snapshot_sha256'] == digest]
    host_passed = bool(host and host[-1]['status'] == 'passed')
    passed = (result.status == 'completed' and result.verified and grade['passed'] is True
              and host_passed and workers['passed'] and store.verify_integrity() and reconciled
              and not result.cost['uncertain_calls'] and not result.cost['budget_overrun'])
    assessment = {'passed': passed, 'framework_status': result.status, 'model_verified': result.verified,
        'host_completion_passed': host_passed, 'source_sha256': digest, 'grade': grade,
        'worker_contributions': workers, 'audit_intact': store.verify_integrity(), 'cost_reconciled': reconciled,
        'accounted_cost_usd': result.cost['external_cost'],
        'model_calls': sum(e['event_type'] == 'MODEL_REQUESTED' for e in events),
        'readme_manual_assessment': 'pending: inspect documented commands and expected output separately',
        'limitations': 'One fixed team with lead-mediated communication; no swarm topology or adaptive delegation claim. Host checks cover the stated behaviors, not arbitrary correctness or README examples.'}
    write(directory / 'acceptance.json', assessment)
    markdown = '# Two-worker programming assessment\n\n**' + ('Automated acceptance passed.' if passed else 'Automated acceptance not established.') + '**\n\n'
    markdown += f'Framework: {result.status}. Independent review: {result.verified}. Host completion: {host_passed}. Separate behavior/tests: {grade["passed"]}.\n\n'
    markdown += f'Worker contributions retained and tested: {workers["passed"]}. Accounted cost: ${result.cost["external_cost"]:.8f}. Model calls: {assessment["model_calls"]}.\n\n'
    markdown += assessment['limitations'] + '\n\nREADME manual assessment: pending.\n'
    for row in workers['workers']:
        markdown += '\n- Worker `' + row['agent_id'] + '`: ' + ', '.join(row['handoff_files']) + f'; contribution checks passed: {row["passed"]}.\n'
    (directory / 'acceptance.md').write_text(markdown, encoding='utf-8')
    (directory / 'acceptance.html').write_text('<!doctype html><meta charset="utf-8"><title>AAWF team assessment</title><style>body{font:17px/1.6 system-ui;max-width:950px;margin:40px auto;padding:20px}</style>' + markdown_html(markdown), encoding='utf-8')
    if passed:
        (directory / 'log-report-verified.zip').write_bytes(source_zip(workspace.root, task.context['execution_environment']))
    return assessment


async def main(args):
    request = json.loads(REQUEST_PATH.read_text(encoding='utf-8'))
    _, _, task, effort = validate_request(request)
    sandbox = sandbox_status(task.context['python_profile'])
    if not sandbox['ready']:
        raise RuntimeError(sandbox['message'])
    environment = sandbox['execution_environment']
    task.context['execution_environment'] = environment
    case = case_for(request)
    directory = args.output.absolute()
    signature = hashlib.sha256(canonical(request).encode()).hexdigest()
    if not args.live:
        directory.mkdir(parents=True, exist_ok=False)
        controls = await fixtures(case, environment)
        write(directory / 'preflight.json', {'request_sha256': signature, 'case_sha256': case.fingerprint(),
              'execution_environment': environment, 'controls': controls, 'api_calls': 0})
        print(json.dumps({'preflight': 'passed', 'controls': len(controls), 'cap_usd': task.budget.max_external_cost,
                          'workers': len(task.fixed_subtasks), 'api_calls': 0}), flush=True)
        return
    preflight = json.loads((directory / 'preflight.json').read_text())
    if (preflight['request_sha256'] != signature or preflight['case_sha256'] != case.fingerprint()
            or preflight['execution_environment'] != environment
            or [r['grade']['host_behavior_pass'] for r in preflight['controls']] != [True, False, False, False]):
        raise ValueError('Current request, checks and environment require matching successful preflight')
    if any((directory / name).exists() for name in ('live-started.json', 'trace.sqlite', 'files')):
        raise ValueError('Live run already attempted or workspace exists; inspect/resume it explicitly, never overwrite it')
    settings = openai_settings(argparse.Namespace(env_file=None, model=None, input_price=None, output_price=None, reasoning_effort=effort))
    with (directory / 'live-started.json').open('x', encoding='utf-8') as stream:
        json.dump({'cap_usd': task.budget.max_external_cost, 'automatic_repeat': False}, stream)
    write(directory / 'request.json', request)
    write(directory / 'task.json', asdict(task))
    write(directory / 'provider.json', {k: v for k, v in settings.items() if k != 'api_key'})
    workspace = FileWorkspace(directory / 'files')
    runner = DockerPython(workspace, environment['image_id'], environment)
    store = Store(directory / 'trace.sqlite')
    c = Controller(task, OpenAIProvider(**settings), store, Registry(workspace.tools() + runner.tools()))
    enable_program_workflow(c, workspace)
    try:
        job = asyncio.create_task(c.run())
        while not job.done():
            await asyncio.wait({job}, timeout=15)
            if c.root_id:
                print(json.dumps({'progress': c.ledger.totals(c.root_id), 'agents': [
                    {'role': a.role, 'status': a.status, 'turns': a.turns_used} for a in c.agents.values()]}), flush=True)
        result = job.result()
        write(directory / 'result.json', result.to_dict())
        assessment = await assess(directory, case, task, workspace, runner, store, result)
        print(json.dumps({k: assessment[k] for k in ('passed', 'framework_status', 'accounted_cost_usd', 'model_calls')}), flush=True)
    finally:
        if c.root_id:
            write(directory / 'usage.json', c.ledger.totals(c.root_id))
        try:
            export_trace(store, c.id, directory / 'trace.html')
        finally:
            store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('runs/log_report_team'))
    parser.add_argument('--live', action='store_true', help='Spend API credit on one run after successful free preflight')
    asyncio.run(main(parser.parse_args()))
