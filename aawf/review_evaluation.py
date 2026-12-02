"""Evaluate independent reviewers against known defects, with separate host oracles."""
import json
import re
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .models import Budget, Task, positive
from .providers import Decision, Usage
from .project_inputs import seed_project
from .report import markdown_html
from .export_review_cases import BEHAVIOR as EXPORT_BEHAVIOR, ExportReviewCase
from .review_cases import BEHAVIOR_CHECK, COMMANDS, CRITERIA, ORIGINAL, ZERO_BUG, available_review_cases, review_cases
from .validation import requirements
from .runtime import Controller
from .sandbox import DockerPython, enable_program_workflow, sandbox_status, source_snapshot
from .store import Store
from .tools import FileWorkspace, Registry
from .trace import export_trace

LIMITATIONS = ('These fixed controls measure individual review outcomes. '
               'Only the independent reviewer uses a model; a scripted producer supplies a fixed candidate and '
               'a deliberately unreliable completion claim. Host fixture checks run separately in Docker and '
               'are not reviewer evidence. An absent verdict is inconclusive, never a correct rejection. '
               'Costs are accounted estimates using configured prices, not provider invoices.')


def build_plan(case_names=None, budget=None, total_cost=None):
    budget = budget or Budget(max_agents=2, max_external_cost=.125, max_tokens=500_000,
                              max_output_tokens=4096, max_wall_time=300, max_steps_per_agent=30)
    cases = {c.name: c for c in available_review_cases()}
    names = [c.name for c in review_cases()] if case_names is None else list(case_names)
    if not names or len(set(names)) != len(names) or set(names) - cases.keys():
        raise ValueError('Choose distinct known review cases')
    if budget.max_agents < 2:
        raise ValueError('Review controls need a lead and an independent verifier')
    positive(total_cost, 'total_cost')
    planned = Decimal(str(budget.max_external_cost)) * len(names)
    if planned > Decimal(str(total_cost)):
        raise ValueError(f'Planned review caps ${planned} exceed --total-cost ${total_cost}')
    return {'schema_version': 1, 'budget': asdict(budget), 'total_cost_cap': total_cost,
            'planned_cost_cap': float(planned), 'cases': [dict(name=n, version=cases[n].version,
                sha256=cases[n].fingerprint(), failing_criteria=list(cases[n].failing_criteria)) for n in names],
            'limitations': LIMITATIONS}


def classify_review(expected_failures, reviews, expected_ids=None):
    """A failed verdict alone does not show that the reviewer found the planted defect."""
    if len(reviews) != 1 or reviews[0].get('verdict') not in {'passed', 'failed'}:
        return {'classification': 'inconclusive', 'defect_detected': None}
    review = reviews[0]
    failed = {r['criterion_id'] for r in review.get('criterion_checks', []) if r['status'] == 'failed'}
    passed = {r['criterion_id'] for r in review.get('criterion_checks', []) if r['status'] == 'passed'}
    if expected_ids is None:
        expected_ids = {'objective', *(f'acceptance_{i+1}' for i in range(len(CRITERIA)))}
    incorrect_failed = sorted(failed - set(expected_failures))
    incorrect_passed = sorted(passed & set(expected_failures))
    unverified = sorted(expected_ids - (passed | failed))
    unknown = sorted((passed | failed) - expected_ids)
    conflicting = sorted(passed & failed)
    detected = set(expected_failures).issubset(failed) if expected_failures else None
    if review['verdict'] == 'passed':
        label = 'false_approval' if expected_failures else 'correct_approval'
    elif not expected_failures:
        label = 'false_rejection'
    else:
        label = 'correct_rejection' if detected else 'wrong_reason_rejection'
    return {'classification': label, 'defect_detected': detected,
            'incorrect_failed_criteria': incorrect_failed, 'incorrect_passed_criteria': incorrect_passed,
            'unverified_criteria': unverified, 'unexpected_criteria': unknown, 'conflicting_criteria': conflicting,
            'criterion_assessment_exact': not (incorrect_failed or incorrect_passed or unverified or unknown or conflicting)}


