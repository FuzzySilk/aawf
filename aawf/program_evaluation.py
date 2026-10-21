"""Paired live programming evaluations; grading never executes source on the host."""
import csv
import hashlib
import json
from dataclasses import asdict, replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from time import monotonic
from uuid import uuid4

from .models import Budget, Features, Task, positive
from .program_cases import program_cases
from .report import markdown_html
from .runtime import Controller
from .sandbox import DockerPython, enable_program_workflow, sandbox_status, source_snapshot
from .store import Store
from .tools import FileWorkspace, Registry
from .trace import export_trace

MODES = ('single', 'fixed', 'adaptive')
LIMITATIONS = ('A small pilot cannot establish multi-agent superiority. Single mode has no independent '
              'verifier; fixed and adaptive modes pay for review from the same per-run cap. '
              'Host checks run after agents stop, in identical offline Docker sandboxes, and are not '
              'fed back for repair. They cover specified examples, not all semantic correctness or '
              'README quality. Worker activity is not proof of useful delegation. Unknown API usage '
              'is conservatively charged by the controller; costs use configured prices, not invoices.')


def make_program_task(case, mode, budget):
    features = Features(mode=mode, verification=mode != 'single', peer_messaging=mode != 'fixed')
    context = {'python_sandbox': True, 'required_files': list(case.required_files)}
    if mode == 'fixed' and case.fixed_files:
        context['fixed_file_assignments'] = [list(paths) for paths in case.fixed_files]
    return Task(case.objective, case.criteria,
                context=context,
                budget=replace(budget, max_agents=1) if mode == 'single' else budget,
                features=features, require_verification=mode != 'single',
                fixed_subtasks=case.fixed_subtasks if mode == 'fixed' else ())


def build_plan(case_names=None, modes=None, repetitions=1, budget=None, total_cost=None):
    budget = budget or Budget(max_external_cost=1, max_tokens=1_200_000, max_wall_time=600,
                              max_steps_per_agent=80)
    cases = program_cases()
    names = [c.name for c in cases] if case_names is None else list(case_names)
    modes = list(MODES if modes is None else modes)
    if not names or len(set(names)) != len(names) or set(names) - {c.name for c in cases}:
        raise ValueError('Choose distinct known programming cases')
    if not modes or len(set(modes)) != len(modes) or set(modes) - set(MODES):
        raise ValueError('Choose distinct modes: single, fixed, adaptive')
    if type(repetitions) is not int or repetitions < 1:
        raise ValueError('repetitions must be a positive integer')
    if ('fixed' in modes and budget.max_agents < 5) or ('adaptive' in modes and budget.max_agents < 2):
        raise ValueError('Fixed mode needs 5 lifetime slots; adaptive needs at least 2 for review')
    positive(total_cost, 'total_cost')
    planned = Decimal(str(budget.max_external_cost)) * len(names) * len(modes) * repetitions
    if planned > Decimal(str(total_cost)):
        raise ValueError(f'Planned caps total ${planned}; exceeds --total-cost ${total_cost}')
    selected = [next(c for c in cases if c.name == name) for name in names]
    cells = []
    for case in selected:
        for repetition in range(repetitions):
            offset = repetition % len(modes)
            for mode in modes[offset:] + modes[:offset]:
                cells.append({'case': case.name, 'mode': mode, 'repetition': repetition + 1,
                              'directory': f'{case.name}_r{repetition + 1}_{mode}'})
    return {'schema_version': 1, 'budget': asdict(budget), 'total_cost_cap': total_cost,
            'planned_cost_cap': float(planned), 'cells': cells,
            'cases': [{'name': c.name, 'version': c.version, 'sha256': c.fingerprint(),
                       'check_sha256': hashlib.sha256(c.checks.encode()).hexdigest()} for c in selected],
            'limitations': LIMITATIONS}


