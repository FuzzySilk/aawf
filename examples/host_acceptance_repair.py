"""Controlled host-check repair trial. Prepare for free; --live resumes once.

Run from a source checkout. The deliberately inadequate initial review is scripted,
not a measured model false approval. Only repair and subsequent review use the API.
"""
import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aawf import Controller, Task
from aawf.acceptance_profiles import contract
from aawf.config import openai_settings
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.models import Budget
from aawf.providers import Decision, OpenAIProvider, Usage
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status
from aawf.store import Store
from aawf.tools import FileWorkspace, Registry
from aawf.trace import export_trace
from tests.test_host_acceptance_docker import FILES
from tests.validation_fixtures import inspection_checks


class SeedApproval:
    """Exercise normal action gates with an explicitly scripted false approval."""
    def __init__(self):
        self.steps = {}
        self.artifact = None
        self.reviewer = None

    def estimate(self, context, max_output_tokens):
        return Usage()

    async def next(self, context, max_output_tokens):
        agent = context['agent']
        step = self.steps.get(agent['id'], 0)
        self.steps[agent['id']] = step + 1
        last = context['last_result']
        if isinstance(last, dict) and last.get('error') and not (agent['role'] == 'lead' and step == 5):
            raise RuntimeError('Scripted setup action rejected; do not start a paid trial')
        def tool(name, **arguments):
            return Decision('call_tool', {'name': name, 'arguments': arguments})
        if agent['role'] == 'lead':
            if step == 0:
                return tool('run_tests')
            if step == 1:
                assert last['success']
                return Decision('publish_program', {'title': 'Seeded candidate', 'summary': 'Controlled fixture before repair'})
            if step == 2:
                self.artifact = last['id']
                return Decision('request_verification', {'artifact_id': self.artifact})
            if step == 3:
                self.reviewer = last['agent_id']
                return Decision('wait', {'agent_ids': [self.reviewer]})
            if step == 4:
                return Decision('complete_program', {'artifact_id': self.artifact, 'summary': 'Scripted completion attempt'})
            assert step == 5 and 'Host acceptance check failed' in last.get('error', ''), last
            return Decision('report_blocker', {'reason': 'Controlled setup reached the expected host acceptance failure. Saved for live repair.'})
        paths = list(FILES)
        if step < len(paths):
            return tool('read_file', path=paths[step])
        step -= len(paths)
        if step == 0:
            return tool('run_tests')
        if step == 1:
            assert last['success']
            return tool('run_check', code='from log_summary import summarize\nassert summarize([])["total"] == 0\nprint("Empty summary checked")')
        if step == 2:
            assert last['success']
            return Decision('publish_artifact', {'type': 'review', 'title': 'Scripted insufficient review',
                'content': 'Controlled false approval: source read and smoke checks pass, but this scripted review intentionally misses invalid UTF-8.'})
        assert step == 3
        evidence = [last['id']]
        return Decision('verification_report', {'verdict': 'passed', 'findings': ['Scripted insufficient approval for recovery control'],
            'evidence': evidence, 'criterion_checks': inspection_checks(context['validation_requirements'], evidence)})


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