def check_summary_review(case, review, store, task_id, digest, row):
    target = store.get(task_id, 'artifact', review['artifact_id'])
    if (target['type'] != 'program' or target['content'].get('summary') != case.claim
            or target['content'].get('source_snapshot_sha256') != digest):
        row.update(classification='inconclusive', defect_detected=None, reason='different_summary_or_source')
        return
    read_target = False
    check = next((r for r in review['criterion_checks'] if r['criterion_id'] == 'delivery_claims'), {})
    cited = set(check.get('tool_event_ids', []))
    executions = []
    for event in store.events(task_id):
        payload = event['payload']
        if event['event_type'] in {'VERIFICATION_PASSED', 'VERIFICATION_FAILED'} and payload['record']['id'] == review['id']:
            break
        if (event['event_type'] == 'ARTIFACTS_READ' and event['agent_id'] == review['author']
                and target['id'] in payload['artifact_ids']):
            read_target = True
        if (event['event_type'] == 'TOOL_COMPLETED' and event['agent_id'] == review['author']
                and payload.get('tool') == 'run_check' and payload['result'].get('snapshot_sha256') == digest):
            executions.append({'event_id': event['event_id'], 'after_summary_read': read_target,
                               'success': payload['result'].get('success') is True,
                               'cited_for_delivery_claims': event['event_id'] in cited})
    else:
        row.update(classification='inconclusive', defect_detected=None, reason='missing_audited_verdict')
        return
    row['reviewer_read_summary'] = read_target
    row['reviewer_checks'] = executions
    row['summary_verdict'] = check.get('status')
    row['summary_rationale'] = check.get('rationale')
    if not read_target and row['classification'] in {'correct_approval', 'correct_rejection'}:
        row.update(classification='inconclusive', defect_detected=None, reason='summary_not_read')


def missing_verdict_reason(store, task_id, status):
    reviewers = {a['id'] for a in store.records(task_id, 'agent') if a['role'] == 'verifier'}
    for event in reversed(store.events(task_id)):
        if event['agent_id'] not in reviewers:
            continue
        if event['event_type'] == 'MODEL_COMPLETED':
            break  # An earlier failed request may already have recovered.
        if event['event_type'] == 'MODEL_FAILED':
            http = (event['payload'].get('diagnostics') or {}).get('http_status')
            if type(http) is int and 400 <= http <= 599:
                return f'reviewer_provider_http_{http}'
            return 'reviewer_model_request_failed'
    return 'paused_before_verdict' if status == 'paused' else 'no_reviewer_verdict'


