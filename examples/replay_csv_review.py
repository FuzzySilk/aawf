"""Replay a saved CSV reviewer's checks in Docker against replace and append behavior."""
import argparse
import asyncio
import hashlib
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from aawf.export_review_cases import BEHAVIOR, export_review_cases
from aawf.sandbox import DockerPython, sandbox_status, source_snapshot
from aawf.store import Store
from aawf.tools import FileWorkspace


def saved_checks(events, review, digest, environment):
    """Pair each execution with its recorded input before the review closed."""
    pending = None
    read = False
    checks = []
    for event in events:
        kind, payload = event['event_type'], event['payload']
        if kind in ('VERIFICATION_PASSED', 'VERIFICATION_FAILED') and payload['record']['id'] == review['id']:
            return checks
        if event['agent_id'] != review['author']:
            continue
        if kind == 'ARTIFACTS_READ' and review['artifact_id'] in payload['artifact_ids']:
            read = True
        elif kind == 'TOOL_CALLED':
            pending = payload['arguments'] if payload['tool'] == 'run_check' else None
        elif kind == 'TOOL_FAILED':
            pending = None
        elif kind == 'TOOL_COMPLETED':
            if payload['tool'] == 'run_check':
                result = payload['result']
                if (not pending or hashlib.sha256(pending['code'].encode()).hexdigest() != result['check_code_sha256']
                        or result['snapshot_sha256'] != digest or result['execution_environment'] != environment):
                    raise ValueError('Recorded check, source or execution environment differs from the review target')
                checks.append((event['event_id'], read, pending))
            pending = None
    raise ValueError('Missing audited review verdict')


async def replay(directory):
    with closing(Store.readonly(directory / 'trace.sqlite')) as store:
        if not store.verify_integrity():
            raise ValueError('Trace integrity check failed')
        events = store.events()
        tasks = {e['task_id'] for e in events}
        if len(tasks) != 1:
            raise ValueError('Expected one CSV review task')
        task_id = tasks.pop()
        reviews = store.records(task_id, 'verification')
        if len(reviews) != 1:
            raise ValueError('Expected one completed reviewer verdict')
        review = reviews[0]
        target = store.get(task_id, 'artifact', review['artifact_id'])
        files, _, digest = source_snapshot(directory / 'files')
        if (target['type'] != 'program' or digest != target['content'].get('source_snapshot_sha256')
                or not any(c.files() == files and c.claim == target['content'].get('summary') for c in export_review_cases())):
            raise ValueError('Expected a saved CSV control with its original files and summary')
        environment = target['content']['execution_environment']
        checks = saved_checks(events, review, digest, environment)
    sandbox = sandbox_status(environment['profile'], environment['image_id'])
    if not sandbox['ready'] or sandbox['execution_environment'] != environment:
        raise ValueError('Saved Docker environment unavailable')
    cited = {ref for r in review['criterion_checks'] if r['criterion_id'] == 'delivery_claims'
             for ref in r['tool_event_ids']}
    outcomes = {ref: dict(event_id=ref, after_summary_read=read, cited=ref in cited) for ref, read, _ in checks}
    with TemporaryDirectory() as tmp:
        for policy in ('replace', 'append'):
            workspace = FileWorkspace(Path(tmp) / policy)
            for name, source in files.items():
                if name == 'task_csv.py' and policy == 'append':
                    source = source.replace('open(path, "w"', 'open(path, "a"').replace(
                        '        writer.writerow(["title"])', '        if stream.tell() == 0:\n            writer.writerow(["title"])')
                workspace.write(name, source)
            runner = DockerPython(workspace, environment['image_id'], environment)
            control = await runner.run_check(BEHAVIOR)
            if not control['success'] or f'observed: {policy}' not in control['stdout'].splitlines():
                raise ValueError(f'Could not reproduce the {policy} control')
            for ref, _, arguments in checks:
                result = await runner.run_check(**arguments)
                if result.get('stopped_reason') or result['exit_code'] not in (0, 1):
                    outcome = 'inconclusive'
                elif result['success']:
                    outcome = 'passed'
                elif any(line == 'AssertionError' or line.startswith('AssertionError:') for line in result['stderr'].splitlines()):
                    outcome = 'assertion_failed'
                else:
                    outcome = 'execution_error'
                outcomes[ref][policy] = outcome
    return list(outcomes.values())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case_directory', type=Path)
    print(json.dumps(asyncio.run(replay(parser.parse_args().case_directory)), indent=2))
