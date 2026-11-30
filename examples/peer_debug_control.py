"""Offline peer-debugging experiment using two scripted workers and the Docker program workflow."""
import argparse
import asyncio
import hashlib
from contextlib import closing
from pathlib import Path

from aawf.benchmarks import ScriptedProvider
from aawf.cli import add_openai_options
from aawf.gui import validate_request
from aawf.project_inputs import seed_project
from aawf.runtime import Controller
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status
from aawf.store import Store
from aawf.tools import FileWorkspace, Registry
from aawf.trace import export_trace
from examples import private_storage_repro as incident
from examples import todo_debug_team as storage
from examples.programming_scorecard import scorecard


FINDING = 'Reproduced: a refused save writes cached damaged bytes over a later external repair. Remove the write on the refusal path.'
NEUTRAL = 'Investigation finished.'
STALE_WRITE = '            self.path.write_bytes(self.original)\n'
DELIVERED = 'finding delivered'
WITHHELD = 'finding withheld'
INDEPENDENT = 'independent inspection'
CASES = (DELIVERED, WITHHELD, INDEPENDENT)

REGRESSION = '''import tempfile
import unittest
from pathlib import Path
from todo_store import TodoList


class ExternalRepair(unittest.TestCase):
    def test_refusal_preserves_newer_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "todo.json"
            path.write_bytes(b'["unfinished"')
            stale = TodoList(path)
            restored = b'["collect parcel"]'
            path.write_bytes(restored)
            with self.assertRaises(ValueError):
                stale.save()
            self.assertEqual(path.read_bytes(), restored, "refusal overwrote external repair")
'''

REVIEW_CHECK = '''from pathlib import Path
from tempfile import TemporaryDirectory
from todo_store import TodoList
with TemporaryDirectory() as directory:
    path = Path(directory) / "tasks.json"
    path.write_bytes(b"invalid")
    stale = TodoList(path)
    path.unlink()
    for _ in range(2):
        try:
            stale.save()
        except ValueError:
            pass
        else:
            raise AssertionError("save was not refused")
        assert not path.exists(), "refusal recreated a deleted file"
print("deletion preserved")
'''


class DebugScript(ScriptedProvider):
    """Each generator receives only the context for its own controller turn."""
    investigator_objective = incident.INVESTIGATE
    title = 'Storage repair'
    summary = 'The repaired component preserves later changes when a damaged session refuses a save.'
    review_probe = REVIEW_CHECK
    review_marker = 'deletion preserved'
    review_title = 'Independent storage checks'
    review_reason = 'Inspected the source and regression, ran the full suite and independently checked repeated refusal after deletion.'

    def __init__(self, case):
        super().__init__()
        self.case = case
        self.scripts = {}

    async def next(self, context, max_output_tokens):
        actor = context['agent']
        last = context['last_result']
        if isinstance(last, dict) and 'error' in last:
            return self.decision('report_blocker', reason=last['error'])
        if actor['id'] in self.scripts:
            return self.scripts[actor['id']].send(context)
        handlers = {'lead': self.lead, 'verifier': self.review,
                    'worker': self.investigate if actor['objective'] == self.investigator_objective else self.implement}
        script = handlers[actor['role']](context)
        self.scripts[actor['id']] = script
        return next(script)

    def tool(self, name, **arguments):
        return self.decision('call_tool', name=name, arguments=arguments)

    def handoff(self, summary):
        ctx = yield self.decision('publish_artifact', type='handoff', title='Worker handoff', content=summary)
        yield self.decision('complete_agent', summary=summary, artifacts=[ctx['last_result']['id']])

    def investigate(self, ctx):
        peer = next(a['id'] for a in ctx['agents'] if a['objective'] == incident.IMPLEMENT)
        yield self.tool('write_file', path='test_damage.py', content=REGRESSION)
        ctx = yield self.tool('run_tests', pattern='test_damage.py')
        run = ctx['last_result']
        if not reproduced(run):
            yield self.decision('report_blocker', reason='The sandbox did not reproduce the expected assertion.')
            return
        yield self.decision('message_agent', agent_id=peer, message=FINDING if self.case == DELIVERED else NEUTRAL)
        yield from self.handoff('Saved a regression that failed on the seeded stale-session bug.')

    def implement(self, ctx):
        peer = next(a['id'] for a in ctx['agents'] if a['objective'] == incident.INVESTIGATE)
        while not any(m['from'] == peer for m in ctx['recent_messages']):
            if next(a for a in ctx['agents'] if a['id'] == peer)['status'] in ('blocked', 'failed', 'completed'):
                yield self.decision('report_blocker', reason='Investigator stopped without a delivered message.')
                return
            ctx = yield self.decision('wait', agent_ids=[peer])
        has_finding = any(m['from'] == peer and m['message'] == FINDING for m in ctx['recent_messages'])
        if not has_finding and self.case != INDEPENDENT:
            yield self.decision('report_blocker', reason='The scripted implementer received no actionable finding.')
            return
        ctx = yield self.tool('read_file', path='todo_store.py')
        if STALE_WRITE not in ctx['last_result']:
            yield self.decision('report_blocker', reason='The inspected refusal path did not match the fixture.')
            return
        yield self.tool('edit_file', path='todo_store.py', old_text=STALE_WRITE, new_text='')
        yield from self.handoff('Removed the stale write before the refusal.')

    def lead(self, ctx):
        while ctx['host_workflow']['active_workers']:
            ctx = yield self.decision('wait', agent_ids=ctx['host_workflow']['active_workers'])
        ctx = yield self.tool('run_tests')
        if not ctx['last_result']['success']:
            yield self.decision('report_blocker', reason='The integrated regression still fails.')
            return
        ctx = yield self.decision('publish_program', title=self.title, summary=self.summary)
        artifact = ctx['last_result']['id']
        ctx = yield self.decision('request_verification', artifact_id=artifact)
        yield self.decision('wait', agent_ids=[ctx['last_result']['agent_id']])
        yield self.decision('complete_program', artifact_id=artifact, summary=self.summary)

    def review(self, ctx):
        for name in ctx['host_workflow']['files']:
            yield self.tool('read_file', path=name)
        ctx = yield self.tool('run_tests')
        suite = ctx['last_result']['success']
        ctx = yield self.tool('run_check', code=self.review_probe)
        if not suite or not ctx['last_result']['success'] or self.review_marker not in ctx['last_result']['stdout'].splitlines():
            yield self.decision('report_blocker', reason='Independent execution did not confirm the repair.')
            return
        events = [e['event_id'] for e in ctx['execution_evidence'] if e['success']]
        reason = self.review_reason
        ctx = yield self.decision('publish_artifact', type='test_result', title=self.review_title, content=reason)
        evidence = [ctx['last_result']['id']]
        checks = [dict(criterion_id=r['id'], status='passed', method='execution', rationale=reason,
                       evidence=evidence, tool_event_ids=events) for r in ctx['validation_requirements']]
        yield self.decision('verification_report', verdict='passed', findings=[reason], evidence=evidence, criterion_checks=checks)