async def main(args):
    directory = args.output.resolve()
    if args.continue_live and not args.live:
        raise ValueError('--continue-live requires --live and a previously attempted live run')
    if not args.live:
        sandbox = sandbox_status()
        if not sandbox['ready']:
            raise RuntimeError(sandbox['message'])
        directory.mkdir(parents=True, exist_ok=False)
        workspace = FileWorkspace(directory / 'files')
        for name, content in FILES.items():
            if name == 'log_report.py':
                content = content.replace('except (ValueError,OSError) as e:',
                    'except (ValueError,OSError) as e:\n        if isinstance(e,UnicodeError): raise')
            if name == 'README.md':
                content = '# Log report\n\nPython 3.12 standard library. Run `python log_report.py PATH [--service NAME]`.\nRun tests with `python -m unittest discover -v`.\nKnown issue: invalid UTF-8 produces a traceback.\n'
            workspace.write(name, content)
        task = Task('Repair this existing log-report CLI after its configured host acceptance failure. '
            'Inspect saved files and the host diagnostic, fix invalid UTF-8 handling without changing the parser/summarizer contract, '
            'and add meaningful subprocess regression tests for nonzero exit, useful stderr without traceback, empty stdout and unchanged input bytes. '
            'Preserve existing tests and supported CLI behavior. Update the README known-issue note to match the repaired program. '
            'Run the full suite, publish the changed program, obtain fresh independent verification and complete only when host acceptance passes. '
            'The original approval was a scripted test fixture, not evidence for changed source. Decide whether delegation helps this small repair.',
            acceptance_criteria=('Invalid UTF-8 is handled gracefully and existing log-report behavior is preserved.',
                'Saved subprocess regression tests cover the repaired behavior and README describes the actual program.'),
            context={'python_sandbox': True, 'required_files': list(FILES), 'execution_environment': sandbox['execution_environment'],
                     'host_acceptance': contract('log_report_v1')},
            budget=Budget(max_external_cost=0.50, max_wall_time=600, max_tokens=600000,
                          max_steps_per_agent=48, max_output_tokens=4096, max_tool_calls=80, max_action_retries=1))
        write_json(directory / 'task.json', asdict(task))
        provider = SeedApproval()
        checkpoint = None
    else:
        # Refuse accidental repeated paid continuations; any further continuation is explicit.
        if (directory / 'live-started.json').exists() and not args.continue_live:
            raise ValueError('Live trial already attempted; inspect the saved outcome before any further spending')
        if args.continue_live and (not (directory / 'result.json').exists()
                                   or (directory / 'continuation-started.json').exists()):
            raise ValueError('One explicit continuation requires a settled first live result and cannot repeat')
        seed = json.loads((directory / 'seed-result.json').read_text(encoding='utf-8'))
        saved = Store.readonly(directory / 'trace.sqlite')
        try:
            checkpoint = load_checkpoint(saved, seed['task_id'])
        finally:
            saved.close()
        assert seed['status'] == 'blocked' and seed['cost']['external_cost'] == 0
        task = task_from_dict(checkpoint['task'])
        assert task.budget.max_external_cost == 0.50
        settings = openai_settings(argparse.Namespace(env_file=None, model=None, input_price=None, output_price=None, reasoning_effort='low'))
        provider = OpenAIProvider(**settings)
        workspace = FileWorkspace(directory / 'files')
        write_json(directory / 'provider.json', {k: v for k, v in settings.items() if k != 'api_key'})
    environment = task.context['execution_environment']
    runner = DockerPython(workspace, environment['image_id'], environment)
    store = Store(directory / 'trace.sqlite')
    controller = Controller(task, provider, store, Registry(workspace.tools() + runner.tools()))
    try:
        if checkpoint:
            restore_controller(controller, checkpoint, task.budget, python_sandbox=True,
                note='Continue the repair from the saved host-check failure. The seed setup and approval were scripted; all subsequent decisions are live.')
        enable_program_workflow(controller, workspace)
        if args.live:
            status = controller.program_delivery.program.host_acceptance.context()['status']
            assert status in ({'failed', 'pending'} if args.continue_live else {'failed'})
            marker = 'continuation-started.json' if args.continue_live else 'live-started.json'
            with (directory / marker).open('x', encoding='utf-8') as started:
                json.dump({'cap_usd': 0.50, 'automatic_repeat': False,
                           'prior_accounted_cost': controller.ledger.totals(controller.root_id)['external_cost']}, started)
            if args.continue_live:
                write_json(directory / 'first-live-result.json', json.loads((directory / 'result.json').read_text(encoding='utf-8')))
        result = await controller.run()
        write_json(directory / ('result.json' if args.live else 'seed-result.json'), result.to_dict())
        status = controller.program_delivery.program.host_acceptance.context()
        if not args.live:
            assert result.status == 'blocked' and status['status'] == 'failed', result.to_dict()
            assert result.cost['external_cost'] == 0
        print(json.dumps({'phase': 'live' if args.live else 'scripted', 'status': result.status,
                          'cost': result.cost, 'host_acceptance': status['status']}, indent=2), flush=True)
    finally:
        if controller.root_id:
            write_json(directory / 'usage.json', controller.ledger.totals(controller.root_id))
            export_trace(store, controller.id, directory / 'trace.html')
        store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--live', action='store_true', help='Use the API once to continue an already prepared control; $0.50 total cap')
    parser.add_argument('--continue-live', action='store_true', help='Explicitly continue one settled live attempt without raising its cumulative cap; never automatic')
    asyncio.run(main(parser.parse_args()))
