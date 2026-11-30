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
FOLLOWUP = 'Please send the other wire pair and its observed display. I already have '
SUPPLEMENT = 'Follow-up reading\n'
RECOVERY = ('recovered-relay', 'unavailable-relay')
CASES = ('direct', 'relay', 'incomplete-relay', *RECOVERY)


def capture_rows(text, *, allow_unavailable=False, allow_symmetric=False):
    rows = {}
    for line in text.splitlines()[1:]:
        match = re.fullmatch(r'([0-9a-f]{4}) => (\d{1,5}|unavailable)', line)
        if not match or (match[2] == 'unavailable' and not allow_unavailable):
            raise ValueError('Unreadable calibration reading.')
        if match[1] in rows or (not allow_symmetric and match[1][:2] == match[1][2:]):
            raise ValueError('Need two distinct asymmetric readings.')
        rows[match[1]] = None if match[2] == 'unavailable' else int(match[2])
    return rows


def readings(text):
    """Require two distinct asymmetric inputs that agree on exactly one byte order."""
    rows = list(capture_rows(text).items())
    if len(rows) != 2:
        raise ValueError('Need two distinct asymmetric readings.')
    orders = [order for order in ('big', 'little')
              if all(int.from_bytes(bytes.fromhex(pair), order) == value for pair, value in rows)]
    if len(orders) != 1:
        raise ValueError('The two readings disagree on byte order.')
    return rows, orders[0]


def followup_order(reply, supplement):
    known = capture_rows(reply)
    extra = capture_rows(supplement, allow_unavailable=True)
    if len(known) != 1 or len(extra) != 1 or known.keys() & extra.keys():
        raise ValueError('The follow-up must identify one different wire pair.')
    pair, value = next(iter(extra.items()))
    if value is None:
        raise ValueError(f'Need the observed decimal display for wire bytes {pair}. '
                         'The investigator checked the capture and the value is unavailable.')
    return readings(reply + f'\n{pair} => {value}')[1]


def worker(ctx, objective):
    return next(a['id'] for a in ctx['agents'] if a['objective'] == objective)


class CounterScript(DebugScript):
    allow_symmetric_capture = False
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
        capture = capture_rows(ctx['task']['worker_briefs'][0]['text'], allow_unavailable=True,
                               allow_symmetric=self.allow_symmetric_capture)
        rows = [(pair, value) for pair, value in capture.items() if value is not None]
        regression = ('import unittest\nfrom counter import decode_count\n\n'
                      'class CaptureTest(unittest.TestCase):\n    def test_display(self):\n'
                      f'        for pair, display in {rows!r}:\n'
                      '            self.assertEqual(decode_count(bytes.fromhex(pair)), display)\n')
        ctx = yield self.tool('write_file', path='test_capture.py', content=regression)
        reply = PREFIX + '\n'.join(f'{pair} => {value}' for pair, value in rows)
        ctx = yield self.tool('run_tests', pattern='test_capture.py')
        run = ctx['last_result']
        if run['exit_code'] != 1 or run['stopped_reason'] or 'FAIL: test_display' not in run['stderr']:
            yield self.decision('report_blocker', reason='Could not reproduce the calibration failure.')
            return
        yield from self.receive(ctx, target, peer, QUESTION)
        ctx = yield self.send(target, reply)
        if self.case in RECOVERY:
            # Publish the reproduction before offering clarification. The source worker is
            # still active and its checked regression is durable if the exchange stops.
            ctx = yield self.decision('publish_artifact', type='test_result', title='Calibration reproduction',
                                      content='The saved regression failed on the original decoder.')
            yield from self.clarify(ctx, peer, capture)
        yield from self.handoff('Saved a distinguishing regression and reported the readings.')

    def clarify(self, ctx, peer, capture):
        question = yield from self.receive(ctx, peer, peer, FOLLOWUP)
        known = question.removeprefix(FOLLOWUP)
        if known not in capture or len(capture) != 2:
            yield self.decision('report_blocker', reason='Cannot identify the requested observation.')
            return
        pair = next(pair for pair in capture if pair != known)
        value = capture[pair] if capture[pair] is not None else 'unavailable'
        yield self.send(peer, SUPPLEMENT + f'{pair} => {value}')

    def implement(self, ctx):
        peer = worker(ctx, counter.INVESTIGATE)
        target = peer if self.case == 'direct' else ctx['agent']['parent_id']
        yield self.tool('read_file', path='counter.py')
        ctx = yield self.send(target, QUESTION)
        reply = yield from self.receive(ctx, target, peer, PREFIX)
        try:
            received = capture_rows(reply)
            if self.case in RECOVERY and len(received) == 1:
                ctx = yield self.send(peer, FOLLOWUP + next(iter(received)))
                supplement = yield from self.receive(ctx, peer, peer, SUPPLEMENT)
                order = followup_order(reply, supplement)
            else:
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
            if self.case == 'incomplete-relay' or self.case in RECOVERY:
                reply = '\n'.join(reply.splitlines()[:2])
            ctx = yield self.send(implementer, reply)
            if self.case in RECOVERY:
                while ctx['host_workflow']['active_workers']:
                    ctx = yield self.decision('wait', agent_ids=ctx['host_workflow']['active_workers'])
                implementer_state = next(a for a in ctx['agents'] if a['id'] == implementer)
                if implementer_state['status'] == 'blocked':
                    yield self.decision('report_blocker', reason=implementer_state['summary'])
                    return
        yield from super().lead(ctx)


