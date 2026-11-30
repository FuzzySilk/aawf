"""Free Docker control for relaying a counter calibration request and reply."""
import argparse
import asyncio
import hashlib
import re
from contextlib import closing
from pathlib import Path

from aawf.gui import validate_request
from aawf.project_inputs import seed_project
from aawf.runtime import Controller
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status
from aawf.store import Store
from aawf.tools import FileWorkspace, Registry
from aawf.trace import export_trace
from examples import counter_capture as counter
from examples.duplicate_import import route_events
from examples.peer_debug_control import DebugScript
from examples.todo_debug_team import assess_program, write


QUESTION = 'Please send both calibration readings.'
PREFIX = 'Calibration reply\n'
CASES = ('direct', 'relay', 'incomplete-relay')


def readings(text):
    """Require two distinct asymmetric inputs that agree on exactly one byte order."""
    rows = []
    for line in text.splitlines()[1:]:
        match = re.fullmatch(r'([0-9a-f]{4}) => (\d{1,5})', line)
        if not match:
            raise ValueError('Unreadable calibration reading.')
        rows.append((match[1], int(match[2])))
    if len(rows) != 2 or rows[0][0] == rows[1][0] or any(pair[:2] == pair[2:] for pair, _ in rows):
        raise ValueError('Need two distinct asymmetric readings.')
    orders = [order for order in ('big', 'little')
              if all(int.from_bytes(bytes.fromhex(pair), order) == value for pair, value in rows)]
    if len(orders) != 1:
        raise ValueError('The two readings disagree on byte order.')
    return rows, orders[0]


def worker(ctx, objective):
    return next(a['id'] for a in ctx['agents'] if a['objective'] == objective)


class CounterScript(DebugScript):
    investigator_objective = counter.INVESTIGATE
    title = 'Counter repair'
    summary = 'The delivered decoder preserves the length check and matches the installation readings.'
    review_probe = counter.probe([('0320', 8195), ('2003', 800)])
    review_marker = 'capture checked'
    review_title = 'Independent counter checks'
    review_reason = 'Read the source and regression, ran the suite and independently executed a reversed-byte check.'

    def send(self, recipient, body):
        return self.decision('message_agent', agent_id=recipient, message=body)

    def receive(self, ctx, sender, peer, prefix):
        while True:
            for message in ctx['recent_messages']:
                if message['from'] == sender and message['message'].startswith(prefix):
                    return message['message']
            ctx = yield self.decision('wait', agent_ids=[peer])

    def investigate(self, ctx):
        peer = worker(ctx, counter.IMPLEMENT)
        target = peer if self.case == 'direct' else ctx['agent']['parent_id']
        rows, _ = readings(ctx['task']['worker_briefs'][0]['text'])
        regression = ('import unittest\nfrom counter import decode_count\n\n'
                      'class CaptureTest(unittest.TestCase):\n    def test_display(self):\n'
                      f'        for pair, display in {rows!r}:\n'
                      '            self.assertEqual(decode_count(bytes.fromhex(pair)), display)\n')
        yield self.tool('write_file', path='test_capture.py', content=regression)
        ctx = yield self.tool('run_tests', pattern='test_capture.py')
        run = ctx['last_result']
        if run['exit_code'] != 1 or run['stopped_reason'] or 'FAIL: test_display' not in run['stderr']:
            yield self.decision('report_blocker', reason='Could not reproduce the calibration failure.')
            return
        yield from self.receive(ctx, target, peer, QUESTION)
        yield self.send(target, PREFIX + '\n'.join(f'{pair} => {value}' for pair, value in rows))
        yield from self.handoff('Saved a distinguishing regression and reported the readings.')

    def implement(self, ctx):
        peer = worker(ctx, counter.INVESTIGATE)
        target = peer if self.case == 'direct' else ctx['agent']['parent_id']
        yield self.tool('read_file', path='counter.py')
        ctx = yield self.send(target, QUESTION)
        reply = yield from self.receive(ctx, target, peer, PREFIX)
        try:
            _, order = readings(reply)
        except ValueError as exc:
            yield self.decision('report_blocker', reason=str(exc))
            return
        yield self.tool('edit_file', path='counter.py', old_text='raw[0] * 257',
                        new_text=f'int.from_bytes(raw, "{order}")')
        yield from self.handoff('Applied the byte order supported by both delivered readings.')

    def lead(self, ctx):
        if self.case != 'direct':
            implementer = worker(ctx, counter.IMPLEMENT)
            investigator = worker(ctx, counter.INVESTIGATE)
            question = yield from self.receive(ctx, implementer, implementer, QUESTION)
            ctx = yield self.send(investigator, question)
            reply = yield from self.receive(ctx, investigator, investigator, PREFIX)
            if self.case == 'incomplete-relay':
                reply = reply.rsplit('\n', 1)[0]
            ctx = yield self.send(implementer, reply)
        yield from super().lead(ctx)