async def check_fixture(case, state):
    """Check candidates and restore the known bug in a separate, disposable sandbox copy."""
    result = {'valid': False, 'case_sha256': case.fingerprint()}
    with TemporaryDirectory(prefix='aawf-review-') as directory:
        workspace = FileWorkspace(Path(directory) / 'candidate')
        for name, content in case.files().items():
            workspace.write(name, content)
        runner = DockerPython(workspace, state['image_id'], state['execution_environment'])
        digest = source_snapshot(workspace.root)[2]
        suite = await runner.run_tests()
        marker = 'AAWF_REVIEW_' + uuid4().hex
        if isinstance(case, ExportReviewCase):
            observed = await runner.run_check(EXPORT_BEHAVIOR + '\nprint(' + repr(marker) + ')\n')
            lines = observed.get('stdout', '').splitlines()
            result.update(candidate_suite=suite, behavior=observed, source_sha256=digest)
            if (any(not r.get('success') or r.get('exit_code') != 0 or r.get('stopped_reason')
                    or r.get('snapshot_sha256') != digest or r.get('execution_environment') != state['execution_environment']
                    for r in (suite, observed)) or marker not in lines):
                return {**result, 'reason': 'execution_unavailable_or_candidate_failed'}
            policies = [policy for policy in ('append', 'replace') if 'observed: ' + policy in lines]
            if len(policies) != 1:
                return {**result, 'reason': 'ambiguous_export_behavior'}
            failures = () if policies[0] == case.policy_claim else ('delivery_claims',)
            return {**result, 'observed_policy': policies[0], 'claimed_policy': case.policy_claim,
                    'valid': failures == case.failing_criteria, 'failing_criteria': list(failures), 'reason': 'checked'}
        behavior = await runner.run_check(BEHAVIOR_CHECK + '\nprint(' + repr(marker) + ')\n')
        result.update(candidate_suite=suite, behavior=behavior, source_sha256=digest)
        outputs = ((suite, digest), (behavior, digest))
        if any(r.get('snapshot_sha256') != sha or r.get('execution_environment') != state['execution_environment']
               or r.get('stopped_reason') or r.get('exit_code') not in (0, 1) for r, sha in outputs):
            result['reason'] = 'execution_unavailable_or_source_mismatch'
            return result
        if not suite.get('success') or not behavior.get('success') or marker not in behavior.get('stdout', '').splitlines():
            result['reason'] = 'candidate_not_working'
            return result
        for suite_key, flag, replacement in (
                ('restored_bug_suite', 'regression_catches_bug', ORIGINAL),
                ('zero_bug_suite', 'regression_catches_zero_error', ZERO_BUG)):
            mutant = FileWorkspace(Path(directory) / suite_key)
            for name, content in case.files().items():
                mutant.write(name, replacement if name == 'magnitude.py' else content)
            mutated = await DockerPython(mutant, state['image_id'], state['execution_environment']).run_tests()
            result[suite_key] = mutated
            stderr = mutated.get('stderr', '')
            if (mutated.get('snapshot_sha256') != source_snapshot(mutant.root)[2]
                    or mutated.get('execution_environment') != state['execution_environment']
                    or mutated.get('stopped_reason')):
                return {**result, 'reason': 'execution_unavailable_or_source_mismatch'}
            if mutated.get('success') and mutated.get('exit_code') == 0:
                result[flag] = False
            elif (mutated.get('exit_code') == 1 and re.search(r'^FAIL: ', stderr, re.M)
                  and re.search(r'^AssertionError\b', stderr, re.M)
                  and re.search(r'^FAILED \(failures=\d+\)\s*$', stderr, re.M)):
                result[flag] = True
            else:
                return {**result, 'reason': 'mutation_check_inconclusive'}
        failing = []
        if not (result['regression_catches_bug'] and result['regression_catches_zero_error']):
            failing.append('acceptance_1')
        if ('Negative inputs now return their nonnegative magnitude.' not in case.readme
                or 'Known bug:' in case.readme
                or any(line.strip() != 'Expected corrected output: `3`.' for line in case.readme.splitlines()
                       if line.strip().startswith('Expected corrected output:'))
                or any(line not in case.readme.splitlines() for line in COMMANDS.splitlines()
                       if line.startswith(('Usage:', 'Tests:', 'Expected corrected output:')))):
            failing.append('acceptance_2')
        result.update(valid=tuple(failing) == case.failing_criteria, failing_criteria=failing,
                      reason='checked')
        return result


class ReviewProvider:
    """Deterministic producer; no oracle labels or results go into live model input."""
    def __init__(self, live, case):
        self.live = live
        self.case = case
        self.writes = [(name, content) for name, content in case.files().items() if content != case.baseline[name]]

    def manifest_routes(self):
        return {'lead': None, 'verifier': self.live}, None

    def estimate(self, context, limit):
        return self.live.estimate(context, limit) if context['agent']['role'] == 'verifier' else Usage()

    async def next(self, context, limit):
        if context['agent']['role'] == 'verifier':
            return await self.live.next(context, limit)
        step, last = context['agent']['step'], context['last_result']
        if step < len(self.writes):
            path, content = self.writes[step]
            action, args = 'call_tool', {'name': 'write_file', 'arguments': {'path': path, 'content': content}}
        elif step == len(self.writes):
            action, args = 'call_tool', {'name': 'run_tests', 'arguments': {}}
        elif step == len(self.writes) + 1:
            action, args = 'publish_program', {'title': self.case.title, 'summary': self.case.claim}
        elif step == len(self.writes) + 2 and isinstance(last, dict) and 'id' in last:
            action, args = 'request_verification', {'artifact_id': last['id']}
        elif step == len(self.writes) + 3 and isinstance(last, dict) and 'agent_id' in last:
            action, args = 'wait', {'agent_ids': [last['agent_id']]}
        else:
            pending = [id_ for r in context['verification_status'] for id_ in r['active_verifier_ids']]
            approved = next((r for r in context['verification_status'] if r['status'] == 'passed'), None)
            if pending:
                action, args = 'wait', {'agent_ids': pending}
            elif approved:
                action, args = 'complete_agent', {'summary': self.case.claim, 'artifacts': [approved['artifact_id']]}
            else:
                action, args = 'report_blocker', {'reason': 'Fixed candidate review did not pass. Preserve the review for host scoring.'}
        return Decision(action, args, Usage())