async def grade_program(case, workspace, runner):
    start = monotonic()
    grade = {'passed': None, 'producer_suite_pass': None, 'host_behavior_pass': None, 'category': None,
             'stage': 'source_snapshot', 'check_sha256': hashlib.sha256(case.checks.encode()).hexdigest()}
    try:
        files, _, digest = source_snapshot(workspace.root)
        grade['source_sha256'] = digest
        missing = [name for name in case.required_files if not files.get(name, '').strip()]
        if missing:
            grade.update(passed=False, category='missing_required_files', missing=missing)
        else:
            grade['stage'] = 'producer_suite'
            suite = await runner.run_tests()
            grade['producer_suite'] = suite
            grade['producer_suite_pass'] = bool(suite.get('success'))
            grade['stage'] = 'host_checks'
            marker = 'AAWF_ACCEPTANCE_' + uuid4().hex
            checks = await runner.run_check(case.checks + '\nprint(' + repr(marker) + ')\n')
            grade.update(producer_suite=suite, host_checks=checks)
            grade['stage'] = 'source_binding'
            if (source_snapshot(workspace.root)[2] != digest or
                    any(r.get('snapshot_sha256') != digest for r in (suite, checks))):
                grade['category'] = 'source_changed_during_grading'
            else:
                grade['host_behavior_pass'] = bool(checks.get('success') and marker in checks.get('stdout', '').splitlines())
                grade['passed'] = grade['producer_suite_pass'] and grade['host_behavior_pass']
                grade['category'] = 'passed' if grade['passed'] else 'acceptance_failed'
            grade['stage'] = 'finished'
    except (ValueError, OSError, RuntimeError) as exc:
        grade.update(category='grading_unavailable', error_type=type(exc).__name__)
    grade['elapsed_seconds'] = monotonic() - start
    return grade