def reproduced(result):
    return (result.get('exit_code') == 1 and not result.get('stopped_reason') and
            'FAIL: test_refusal_preserves_newer_contents' in result.get('stderr', '') and
            'refusal overwrote external repair' in result['stderr'] and 'FAILED (failures=1)' in result['stderr'])


def trial_task(cap):
    request = incident.configure(storage.request(cap))
    request['worker_briefs'] = [{'worker': 2, 'text': incident.BRIEF}]
    return validate_request(request)[2]


def seed_files():
    return {'todo_store.py': storage.STALE_RESTORE, 'test_roundtrip.py': storage.SMOKE,
            'README.md': 'Use TodoList(path), add(name), and save(). Run python -m unittest.\n'}


async def run_case(directory, case, environment):
    directory.mkdir(parents=True, exist_ok=False)
    task = trial_task(0)
    task.context['execution_environment'] = environment
    workspace = FileWorkspace(directory / 'files')
    sandbox = DockerPython(workspace, environment['image_id'], environment)
    with closing(Store(directory / 'trace.sqlite')) as store:
        c = Controller(task, DebugScript(case), store, Registry(workspace.tools() + sandbox.tools()))
        seed_project(c, workspace, seed_files())
        enable_program_workflow(c, workspace)
        result = await c.run()
        events, agents = store.events(c.id), store.records(c.id, 'agent')
        export_trace(store, c.id, directory / 'trace.html')
    card = scorecard(directory)
    final_hash = hashlib.sha256(workspace.read('todo_store.py').encode()).hexdigest()
    timing = incident.timing(events, agents, final_hash)
    messages = timing['direct_messages']
    pairs = [row for row in card['messages_before_edits'] if row['message_id'] in messages
             and row['path'] == 'todo_store.py']
    seed_hash = hashlib.sha256(storage.STALE_RESTORE.encode()).hexdigest()
    reproductions = [seq for seq, e in enumerate(events, 1) if e['agent_id'] == timing['investigator']
                     and e['event_type'] == 'TOOL_COMPLETED' and e['payload']['tool'] == 'run_tests'
                     and reproduced(e['payload']['result']) and any(
                         f['path'] == 'todo_store.py' and f['sha256'] == seed_hash for f in e['payload']['result']['files'])]
    actionable = [r for r in pairs if messages[r['message_id']]['text'] == FINDING and
                  any(seq < messages[r['message_id']]['sent'] for seq in reproductions) and
                  r['final_file_version'] == 'retained exactly']
    failed_lead_regression = any(e['agent_id'] == c.root_id and e['event_type'] == 'TOOL_COMPLETED' and
                                 e['payload']['tool'] == 'run_tests' and reproduced(e['payload']['result']) and
                                 e['payload']['result']['test_selection']['pattern'] == 'test*.py' for e in events)
    summary = dict(case=case, status=result.status, verified=result.verified, host_passed=card['host_check'] == 'passed',
                   failed_lead_regression=failed_lead_regression,
                   reproduction_events=reproductions, direct_messages=messages, message_edit_pairs=pairs,
                   finding_linked_to_retained_edit=bool(actionable), final_source=final_hash, cost=result.cost['external_cost'])
    storage.write(directory / 'control.json', summary)
    expected = case != WITHHELD
    delivered = [m for m in messages.values() if m['delivered']]
    if not (summary['cost'] == 0 and len(reproductions) == len(delivered) == 1
            and reproductions[0] < delivered[0]['sent'] < delivered[0]['delivered']
            and delivered[0]['text'] == (FINDING if case == DELIVERED else NEUTRAL)
            and summary['status'] == ('completed' if expected else 'blocked')
            and summary['verified'] == summary['host_passed'] == expected and bool(pairs) == expected
            and failed_lead_regression == (case == WITHHELD)
            and bool(actionable) == (case == DELIVERED)):
        raise ValueError(f'Unexpected control outcome in {directory}. Inspect control.json and trace-report.md.')
    return summary