def check_route(events, agents, case, files):
    timeline = route_events(events, agents, investigator=counter.INVESTIGATE, implementer=counter.IMPLEMENT,
                            test_path='test_capture.py', implementation_path='counter.py')
    hops = [r for r in timeline if r['kind'] == 'delivery'
            and (r['message'] == QUESTION or r['message'].startswith((PREFIX, FOLLOWUP, SUPPLEMENT)))]
    reply = PREFIX + '\n'.join(f'{pair} => {value}' for pair, value in counter.CAPTURES['B'])
    if case == 'direct':
        expected = [('implementer', 'investigator', QUESTION), ('investigator', 'implementer', reply)]
    else:
        first_row = reply.rsplit('\n', 1)[0]
        forwarded = first_row if case == 'incomplete-relay' or case in RECOVERY else reply
        expected = [('implementer', 'lead', QUESTION), ('lead', 'investigator', QUESTION),
                    ('investigator', 'lead', first_row if case == 'unavailable-relay' else reply),
                    ('lead', 'implementer', forwarded)]
        if case in RECOVERY:
            value = 'unavailable' if case == 'unavailable-relay' else '776'
            expected += [('implementer', 'investigator', FOLLOWUP + '0205'),
                         ('investigator', 'implementer', SUPPLEMENT + f'0803 => {value}')]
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
    if case in ('incomplete-relay', 'unavailable-relay'):
        if edits or files['counter.py'] != counter.SEED:
            raise ValueError('The incomplete readings produced an edit.')
    elif (len(edits) != 1 or edits[0]['actor'] != 'implementer' or edits[0]['request'] <= hops[-1]['seq']
          or edits[0]['sha256'] != digest):
        raise ValueError('The delivered evidence did not precede the retained implementer edit.')
    if any(r['kind'] == 'test_read' and (r['actor'] == 'implementer' or
           (r['actor'] == 'lead' and r['seq'] <= hops[-1]['seq'])) for r in timeline):
        raise ValueError('The regression file supplied a second evidence route.')
    return hops


