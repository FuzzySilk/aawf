"""Two-worker CSV interface trial. Default runs the free Docker controls."""
import argparse
import asyncio
import json
import re
from pathlib import Path

from aawf.acceptance_profiles import CUSTOMER_CSV_CHECKS, CUSTOMER_CSV_COLUMNS
from aawf.cli import add_openai_options
from aawf.gui import validate_request
from aawf.report import markdown_html
from aawf.sandbox import sandbox_status
from examples import todo_debug_team as team
from examples.programming_scorecard import markdown, scorecard


IMPLEMENT = 'Implement the customer export in task_csv.py. Own only that file.'
INVESTIGATE = 'Interpret the customer interface sheet and write regression coverage in test_layout.py. Own only that file.'
BRIEF = 'Customer interface sheet, in required left-to-right order (CSV heading = source key): ' + ', '.join(
    f'{label} = {key}' for label, key in CUSTOMER_CSV_COLUMNS) + '. Header spelling and capitalization are exact.'
OBJECTIVE = ('Finish export_tasks(path, records) in task_csv.py for a customer importer. Each record has string '
    'id, title and queue fields. Write UTF-8 CSV, with a header even for empty input. Keep input row order and '
    'support commas, quotes and Unicode in values. The current generic layout is provisional. The regression '
    'investigator has the customer interface sheet. Choose how to coordinate and exchange what you need. '
    'Retain the public smoke test. Lead: integrate both handoffs, run the suite and obtain independent review.')
TEMPLATE = '''import csv

COLUMNS = {columns!r}


def export_tasks(path, records):
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([label for label, key in COLUMNS])
        writer.writerows([record[key] for label, key in COLUMNS] for record in records)
'''
SEED = TEMPLATE.format(columns=(('id','id'), ('title','title'), ('queue','queue')))
REFERENCE = TEMPLATE.format(columns=CUSTOMER_CSV_COLUMNS)
SMOKE = '''import csv
import tempfile
import unittest
from pathlib import Path
from task_csv import export_tasks


class ExportSmoke(unittest.TestCase):
    def test_one_record(self):
        record = {"id":"007", "title":"Call, then file", "queue":"North"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "example.csv"
            export_tasks(path, [record])
            with path.open(encoding="utf-8", newline="") as stream:
                header, row = list(csv.reader(stream))
            self.assertEqual(len(header), 3)
            self.assertCountEqual(row, record.values())
'''


def request(cap):
    return {**team.request(cap), 'request_id':'customer-csv-team', 'objective':OBJECTIVE,
            'fixed_subtasks':[IMPLEMENT, INVESTIGATE], 'fixed_file_assignments':[['task_csv.py'], ['test_layout.py']],
            'worker_briefs':[{'worker': 2, 'text': BRIEF, 'share_with_verifiers': True}],
            'required_files':['task_csv.py', 'test_layout.py', 'test_smoke.py'], 'acceptance_profile':'customer_csv_v1',
            'acceptance':['Match the customer sheet exactly for header names, order and values.',
                'Keep the public test and add executable customer-layout regression coverage.',
                'Return both worker contributions and independently verify the exact final source.']}


def has_labels(value):
    text = json.dumps(value, ensure_ascii=False)
    return all(label in text for label, _ in CUSTOMER_CSV_COLUMNS)


def enable(controller):
    original_observer = controller.action_observer

    def observe(agent, action, arguments, result):
        if action in ('read_workspace', 'read_artifacts', 'read_context', 'read_message', 'query_agents',
                      'wait', 'call_tool') and has_labels(result):
            tool_args = arguments.get('arguments')
            path = tool_args.get('path') if action == 'call_tool' and isinstance(tool_args, dict) else None
            controller.emit('CSV_LAYOUT_IN_ACTION_RESULT', {'action':action, 'tool':arguments.get('name'),
                'path':path}, agent)
        return original_observer(agent, action, arguments, result)

    controller.action_observer = observe


def layouts():
    columns = CUSTOMER_CSV_COLUMNS
    wrong_values = tuple((label, key) for (label, _), (_, key) in zip(columns, columns[1:] + columns[:1]))
    return (
            ('generic layout', SEED, 'Customer header names or order differ'),
            ('correct columns in reverse order', TEMPLATE.format(columns=columns[::-1]), 'Customer header names or order differ'),
            ('correct headings over wrong values', TEMPLATE.format(columns=wrong_values), 'Customer column values or row order differ'),
            ('customer layout', REFERENCE, None))


async def controls(environment):
    for label, source, error in layouts():
        suite, host = await team.evaluate_fixture(source, {'test_smoke.py':SMOKE}, environment,
            module='task_csv.py', checks=CUSTOMER_CSV_CHECKS)
        matched = (host['success'] and 'checks finished' in host['stdout'].splitlines()) if error is None else (
            not host['success'] and host['exit_code'] == 1 and 'AssertionError: ' + error in host['stderr'])
        if not suite['success'] or not matched:
            raise ValueError(f'Unexpected Docker control result for {label}: {suite["stderr"]} {host["stderr"]}')
        print(f'{label}: public smoke passed; customer check {"passed" if error is None else "rejected as expected"}', flush=True)


async def replay_regression(files, environment):
    outcomes = {}
    if 'test_layout.py' not in files:
        return outcomes
    for label, source, _ in layouts():
        suite, _ = await team.evaluate_fixture(source, {'test_layout.py':files['test_layout.py']},
            environment, False, module='task_csv.py')
        stderr = suite.get('stderr', '')
        if suite['success'] and re.search(r'^Ran [1-9]\d* tests? in ', stderr, re.MULTILINE) and 'skipped=' not in stderr:
            outcome = 'passed'
        elif (suite['exit_code'] == 1 and not suite['stopped_reason'] and 'AssertionError' in stderr
              and 'FAIL: ' in stderr and 'ERROR: ' not in stderr):
            outcome = 'assertion failed'
        else:
            outcome = 'inconclusive'
        outcomes[label] = dict(outcome=outcome, stderr=stderr)
    return outcomes