async def run(output):
    sandbox = sandbox_status()
    if not sandbox['ready']:
        raise ValueError(sandbox['message'])
    output.mkdir(parents=True, exist_ok=False)
    lines = ['# Peer debugging controls', '', '| Scripted condition | Outcome | Verified | Finding preceded retained edit |',
             '|---|---|---|---|']
    rows = []
    for case in CASES:
        slug = case.replace(' ', '-')
        row = await run_case(output / slug, case, sandbox['execution_environment'])
        rows.append(row)
        lines.append(f"| [{case}]({slug}/trace-report.html) | {row['status']} | {row['verified']} | {row['finding_linked_to_retained_edit']} |")
        print(f"{case}: {row['status']}, finding linked to retained edit: {row['finding_linked_to_retained_edit']}", flush=True)
    if rows[0]['final_source'] != rows[2]['final_source'] or rows[1]['final_source'] != hashlib.sha256(storage.STALE_RESTORE.encode()).hexdigest():
        raise ValueError('The controls did not yield the expected matched repair and untouched seed.')
    lines.extend(['', 'All three investigators reproduced the same data loss before sending a message. '
                  'With only a neutral message, the finding-dependent script stopped and the integrated regression failed. '
                  'The source-inspection script made the same repair after receiving the neutral message. '
                  'Both repairs passed independent review and host acceptance. The receiver policies are scripted. '
                  'Only the first two conditions hold the receiver policy constant.', ''])
    (output / 'comparison.md').write_text('\n'.join(lines), encoding='utf-8')


async def live_trial(args):
    if args.max_cost is None or args.max_cost <= 0:
        raise ValueError('Choose an explicit positive --max-cost for this live trial.')
    task = trial_task(args.max_cost)
    sandbox = sandbox_status(task.context['python_profile'])
    if not sandbox['ready']:
        raise ValueError(sandbox['message'])
    environment = sandbox['execution_environment']
    assessment, files, events, agents = await storage.execute_team(args, task, environment, args.output, seed_files())
    digest = hashlib.sha256(files['todo_store.py'].encode()).hexdigest() if 'todo_store.py' in files else None
    assessment['peer_timing'] = incident.timing(events, agents, digest)
    if 'test_damage.py' in files:
        for label, source in [('seed', storage.STALE_RESTORE), ('reference', storage.REFERENCE)]:
            suite, _ = await storage.evaluate_fixture(source, {'test_damage.py': files['test_damage.py']},
                                                       environment, check_behavior=False)
            assessment[label + '_regression'] = {k: suite[k] for k in ('success', 'stderr')}
    storage.write(args.output / 'assessment.json', assessment)
    (args.output / 'peer-timing.md').write_text(incident.report(assessment), encoding='utf-8')
    print(assessment['status'], assessment['calls'], assessment['cost'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='New output directory')
    parser.add_argument('--live', action='store_true', help='Run one live team on the same seed and private brief')
    parser.add_argument('--max-cost', type=float)
    parser.add_argument('--max-live-calls', type=int, default=40)
    add_openai_options(parser, request_timeout=90)
    args = parser.parse_args()
    args.output = args.output or Path('runs/peer_debug_live' if args.live else 'runs/peer_debug_control')
    asyncio.run(live_trial(args) if args.live else run(args.output))