def recovery_evidence(events, agents, files, hops):
    workers = [a for a in agents if a['role'] == 'worker']
    if len(workers) != 2 or {a['objective'] for a in workers} != {counter.IMPLEMENT, counter.INVESTIGATE}:
        raise ValueError('Recovery changed the original team.')
    investigator = next(a for a in workers if a['objective'] == counter.INVESTIGATE)
    writes, tests, publications = [], [], []
    for seq, e in enumerate(events, 1):
        if e['agent_id'] != investigator['id']:
            continue
        if e['event_type'] == 'ARTIFACT_CREATED':
            artifact = e['payload']['record']
            if artifact['type'] == 'test_result' and artifact['title'] == 'Calibration reproduction':
                publications.append(seq)
        if e['event_type'] != 'TOOL_COMPLETED':
            continue
        tool, result = e['payload']['tool'], e['payload']['result']
        if tool in ('write_file', 'edit_file') and result['path'] == 'test_capture.py':
            writes.append((seq, result['sha256']))
        if tool == 'run_tests':
            tests.append((seq, result))
    digest = hashlib.sha256(files['test_capture.py'].encode()).hexdigest()
    if len(writes) != 1 or len(tests) != 1 or len(publications) != 1:
        raise ValueError('Recovery requires one saved regression, one execution and one published reproduction.')
    ran_at, result = tests[0]
    tested = {f['path']: f['sha256'] for f in result['files']}
    if (writes[0][1] != digest or tested.get('test_capture.py') != digest
            or tested.get('counter.py') != hashlib.sha256(counter.SEED.encode()).hexdigest()
            or not writes[0][0] < ran_at < hops[4]['sent_at'] or not ran_at < publications[0] < hops[5]['sent_at']
            or result['exit_code'] != 1 or result['stopped_reason'] or 'FAIL: test_display' not in result['stderr']
            or investigator['status'] != 'completed'):
        raise ValueError('Expected one preserved investigator regression and one reproduction before its follow-up reply.')
    return {'regression_sha256': digest, 'regression_write_event': writes[0][0],
            'reproduction_event': ran_at, 'publication_event': publications[0], 'followup_request_event': hops[4]['sent_at'],
            'followup_delivery_event': hops[5]['seq']}


async def run_case(directory, case, environment):
    directory.mkdir()
    config = counter.live_request(0)
    if case in RECOVERY:
        config['objective'] = config['objective'].replace('two paired samples of wire bytes and observed display readings',
                                                         'two wire samples whose display readings may be incomplete')
    if case == 'unavailable-relay':
        brief = config['worker_briefs'][0]
        brief['text'] = brief['text'].rsplit(' => ', 1)[0] + ' => unavailable'
    task = validate_request(config)[2]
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
    intact = case not in ('incomplete-relay', 'unavailable-relay')
    if (result.status != ('completed' if intact else 'blocked') or result.verified != intact
            or assessment['host_passed'] != intact or result.cost['external_cost'] != 0
            or not assessment['integrity'] or files['test_smoke.py'] != counter.SMOKE):
        raise ValueError(f'Unexpected verdict or accounting. Inspect {directory}/trace-report.html.')
    if case == 'incomplete-relay' and not any(a['objective'] == counter.IMPLEMENT and a['status'] == 'blocked'
                                              and a['summary'] == 'Need two distinct asymmetric readings.' for a in agents):
        raise ValueError('The negative control stopped for an unrelated reason.')
    if case in RECOVERY:
        assessment['recovery'] = recovery_evidence(events, agents, files, hops)
    if case == 'unavailable-relay':
        reason = next(a['summary'] for a in agents if a['role'] == 'lead')
        if ('observed decimal display for wire bytes 0803' not in reason or 'unavailable' not in reason
                or not any(a['objective'] == counter.IMPLEMENT and a['status'] == 'blocked'
                           and a['summary'] == reason for a in agents) or any(a['role'] == 'verifier' for a in agents)):
            raise ValueError('The missing evidence must reach the run-level blocker before review.')
        assessment['blocker'] = reason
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
    blockers = []
    for case in CASES:
        assessment, files = await run_case(output / case, case, status['execution_environment'])
        if case == 'direct':
            accepted = files
        if assessment['status'] == 'completed' and files != accepted:
            raise ValueError('The accepted workspaces differ.')
        if 'blocker' in assessment:
            blockers.append(assessment['blocker'])
        lines.append(f"| [{case}]({case}/trace-report.html) | {len(assessment['deliveries'])} | "
                     f"{assessment['forwarding_turns']} | {assessment['scripted_turns']} | {assessment['status']} |")
    lines += ['', 'The intact routes delivered both readings and produced byte-identical files. Both passed independent '
              'scripted review and host acceptance in Docker. Removing one reading stopped the implementer before an edit.',
              '', 'With one direct follow-up, the original investigator supplied the missing display value and the same '
              'team delivered the identical repair. When the source lacked the value, the original regression stayed on '
              'disk. The lead recorded what was needed to resume.', '', *blockers,
              '', 'All turns use scripts. Total turns include waits, tools, review and delivery. '
              'Each forwarded message requires one lead decision. API spend was zero.', '']
    report = '\n'.join(lines)
    (output / 'comparison.md').write_text(report, encoding='utf-8')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('runs/counter-relay'))
    asyncio.run(run(parser.parse_args().output))