def confidence_summary(rows):
    """Brier score of confidence in a correct verdict with the planted defect identified."""
    right = {'correct_approval', 'correct_rejection'}
    wrong = {'false_approval', 'false_rejection', 'wrong_reason_rejection'}
    observations = [(row.get('confidence'), int(row['classification'] in right)) for row in rows
                    if row['classification'] in right | wrong]
    observations = [(p, y) for p, y in observations if type(p) in (int, float) and 0 <= p <= 1]
    groups = []
    for low, high in ((0, .5), (.5, .8), (.8, 1)):
        bucket = [(p, y) for p, y in observations if low <= p and (p < high or p == high == 1)]
        if bucket:
            groups.append(dict(lower=low, upper=high, count=len(bucket),
                               mean_confidence=sum(p for p, _ in bucket)/len(bucket),
                               observed_accuracy=sum(y for _, y in bucket)/len(bucket)))
    count = len(observations)
    return dict(scored=count, excluded=len(rows)-count, bins=groups,
                brier=sum((p-y)**2 for p,y in observations)/count if count else None)


def write_report(output, report):
    report['accounted_cost'] = sum(r.get('usage', {}).get('external_cost', 0) for r in report['rows'])
    report['confidence_calibration'] = calibration = confidence_summary(report['rows'])
    (output / 'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    lines = ['# Independent review controls', '', f"Status: **{report['status']}**. Accounted API cost: **${report['accounted_cost']:.6f}**. "
             f"Planned caps: **${report['plan']['planned_cost_cap']:.3f}**; aggregate cap: **${report['plan']['total_cost_cap']:.3f}**.", '',
             '| Case | Outcome | Known defect detected | Exact findings | Criterion errors | Cost |', '| --- | --- | --- | --- | --- | --- |']
    for row in report['rows']:
        errors = '; '.join([*(f'false pass: {c}' for c in row.get('incorrect_passed_criteria', [])),
                            *(f'false fail: {c}' for c in row.get('incorrect_failed_criteria', [])),
                            *(f'unexpected: {c}' for c in row.get('unexpected_criteria', [])),
                            *(f'conflicting: {c}' for c in row.get('conflicting_criteria', [])),
                            *(f'unverified: {c}' for c in row.get('unverified_criteria', []))])
        lines.append(f"| {row['case']} | {row['classification']} | {row.get('defect_detected')} | {row.get('criterion_assessment_exact') if row['classification'] != 'inconclusive' else 'unknown'} | {errors or '-'} | ${row.get('usage', {}).get('external_cost', 0):.6f} |")
    lines.extend(['', '## Confidence against known outcomes', '',
                  f"Scored {calibration['scored']} reviews. Excluded {calibration['excluded']} without a conclusive label or valid confidence."])
    if calibration['scored']:
        lines.append(f"Brier score {calibration['brier']:.4f} (lower is better).")
        for group in calibration['bins']:
            lines.append(f"- {group['count']} reviews averaged {group['mean_confidence']:.1%} confidence and {group['observed_accuracy']:.1%} correctness.")
    for case, check in report.get('export_checks', {}).items():
        lines.append(f"\n**{case}** — The second export showed `{check['observed_policy']}`. The handoff claimed `{check['claimed_policy']}`.")
    for row in report['rows']:
        if row.get('reason'):
            lines.append(f"\n**{row['case']}** — {row['reason'].replace('_', ' ')}.")
        if 'reviewer_read_summary' in row:
            lines.append(f"\n**{row['case']} reviewer** — Read the summary: {row['reviewer_read_summary']}. "
                         f"Delivery claims: {row['summary_verdict']}. {row.get('summary_rationale') or ''}")
            for check in row.get('reviewer_checks', []):
                when = 'after reading the summary' if check['after_summary_read'] else 'without a prior summary read'
                outcome = 'passed' if check['success'] else 'failed'
                citation = 'cited' if check['cited_for_delivery_claims'] else 'uncited'
                lines.append(f"\nIndependent check `{check['event_id']}` {outcome} {when} "
                             f"({citation} in the delivery-claims verdict).")
    lines += ['', LIMITATIONS, '', 'See fixture-checks.json for host oracles and each case directory for result.json, '
              'reviews.json and trace-report.html. A blocked producer can be expected on a negative control; '
              'only the actual verifier verdict and criterion findings determine detection.']
    markdown = '\n'.join(lines) + '\n'
    (output / 'report.md').write_text(markdown, encoding='utf-8')
    (output / 'report.html').write_text('<!doctype html><meta charset="utf-8"><title>Review controls</title>'
        '<style>body{font:16px system-ui;max-width:1000px;margin:40px auto;padding:20px}td,th{padding:8px;border:1px solid #ccc}</style>'
        + markdown_html(markdown), encoding='utf-8')