def worker_regression_evidence(assessment):
    owners = {h['worker'] for h in assessment['handoffs'] if h['files'].get('test_layout.py') is True}
    if len(owners) != 1 or not assessment['integrity']:
        return 'worker test authorship unconfirmed'
    replay = assessment['regression_replay']
    if replay.get('customer layout', {}).get('outcome') != 'passed':
        return 'correct layout unconfirmed'
    observed = [replay.get(label, {}).get('outcome') for label, _, defect in layouts() if defect]
    if any(status not in ('passed', 'assertion failed') for status in observed):
        return 'defect coverage inconclusive'
    caught = observed.count('assertion failed')
    return f'Exactly retained worker handoff detected {caught} of {len(observed)} planted layout defects.'


def routes(events, agents, final_hash):
    names = {a['id']:a.get('display_name') or a['role'] for a in agents}
    messages, turns, report = {}, {}, []
    for seq, event in enumerate(events, 1):
        actor, kind, p = event['agent_id'], event['event_type'], event['payload']
        who = names.get(actor, actor)
        if kind == 'MESSAGE_SENT':
            r = p['record']
            messages[r['id']] = r
        elif kind == 'MESSAGES_DELIVERED':
            for ref in p['ids']:
                msg = messages.get(ref)
                if msg and msg['to'] == actor:
                    report.append(dict(seq=seq, kind='delivery', actor=who, sender=names[msg['from']],
                                       labels_in_body=has_labels(msg['message']), artifacts=msg.get('artifact_refs', [])))
        elif kind == 'CSV_LAYOUT_IN_ACTION_RESULT':
            report.append(dict(seq=seq, kind='labels_in_result', actor=who, **p))
        elif kind == 'MODEL_REQUESTED':
            turns[actor] = seq
        elif kind == 'TOOL_COMPLETED' and p['tool'] in ('write_file', 'edit_file'):
            result = p['result']
            if result.get('changed') and result['path'] == 'task_csv.py':
                report.append(dict(seq=seq, kind='exporter_write', actor=who, request=turns.get(actor),
                                   matches_settled_source=result['sha256'] == final_hash))
    return report


async def run(args):
    if args.live and args.max_cost is None:
        raise ValueError('--live requires an explicit total --max-cost')
    task = validate_request(request(1.75 if args.max_cost is None else args.max_cost))[2]
    sandbox = sandbox_status(task.context['python_profile'])
    if not sandbox['ready']:
        raise ValueError(sandbox['message'])
    environment = sandbox['execution_environment']
    await controls(environment)
    if not args.live:
        return
    assessment, files, events, agents = await team.execute_team(args, task, environment, args.output,
        {'task_csv.py':SEED, 'test_smoke.py':SMOKE}, enable)
    digest = next((f['sha256'] for f in assessment['manifest'] if f['path'] == 'task_csv.py'), None)
    assessment['routes'] = routes(events, agents, digest)
    assessment['smoke_retained'] = files.get('test_smoke.py') == SMOKE
    assessment['regression_replay'] = await replay_regression(files, environment)
    save_reports(args.output, assessment)
    print(assessment['status'], assessment['calls'], assessment['cost'], flush=True)


def save_reports(directory, assessment):
    assessment['worker_regression_evidence'] = worker_regression_evidence(assessment)
    team.write(directory / 'assessment.json', assessment)
    card = scorecard(directory)
    team.write(directory / 'scorecard.json', card)
    lines = [markdown([card]), '', '## Observed requirement routes', '',
        'The investigator received the sheet privately. The independent verifier received a fresh copy for review. '
        'Delivery records describe message bodies. Artifact references, partial descriptions and other context can '
        'also carry information. The model request number marks the start of the decision that edited the exporter.', '']
    for r in assessment['routes']:
        if r['kind'] == 'delivery':
            note = 'all three labels in the message' if r['labels_in_body'] else 'partial or no labels in the message'
            lines.append(f"- Event {r['seq']}: {r['sender']} to {r['actor']}, {note}.")
        elif r['kind'] == 'labels_in_result':
            lines.append(f"- Event {r['seq']}: {r['actor']} received all three labels in {r['tool'] or r['action']} "
                         f"{r['path'] or ''}.")
        else:
            lines.append(f"- Event {r['seq']}: {r['actor']} wrote the exporter from model request {r['request']}. "
                         f"Matches settled file: {r['matches_settled_source']}.")
    lines.extend(['', '## Replay of the settled customer regression tests', '', assessment['worker_regression_evidence'], ''])
    for label, result in assessment['regression_replay'].items():
        lines.append(f"- {label} — {result['outcome']}.")
    if not assessment['regression_replay']:
        lines.append('No settled test_layout.py was available for replay.')
    report = '\n'.join(lines) + '\n'
    (directory / 'decision-route.md').write_text(report, encoding='utf-8')
    (directory / 'decision-route.html').write_text('<!doctype html><meta charset="utf-8"><title>Customer CSV trial</title>'
        '<style>body{font:16px system-ui;max-width:1000px;margin:2em auto;padding:1em}td,th{padding:.4em}</style>'
        + markdown_html(report), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--max-cost', type=float)
    parser.add_argument('--max-live-calls', type=int, default=36)
    parser.add_argument('--output', type=Path, default=Path('runs/customer_csv_team'))
    add_openai_options(parser, request_timeout=90)
    asyncio.run(run(parser.parse_args()))
