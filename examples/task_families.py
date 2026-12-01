"""List representative AAWF workloads, or run their free acceptance controls."""
import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


@dataclass(frozen=True)
class Case:
    family: str
    task: str
    organization: str
    evidence: str
    limitation: str
    control: tuple


CASES = {
    'release': Case('constraint reasoning', 'examples/swarm_schedule.py', 'same-problem exploration',
        'Host checks dependency order, maintenance windows and resource exclusivity.',
        'Feasibility and peer influence are separate outcomes.',
        ('examples.swarm_schedule',)),
    'storage': Case('hidden-cause debugging', 'examples/todo_debug_team.py --private-repro', 'worker decomposition',
        'Docker checks original bytes, refused writes and the effect of an intervening external repair.',
        'The regression worker receives the incident brief. The implementer can also infer the bug from code.',
        ('examples.todo_debug_team', '--private-repro')),
    'research': Case('source-grounded research', 'examples/sqlite_backup_research.json', 'adaptive investigation',
        'Use the independent SQLite coverage checklist alongside claim-level source support.',
        'The recorded approved SQLite answer missed required details. Free synthetic reviewer controls test scoring; they do not repeat the live web task.',
        ('unittest', 'tests.test_research_evaluation', '-q')),
    'program': Case('component programming', 'examples/log_report_team.py', 'worker decomposition',
        'Docker grades the reference log-report program and three planted defects against host behavior checks.',
        'File retention shows contribution; it does not establish that coordination improved the code.',
        ('examples.log_report_team',)),
    'memo': Case('knowledge synthesis and writing', 'examples/writing_brief.py', 'adaptive synthesis',
        'Check the structured decision and totals, then assess the prose against the three supplied documents.',
        'The mechanical checks alone cannot establish that every sentence is supported.',
        ('examples.writing_brief',)),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--check', choices=['all', *CASES])
    args = parser.parse_args()
    if not args.check:
        if args.json:
            print(json.dumps({key:asdict(case) for key, case in CASES.items()}, indent=2))
        else:
            for key, case in CASES.items():
                print(f'{key}: {case.family} ({case.organization})\n  {case.task}\n  {case.evidence}\n  {case.limitation}')
        return
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory() as tmp:
        keys = CASES if args.check == 'all' else [args.check]
        for key in keys:
            command = [sys.executable, '-m', *CASES[key].control]
            if key == 'program':
                command.extend(['--output', str(Path(tmp)/'program')])
            print(f'Checking {key}', flush=True)
            subprocess.run(command, check=True, cwd=root)


if __name__ == '__main__':
    main()
