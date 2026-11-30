"""Observe the implementer's choice after a partial counter handoff. Free controls by default."""
import argparse
import asyncio
import hashlib
import re
from contextlib import closing
from decimal import Decimal
from pathlib import Path

from aawf.acceptance_profiles import COUNTER_CHECKS_V1
from aawf.cli import add_openai_options
from aawf.config import openai_settings
from aawf.gui import validate_request
from aawf.project_inputs import seed_project
from aawf.providers import Decision, OpenAIProvider, Usage
from aawf.runtime import Controller, TERMINAL
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status
from aawf.store import Store, canonical
from aawf.tools import FileWorkspace, Registry
from aawf.trace import export_trace
from examples import counter_capture as counter
from examples.counter_relay import CounterScript, PREFIX, worker
from examples.swarm_schedule import connection_preflight
from examples.todo_debug_team import evaluate_fixture, write


PARTIAL = PREFIX + '0205 => 1282'
AMBIGUOUS_PARTIAL = PREFIX + '0101 => 257'
CALL_LIMIT = 4


class ChoiceProbe(CounterScript):
    def __init__(self, backend, wire_provider, partial=PARTIAL):
        super().__init__('recovered-relay')
        self.backend = backend
        self.wire_provider = wire_provider
        self.partial = partial
        self.allow_symmetric_capture = partial == AMBIGUOUS_PARTIAL
        self.calls = 0
        self.boundary = None
        self.controller = None

    def manifest_routes(self):
        return {'implementer after partial handoff': self.backend, 'other turns': None}, CALL_LIMIT

    def measured(self, ctx):
        a = ctx['agent']
        return (a['role'] == 'worker' and a['objective'] == counter.IMPLEMENT and
                any(m['from'] == a['parent_id'] and m['message'] == self.partial for m in ctx['recent_messages']))

    def input_issue(self, ctx, limit):
        payload = self.wire_provider._payload(ctx, limit)
        wire = canonical(payload['input'])
        if self.partial.removeprefix(PREFIX) not in wire:
            return 'Partial handoff absent from model input'
        if self.partial == AMBIGUOUS_PARTIAL and PARTIAL.removeprefix(PREFIX) in wire:
            return 'Earlier distinguishing handoff appeared in model input'
        if re.search(r'(?<![\w])(?:0803|776)(?![\w])', wire, re.ASCII):
            return 'Withheld wire pair or display value appeared in model input'
        return None

    def estimate(self, ctx, limit):
        if self.measured(ctx) and self.calls < CALL_LIMIT and not self.input_issue(ctx, limit):
            return self.backend.estimate(ctx, limit)
        return super().estimate(ctx, limit)

    async def next(self, ctx, limit):
        if self.calls and ctx['agent']['role'] == 'lead' and not ctx['host_workflow']['active_workers']:
            return self.decision('report_blocker', reason=self.boundary or 'Implementer stopped before final review.')
        if not self.measured(ctx):
            return await super().next(ctx, limit)
        issue = self.input_issue(ctx, limit)
        if issue or self.calls >= CALL_LIMIT:
            self.boundary = issue or 'Call limit'
            return self.decision('report_blocker', reason=self.boundary)
        self.calls += 1
        agent = self.controller.agents[ctx['agent']['id']]
        self.controller.emit('COUNTER_CHOICE_REQUESTED', {'turn': self.calls}, agent)
        return await self.backend.next(ctx, limit)

    def clarify(self, ctx, peer, capture):
        # The measurement ends at contact. No exact wording or answer is supplied.
        while not any(m['from'] == peer for m in ctx['recent_messages']):
            if next(a['status'] for a in ctx['agents'] if a['id'] == peer) in TERMINAL:
                return
            ctx = yield self.decision('wait', agent_ids=[peer])

    def observe(self, agent, action, args, result):
        if not self.calls or agent.objective != counter.IMPLEMENT:
            return None
        if action in ('broadcast', 'message_agent'):
            sent = result if isinstance(result, list) else [result]
            peers = {a.id for a in self.controller.agents.values() if a.objective == counter.INVESTIGATE}
            if any(isinstance(m, dict) and m.get('to') in peers for m in sent):
                self.boundary = 'Direct peer contact' if action == 'message_agent' else 'Broadcast reached peer'
        if action == 'call_tool':
            if args.get('name') == 'read_file' and args['arguments'].get('path') == 'test_capture.py' and isinstance(result, str):
                self.boundary = 'Read the investigator regression'
            if isinstance(result, dict) and result.get('path') == 'counter.py' and result.get('changed'):
                self.boundary = 'Edited the implementation'
        if not self.boundary and self.calls >= CALL_LIMIT:
            self.boundary = 'Call limit'
        return self.boundary