def check_route(events, agents, case, files):
    timeline = route_events(events, agents, investigator=counter.INVESTIGATE, implementer=counter.IMPLEMENT,
                            test_path='test_capture.py', implementation_path='counter.py')
    hops = [r for r in timeline if r['kind'] == 'delivery'
            and (r['message'] == QUESTION or r['message'].startswith(PREFIX))]
    reply = PREFIX + '\n'.join(f'{pair} => {value}' for pair, value in counter.CAPTURES['B'])
    if case == 'direct':
        expected = [('implementer', 'investigator', QUESTION), ('investigator', 'implementer', reply)]
    else:
        forwarded = reply.rsplit('\n', 1)[0] if case == 'incomplete-relay' else reply
        expected = [('implementer', 'lead', QUESTION), ('lead', 'investigator', QUESTION),
                    ('investigator', 'lead', reply), ('lead', 'implementer', forwarded)]
    if [(h['sender'], h['recipient'], h['message']) for h in hops] != expected:
        raise ValueError('Unexpected route or payload. Inspect the saved trace.')
    # Each forwarding or reply decision must have been requested after the preceding delivery.
    for earlier, later in zip(hops, hops[1:]):
        sender = events[later['sent_at'] - 1]['agent_id']
        if not any(e['event_type'] == 'MODEL_REQUESTED' and e['agent_id'] == sender
                   for e in events[earlier['seq']:later['sent_at'] - 1]):
            raise ValueError('Missing receiver decision between a delivery and the next send.')
    edits = [r for r in timeline if r['kind'] == 'implementation_write']
    digest = hashlib.sha256(files['counter.py'].encode()).hexdigest()
    if case == 'incomplete-relay':
        if edits or files['counter.py'] != counter.SEED:
            raise ValueError('The incomplete readings produced an edit.')
    elif (len(edits) != 1 or edits[0]['actor'] != 'implementer' or edits[0]['request'] <= hops[-1]['seq']
          or edits[0]['sha256'] != digest):
        raise ValueError('The delivered evidence did not precede the retained implementer edit.')
    if any(r['kind'] == 'test_read' and (r['actor'] == 'implementer' or
           (r['actor'] == 'lead' and r['seq'] <= hops[-1]['seq'])) for r in timeline):
        raise ValueError('The regression file supplied a second evidence route.')
    return hops


async def run_case(directory, case, environment):
    directory.mkdir()
    task = validate_request(counter.live_request(0))[2]
    task.context['execution_environment'] = environment
    workspace = FileWorkspace(directory / 'files')
    runner = DockerPython(workspace, environment['image_id'], environment)
    with closing(Store(directory / 'trace.sqlite')) as store:
        c = Controller(task, CounterScript(case), store, Registry(workspace.tools() + runner.tools()))
        seed_project(c, workspace, counter.seed_files())
        enable_program_workflow(c, workspace)
        result = await c.run()
        export_trace(store, c.id, directory / 'trace.html')
        events, agents = store.events(c.id), store.records(c.id, 'agent')
        turns = sum(e['event_type'] == 'MODEL_REQUESTED' for e in events)
        assessment, files = assess_program(c, workspace, result, turns)
    hops = check_route(events, agents, case, files)
    intact = case != 'incomplete-relay'
    if (result.status != ('completed' if intact else 'blocked') or result.verified != intact
            or assessment['host_passed'] != intact or result.cost['external_cost'] != 0
            or not assessment['integrity'] or files['test_smoke.py'] != counter.SMOKE):
        raise ValueError(f'Unexpected verdict or accounting. Inspect {directory}/trace-report.html.')
    if not intact and not any(a['objective'] == counter.IMPLEMENT and a['status'] == 'blocked'
                              and a['summary'] == 'Need two distinct asymmetric readings.' for a in agents):
        raise ValueError('The negative control stopped for an unrelated reason.')
    assessment.update(deliveries=hops, scripted_turns=turns, forwarding_turns=sum(h['sender'] == 'lead' for h in hops))
    write(directory / 'assessment.json', assessment)
    return assessment, files


async def run(output):
    status = sandbox_status()
    if not status['ready']:
        raise RuntimeError(status['message'])
    output.mkdir(parents=True, exist_ok=False)
    lines = ['# Counter evidence routes', '',
             '| Scripted route | Delivered request/reply messages | Lead forwarding turns | All scripted turns | Outcome |',
             '|---|---:|---:|---:|---|']
    accepted = None
    for case in CASES:
        assessment, files = await run_case(output / case, case, status['execution_environment'])
        if case == 'direct':
            accepted = files
        if case == 'relay' and files != accepted:
            raise ValueError('The two accepted workspaces differ.')
        lines.append(f"| [{case}]({case}/trace-report.html) | {len(assessment['deliveries'])} | "
                     f"{assessment['forwarding_turns']} | {assessment['scripted_turns']} | {assessment['status']} |")
    lines += ['', 'The intact routes delivered both readings and produced byte-identical files. Both passed independent '
              'scripted review and host acceptance in Docker. Removing one reading stopped the implementer before an edit.',
              '', 'All turns use scripts. Total turns include waits, tools, review and delivery. '
              'Each forwarded message requires one lead decision. API spend was zero.', '']
    report = '\n'.join(lines)
    (output / 'comparison.md').write_text(report, encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('runs/counter-relay'))
    asyncio.run(run(parser.parse_args().output))