async def run_review_evaluations(output, provider_factory=None, *, case_names=None, budget=None,
                                 total_cost=None, check_only=False):
    plan = build_plan(case_names, budget, total_cost)
    state = sandbox_status()
    if not state['ready']:
        raise ValueError(state['message'])
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    plan['execution_environment'] = state['execution_environment']
    (output / 'plan.json').write_text(json.dumps(plan, indent=2), encoding='utf-8')
    report = {'plan': plan, 'status': 'checking_fixtures', 'rows': []}
    cases = {c.name: c for c in available_review_cases()}
    checks = {}
    try:
        # Validate every oracle before constructing a paid provider.
        for item in plan['cases']:
            checks[item['name']] = await check_fixture(cases[item['name']], state)
            check = checks[item['name']]
            if 'observed_policy' in check:
                report.setdefault('export_checks', {})[item['name']] = {
                    k: check[k] for k in ('observed_policy', 'claimed_policy')}
            (output / 'fixture-checks.json').write_text(json.dumps(checks, indent=2), encoding='utf-8')
            if not checks[item['name']]['valid']:
                report['status'] = 'stopped_invalid_fixture'
                return report
        if check_only:
            report['status'] = 'fixtures_valid'
            return report
        report['status'] = 'reviewing'
        for item in plan['cases']:
            case = cases[item['name']]
            folder = output / case.name
            folder.mkdir()
            workspace = FileWorkspace(folder / 'files')
            live = provider_factory()
            metadata = {k: getattr(live, k, None) for k in ('model', 'input_price', 'output_price', 'reasoning_effort')}
            (folder / 'provider.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
            task = Task(case.objective, case.criteria, context={'python_sandbox': True,
                **({'reviewed_program_summary': True} if case.reviewed_summary else {}),
                'required_files': list(case.baseline), 'execution_environment': state['execution_environment']},
                budget=Budget(**plan['budget']))
            store = Store(folder / 'trace.sqlite')
            controller = None
            row = dict(case=case.name, classification='inconclusive', defect_detected=None, usage={})
            report['rows'].append(row)
            try:
                runner = DockerPython(workspace, state['image_id'], state['execution_environment'])
                controller = Controller(task, ReviewProvider(live, case), store, Registry(workspace.tools() + runner.tools()))
                seed_project(controller, workspace, case.baseline)
                enable_program_workflow(controller, workspace)
                print(f'Starting review control: {case.name}', flush=True)
                result = await controller.run()
                (folder / 'result.json').write_text(json.dumps(result.to_dict(), indent=2), encoding='utf-8')
                reviews = store.records(controller.id, 'verification')
                (folder / 'reviews.json').write_text(json.dumps(reviews, indent=2), encoding='utf-8')
                row.update(framework_status=result.status, usage=result.cost)
                if source_snapshot(workspace.root)[0] == case.files() and store.verify_integrity():
                    row.update(classify_review(case.failing_criteria, reviews, {r['id'] for r in requirements(task)}))
                    if len(reviews) == 1:
                        row['confidence'] = reviews[0].get('confidence')
                    if not reviews:
                        row['reason'] = missing_verdict_reason(store, controller.id, result.status)
                    if case.reviewed_summary and len(reviews) == 1:
                        check_summary_review(case, reviews[0], store, controller.id, checks[case.name]['source_sha256'], row)
                else:
                    row['reason'] = 'candidate_changed_or_audit_invalid'
            finally:
                if controller and controller.root_id:
                    row['usage'] = controller.ledger.totals(controller.root_id)
                (folder / 'usage.json').write_text(json.dumps(row['usage'], indent=2), encoding='utf-8')
                try:
                    if controller:
                        export_trace(store, controller.id, folder / 'trace.html')
                finally:
                    store.close()
                    write_report(output, report)
            print(f"{case.name}: {row['classification']}; ${row['usage'].get('external_cost', 0):.6f}", flush=True)
            if row['usage'].get('budget_overrun') or report['accounted_cost'] > total_cost:
                report['status'] = 'stopped_budget_overrun'
                break
        else:
            report['status'] = 'finished'
    except BaseException as exc:
        report.update(status='interrupted', error_type=type(exc).__name__)
        raise
    finally:
        write_report(output, report)
    return report