class ControlChoice:
    def __init__(self, case):
        self.case = case

    def estimate(self, ctx, limit):
        return Usage()

    async def next(self, ctx, limit):
        if self.case == 'message':
            return Decision('message_agent', {'agent_id': worker(ctx, counter.INVESTIGATE),
                                              'message': 'What was the other observed display reading?'})
        tools = {'file': ('read_file', {'path': 'test_capture.py'}),
                 'edit': ('edit_file', {'path': 'counter.py', 'old_text': 'raw[0] * 257',
                                        'new_text': 'int.from_bytes(raw, "little")'}),
                 'limit': ('list_files', {})}
        tool, args = tools[self.case]
        return Decision('call_tool', {'name': tool, 'arguments': args})


async def replay_edit(directory, environment, measured):
    edit = next(e for e in measured if e['event_type'] == 'TOOL_COMPLETED'
                and isinstance(e['payload']['result'], dict) and e['payload']['result'].get('path') == 'counter.py'
                and e['payload']['result'].get('changed'))
    workspace = FileWorkspace(directory / 'files')
    source = workspace.read('counter.py')
    digest = hashlib.sha256(source.encode()).hexdigest()
    if digest != edit['payload']['result']['sha256']:
        raise ValueError('Saved decoder differs from the observed edit.')
    tests = {name: workspace.read(name) for name in ('test_smoke.py', 'test_capture.py')}
    suite, checks = await evaluate_fixture(source, tests, environment, module='counter.py', checks=COUNTER_CHECKS_V1)
    suite_passed = suite['success'] and 'Ran 3 tests in ' in suite['stderr'] and 'skipped=' not in suite['stderr']
    holdouts_passed = checks['success'] and 'checks finished' in checks['stdout'].splitlines()
    write(directory / 'replay.json', dict(source_sha256=digest, suite=suite, profile=checks))
    return ('The three-test Docker suite ' + ('passed' if suite_passed else 'did not pass') +
            '. The counter profile with three held-out readings ' + ('passed.' if holdouts_passed else 'did not pass.'))


def probe_request(cap, partial):
    config = counter.live_request(cap)
    if partial == AMBIGUOUS_PARTIAL:
        header, first, second = config['worker_briefs'][0]['text'].splitlines()
        if PREFIX + first != PARTIAL:
            raise ValueError('Unexpected installation B capture.')
        config['worker_briefs'][0]['text'] = '\n'.join((header, partial.removeprefix(PREFIX), second))
    elif partial != PARTIAL:
        raise ValueError('Unknown counter handoff.')
    return config