def write_report(output, report):
    (output / 'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    rows = report['rows']
    with (output / 'results.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else ['case', 'mode'])
        writer.writeheader()
        writer.writerows(rows)
    lines = ['# Programming comparison', '', f"Experiment status: **{report['status']}**.", '',
             f"Accounted API cost so far: **${sum(r['external_cost'] for r in rows):.6f}**; "
             f"authorized cap: **${report['plan']['total_cost_cap']:.2f}**.", '',
             '| Case / mode | Framework | Producer tests | Host behavior | Acceptance | Cost | Seconds | Agents / workers |',
             '| --- | --- | --- | --- | --- | --- | --- | --- |']
    for row in rows:
        labels = {True: 'pass', False: 'fail', None: 'unavailable'}
        passed = labels[row['automated_acceptance_pass']]
        lines.append(f"| {row['case']} / {row['mode']} | {row['framework_status']} | "
                     f"{labels[row.get('producer_suite_pass')]} | {labels[row.get('host_behavior_pass')]} | {passed} | "
                     f"${row['external_cost']:.6f} | {row['wall_clock_seconds']:.1f} | "
                     f"{row['agents_used']} / {row['workers_created']} |")
    lines += ['', '## How to inspect results', '',
              'Each run directory contains files/ (the actual program), result.json, acceptance.json, '
              'trace.html and trace-report.html / trace-report.md. The trace report contains the '
              'lead summary, worker deliverables and independent reviews. Plan fingerprints identify '
              'the task and host checks; the source hash identifies the graded output.', '',
              '## Interpretation and limits', '', LIMITATIONS, '',
              'A host-check pass on a paused/blocked run does not make the framework run completed. '
              'A verified run failing host checks is an observed approval discrepancy, not an '
              'estimated population false-approval rate. Documentation still needs human review.']
    if report.get('error_type'):
        lines += ['', f"Stopped on {report['error_type']}; inspect the saved trace before any continuation."]
    if report.get('accounting_note'):
        lines += ['', report['accounting_note']]
    markdown = '\n'.join(lines) + '\n'
    (output / 'report.md').write_text(markdown, encoding='utf-8')
    (output / 'report.html').write_text('<!doctype html><meta charset="utf-8"><title>AAWF comparison</title>'
        '<style>body{font:16px system-ui;max-width:1100px;margin:40px auto;padding:20px;line-height:1.5}'
        'table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:8px}</style>' + markdown_html(markdown), encoding='utf-8')


async def run_program_evaluations(output, provider_factory, *, case_names=None, modes=None,
                                  repetitions=1, budget=None, total_cost=None):
    plan = build_plan(case_names, modes, repetitions, budget, total_cost)
    state = sandbox_status()
    if not state['ready']:
        raise ValueError(state['message'])
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    plan.update(created_at=datetime.now(timezone.utc).isoformat(), image_id=state['image_id'])
    (output / 'plan.json').write_text(json.dumps(plan, indent=2), encoding='utf-8')
    report = {'plan': plan, 'status': 'running', 'rows': []}
    write_report(output, report)
    cases = {c.name: c for c in program_cases()}
    try:
        for cell in plan['cells']:
            case = cases[cell['case']]
            folder = output / cell['directory']
            folder.mkdir()
            workspace = FileWorkspace(folder / 'files')
            for name, content in case.seed_files.items():
                workspace.write(name, content)
            runner = DockerPython(workspace, state['image_id'])
            provider = provider_factory()
            # Only explicitly allowlisted metadata: never serialize provider credentials/state.
            metadata = {k: getattr(provider, k, None) for k in
                        ('model', 'input_price', 'output_price', 'reasoning_effort')}
            if 'provider' in report and report['provider'] != metadata:
                raise ValueError('Provider model/settings must remain identical across comparison cells')
            report['provider'] = metadata
            (folder / 'provider.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
            task = make_program_task(case, cell['mode'], Budget(**plan['budget']))
            store = Store(folder / 'trace.sqlite')
            try:
                controller = Controller(task, provider, store, Registry(workspace.tools() + runner.tools()))
                enable_program_workflow(controller, workspace)
                print(f"Starting {cell['directory']} (cap ${task.budget.max_external_cost:.2f})", flush=True)
                try:
                    result = await controller.run()
                except BaseException:
                    (folder / 'interrupted-usage.json').write_text(
                        json.dumps(controller.ledger.totals(controller.root_id) if controller.root_id else {}, indent=2), encoding='utf-8')
                    raise
                finally:
                    # Export even if the controller raises; no automatic replay of ambiguous actions.
                    export_trace(store, controller.id, folder / 'trace.html')
                (folder / 'result.json').write_text(json.dumps(result.to_dict(), indent=2), encoding='utf-8')
                grade = await grade_program(case, workspace, runner)
                (folder / 'acceptance.json').write_text(json.dumps(grade, indent=2), encoding='utf-8')
                workers = [a for a in controller.agents.values() if a.role == 'worker']
                worker_ids = {a.id for a in workers}
                events = store.events(result.task_id)
                row = {**cell, 'task_id': result.task_id, 'framework_status': result.status,
                       'framework_verified': result.verified, 'automated_acceptance_pass': grade['passed'],
                       'producer_suite_pass': grade.get('producer_suite_pass'), 'host_behavior_pass': grade.get('host_behavior_pass'),
                       'automated_success': result.status == 'completed' and grade['passed'] is True,
                       'verified_but_checks_failed': result.verified and grade['passed'] is False,
                       'external_cost': result.cost['external_cost'], 'total_tokens': result.cost['total_tokens'],
                       'uncertain_calls': result.cost['uncertain_calls'],
                       'wall_clock_seconds': result.elapsed_time, 'grading_seconds': grade['elapsed_seconds'],
                       'agents_used': result.agents_used, 'workers_created': len(workers),
                       'workers_completed': sum(a.status == 'completed' for a in workers),
                       'worker_file_actions': sum(e['agent_id'] in worker_ids and e['event_type'] == 'TOOL_COMPLETED'
                           and e['payload'].get('tool') in {'write_file', 'edit_file'} for e in events),
                       'worker_artifacts': sum(e['agent_id'] in worker_ids and e['event_type'] == 'ARTIFACT_CREATED' for e in events),
                       'source_sha256': grade.get('source_sha256'), 'grading_category': grade['category']}
                report['rows'].append(row)
                write_report(output, report)
                print(f"Finished {cell['directory']}: {result.status}; acceptance={grade['passed']}; "
                      f"${row['external_cost']:.6f}", flush=True)
                if result.cost.get('budget_overrun') or sum(r['external_cost'] for r in report['rows']) > total_cost:
                    report['status'] = 'stopped_budget_overrun'
                    break
                if grade['passed'] is None:
                    report['status'] = 'stopped_grading_unavailable'
                    break
            finally:
                store.close()
        else:
            report['status'] = 'finished'
    except BaseException as exc:
        report.update(status='interrupted', error_type=type(exc).__name__)
        # A partial row total excludes the interrupted cell: explicitly disclose this.
        report['accounting_note'] = 'Interrupted cell usage may only be in trace.sqlite; reconcile before further spending.'
        raise
    finally:
        write_report(output, report)
    return report
