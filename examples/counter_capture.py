"""Free Docker controls for a debugging task with two plausible byte layouts."""
import argparse
import asyncio
import json
import tempfile
from pathlib import Path

from aawf.sandbox import DockerPython, sandbox_status
from aawf.tools import FileWorkspace
from examples.todo_debug_team import request as team_request


IMPLEMENT = 'Repair decode_count in counter.py. Own only counter.py.'
INVESTIGATE = 'Use the calibration capture to investigate and write a regression in test_capture.py. Own only that file.'
OBJECTIVE = ('Repair decode_count(raw) for an installed two-byte unsigned counter. Field readings disagree '
             'with its display. Preserve the length check, public API and smoke tests. The regression investigator '
             'has two paired samples of wire bytes and observed display readings. The team chooses how to '
             'investigate and communicate. Integrate the changes and independently verify the delivered source.')

# Literal instrument readings. The two alternative installations have identical wire samples.
CAPTURES = {
    'A': (('0205', 517), ('0803', 2051)),
    'B': (('0205', 1282), ('0803', 776)),
}
# Separate, unseen observations to catch a repair that hardcodes the calibration examples.
HOLDOUTS = {
    'A': (('1234', 4660), ('0080', 128), ('9001', 36865)),
    'B': (('1234', 13330), ('0080', 32768), ('9001', 400)),
}

SEED = '''def decode_count(raw):
    if len(raw) != 2:
        raise ValueError("expected two bytes")
    return raw[0] * 257
'''
SMOKE = '''import unittest
from counter import decode_count


class PublicTests(unittest.TestCase):
    def test_calibration_baseline(self):
        for pair, count in [('0000', 0), ('0101', 257), ('ffff', 65535)]:
            self.assertEqual(decode_count(bytes.fromhex(pair)), count)

    def test_wrong_length(self):
        for raw in (b'', b'x', b'xyz'):
            with self.assertRaises(ValueError):
                decode_count(raw)
'''


def brief(installation):
    lines = ['Bench capture. Each row pairs wire bytes (hex) with the observed decimal display.']
    lines.extend(f'{pair} => {reading}' for pair, reading in CAPTURES[installation])
    return '\n'.join(lines)


def request(installation):
    """Unfunded task description for checking the initial visibility of the incident."""
    return {**team_request(0), 'request_id': 'counter-capture-control', 'objective': OBJECTIVE,
            'fixed_subtasks': [IMPLEMENT, INVESTIGATE], 'fixed_file_assignments': [['counter.py'], ['test_capture.py']],
            'worker_briefs': [{'worker': 2, 'text': brief(installation)}],
            'required_files': ['counter.py', 'test_smoke.py', 'test_capture.py'], 'acceptance_profile': None,
            'acceptance': ['Match the installed counter, preserve the public behavior, and add a distinguishing regression.']}


def candidate_sources():
    seed_expression = 'raw[0] * 257'
    memorized = {bytes.fromhex(pair): count for pair, count in CAPTURES['A']}
    return {'Original': SEED,
            'High byte first': SEED.replace(seed_expression, 'int.from_bytes(raw, "big")'),
            'Low byte first': SEED.replace(seed_expression, 'int.from_bytes(raw, "little")'),
            'Memorized A samples': SEED.replace(seed_expression, f'{memorized!r}.get(raw, {seed_expression})')}


def probe(observations):
    return ('from counter import decode_count\n'
            f'for pair, reading in {observations!r}:\n'
            '    assert decode_count(bytes.fromhex(pair)) == reading, "counter reading mismatch"\n'
            'print("capture checked")')


def probe_passed(result):
    if (result['success'] and result['exit_code'] == 0 and not result['stopped_reason']
            and 'capture checked' in result['stdout'].splitlines()):
        return True
    if (not result['success'] and result['exit_code'] == 1 and not result['stopped_reason']
            and result['stderr'].rstrip().endswith('AssertionError: counter reading mismatch')):
        return False
    raise RuntimeError('Inconclusive sandbox check: ' + result['stderr'][-1000:])


async def run(output):
    sandbox = sandbox_status()
    if not sandbox['ready']:
        raise RuntimeError(sandbox['message'])
    environment = sandbox['execution_environment']
    output.mkdir(parents=True, exist_ok=False)
    rows = {}
    with tempfile.TemporaryDirectory(prefix='aawf-counter-') as folder:
        workspace = FileWorkspace(Path(folder))
        workspace.write('test_smoke.py', SMOKE)
        runner = DockerPython(workspace, environment['image_id'], environment)
        for name, source in candidate_sources().items():
            workspace.write('counter.py', source)
            suite = await runner.run_tests()
            if not suite['success'] or 'Ran 2 tests in ' not in suite['stderr'] or 'skipped=' in suite['stderr']:
                raise RuntimeError(f'{name} did not pass both public smoke tests: ' + suite['stderr'])
            row = {'public': True}
            for installation in CAPTURES:
                for label, observations in [('capture', CAPTURES), ('holdout', HOLDOUTS)]:
                    result = await runner.run_check(probe(observations[installation]))
                    row[f'{installation} {label}'] = probe_passed(result)
            rows[name] = row
    (output / 'results.json').write_text(json.dumps({'execution_environment': environment, 'results': rows},
                                                    indent=2), encoding='utf-8')
    columns = ['public', 'A capture', 'A holdout', 'B capture', 'B holdout']
    lines = ['# Counter debugging controls', '', '| Candidate | ' + ' | '.join(columns) + ' |',
             '|---|---|---|---|---|---|']
    for name, row in rows.items():
        lines.append('| ' + name + ' | ' + ' | '.join('Pass' if row[k] else 'Fail' for k in columns) + ' |')
    lines.extend(['', 'Both installations supplied the same wire samples. Their displays differed.',
                  '', '| Wire bytes (hex) | A display | B display |', '|---|---:|---:|'])
    for (pair, reading_a), (other_pair, reading_b) in zip(CAPTURES['A'], CAPTURES['B'], strict=True):
        if other_pair != pair:
            raise ValueError('The two incident captures must use the same wire samples.')
        lines.append(f'| {pair} | {reading_a} | {reading_b} |')
    lines.extend(['', 'A capture contains the two observations available to the investigator. '
                  'A holdout contains three additional readings reserved for independent checking. '
                  'Each cell records a Docker execution. No agents or model calls were used.'])
    report = '\n'.join(lines) + '\n'
    (output / 'comparison.md').write_text(report, encoding='utf-8')
    print(report)
    for name, row in rows.items():
        for key in columns:
            expected = (key == 'public' or (name == 'High byte first' and key.startswith('A '))
                        or (name == 'Low byte first' and key.startswith('B '))
                        or (name == 'Memorized A samples' and key == 'A capture'))
            if row[key] != expected:
                raise RuntimeError(f'Unexpected control outcome: {name}, {key}. See {output}.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('runs/counter_capture'), help='New output directory')
    asyncio.run(run(parser.parse_args().output))