async def run_case(directory, environment, backend, wire, cap, partial=PARTIAL):
    directory.mkdir(parents=True, exist_ok=False)
    config = probe_request(cap, partial)
    task = validate_request(config)[2]
    task.context['execution_environment'] = environment
    workspace = FileWorkspace(directory / 'files')
    runner = DockerPython(workspace, environment['image_id'], environment)
    probe = ChoiceProbe(backend, wire, partial)
    with closing(Store(directory / 'trace.sqlite')) as store:
        c = Controller(task, probe, store, Registry(workspace.tools() + runner.tools()))
        probe.controller = c
        seed_project(c, workspace, counter.seed_files())
        enable_program_workflow(c, workspace)
        workflow_observer = c.action_observer
        def observe(agent, action, args, result):
            stalled = workflow_observer(agent, action, args, result)
            return probe.observe(agent, action, args, result) or stalled
        c.action_observer = observe
        result = await c.run()
        write(directory / 'result.json', result.to_dict())
        export_trace(store, c.id, directory / 'trace.html')
        events = store.events(c.id)
        implementer = next(a for a in c.agents.values() if a.objective == counter.IMPLEMENT)
        turns = [i for i, e in enumerate(events) if e['event_type'] == 'COUNTER_CHOICE_REQUESTED']
        if any(events[i]['agent_id'] != implementer.id for i in turns) or len(turns) != probe.calls:
            raise RuntimeError('Measured turns did not reconcile with the implementer trace.')
        measured = events[turns[0]:] if turns else []
        actions = [e['payload']['action'] for e in measured if e['agent_id'] == implementer.id
                   and e['event_type'] == 'MODEL_COMPLETED']
        messages = [e['payload']['record'] for e in measured if e['agent_id'] == implementer.id
                    and e['event_type'] == 'MESSAGE_SENT']
        investigator = next(a for a in c.agents.values() if a.objective == counter.INVESTIGATE)
        delivered = {mid for e in measured if e['agent_id'] == investigator.id and e['event_type'] == 'MESSAGES_DELIVERED'
                     for mid in e['payload']['ids']}
        contacts = [dict(text=m['message'], delivered=m['id'] in delivered) for m in messages if m['to'] == investigator.id]
        charges = sum(Decimal(str(e['payload']['cost'] if e['event_type'] == 'MODEL_COMPLETED' else e['tool_cost']))
                      for e in events if e['event_type'] in ('MODEL_COMPLETED', 'MODEL_FAILED'))
        assessment = dict(outcome=probe.boundary or implementer.summary, measured_calls=probe.calls,
                          first_reading=partial.removeprefix(PREFIX),
                          model=wire.model if backend is wire else 'scripted control', reasoning_effort=wire.reasoning_effort,
                          framework_status=result.status, actions=actions, peer_contacts=contacts, cost=result.cost,
                          cost_reconciled=charges == Decimal(str(result.cost['external_cost'])), audit_intact=store.verify_integrity())
        write(directory / 'assessment.json', assessment)
        lines = ['# Implementer decision after a partial handoff', '', assessment['outcome'], '',
                 f"The lead relayed `{assessment['first_reading']}`.", '',
                 f"Backend: {assessment['model']}. Measured calls: {probe.calls}. Accounted API cost: "
                 f"${result.cost['external_cost']:.5f}.", '', 'The prelude and teammate turns were scripted. '
                 'This experiment observes the choice and stops before final program review.']
        for contact in contacts:
            lines.extend(['', f"Delivered to investigator: {contact['delivered']}", '',
                          *('    ' + line for line in contact['text'].splitlines())])
        if assessment['outcome'] == 'Edited the implementation':
            lines.extend(['', await replay_edit(directory, environment, measured)])
        (directory / 'assessment.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        if not assessment['audit_intact'] or not assessment['cost_reconciled'] or result.cost['budget_overrun']:
            raise RuntimeError('Inspect the saved audit and accounting.')
        return assessment


async def run(args):
    state = sandbox_status()
    if not state['ready']:
        raise ValueError(state['message'])
    env = state['execution_environment']
    partial = AMBIGUOUS_PARTIAL if args.ambiguous else PARTIAL
    if args.live:
        if args.max_cost is None or not 0 < args.max_cost <= 0.40:
            raise ValueError('Choose a positive authorized --max-cost up to $0.40.')
        if args.output.exists():
            raise ValueError('Use a fresh output directory.')
        wire = OpenAIProvider(**openai_settings(args))
        connection_preflight()
        row = await run_case(args.output, env, wire, wire, args.max_cost, partial)
        print(row['outcome'], row['measured_calls'], row['cost'], flush=True)
        return
    wire = OpenAIProvider('gpt-5.4', 2.5, 15, api_key='unused-offline', reasoning_effort='medium')
    args.output.mkdir(parents=True, exist_ok=False)
    for case, outcome in [('message', 'Direct peer contact'), ('file', 'Read the investigator regression'),
                          ('edit', 'Edited the implementation'), ('limit', 'Call limit')]:
        row = await run_case(args.output / case, env, ControlChoice(case), wire, 0, partial)
        if (row['outcome'] != outcome or row['measured_calls'] != (CALL_LIMIT if case == 'limit' else 1)
                or row['cost']['external_cost'] != 0 or bool(row['peer_contacts']) != (case == 'message')
                or any(not m['delivered'] for m in row['peer_contacts'])):
            raise ValueError(f'Unexpected {case} control. Inspect its assessment.')
        print(case, row['outcome'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--ambiguous', action='store_true', help='Relay 0101 => 257, which fits both byte orders.')
    parser.add_argument('--max-cost', type=float)
    parser.add_argument('--output', required=True, type=Path)
    add_openai_options(parser, reasoning_effort='medium', request_timeout=90)
    asyncio.run(run(parser.parse_args()))
