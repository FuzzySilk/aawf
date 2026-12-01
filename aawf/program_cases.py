"""Versioned, small software benchmarks with host-owned behavioral checks.

Only objective, criteria, assignments and seed files are supplied to agents.
Check source stays on the host until post-run grading in the Docker sandbox.
"""
from dataclasses import dataclass, field
import hashlib

from .store import canonical


@dataclass(frozen=True)
class ProgramCase:
    name: str
    objective: str
    criteria: tuple[str, ...]
    required_files: tuple[str, ...]
    fixed_subtasks: tuple[str, ...]
    checks: str
    seed_files: dict[str, str] = field(default_factory=dict)
    version: int = 1
    fixed_files: tuple[tuple[str, ...], ...] = ()

    def fingerprint(self):
        return hashlib.sha256(canonical({
            'name': self.name, 'version': self.version, 'objective': self.objective,
            'criteria': self.criteria, 'required_files': self.required_files,
            'fixed_subtasks': self.fixed_subtasks, 'checks': self.checks,
            'seed_files': self.seed_files, 'fixed_files': self.fixed_files}).encode()).hexdigest()


CSV_CHECKS = r'''
import json, subprocess, sys, tempfile
from pathlib import Path
from csv_report import summarize
assert summarize('category,amount\n') == {}
assert summarize('category,amount\n food ,12\nfood,-5\ntravel,0\n') == {'food': 7, 'travel': 0}
assert summarize('category,amount\n"a,b",+9\n"a,b",001\ncafé,-2\n') == {'a,b': 10, 'café': -2}
for text in ('', 'amount\n2\n', 'category,amount\nx,1.5\n', 'category,amount\n ,2\n',
             'category,amount\nx,\n', 'category,amount\nx,2,extra\n', 'category,amount\nx\n'):
    try:
        summarize(text)
    except ValueError:
        pass
    else:
        raise AssertionError('Invalid CSV accepted: ' + repr(text))
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder)/'input.csv'
    path.write_text('category,amount\nred,4\nred,-8\nblue,2\n', encoding='utf-8')
    before = path.read_bytes()
    proc = subprocess.run([sys.executable, 'csv_report.py', str(path)], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {'red': -4, 'blue': 2}
    assert path.read_bytes() == before
    path.write_text('category,amount\nx,nope\n', encoding='utf-8')
    for target in (path, Path(folder)/'missing.csv'):
        proc = subprocess.run([sys.executable, 'csv_report.py', str(target)], capture_output=True, text=True, timeout=10)
        assert proc.returncode == 2 and proc.stderr.strip() and not proc.stdout.strip()
        assert 'Traceback' not in proc.stderr
'''

TOOLKIT_CHECKS = r'''
import json, subprocess, sys, tempfile
from pathlib import Path
from text_stats import analyze
from line_filter import select_lines
for text in ('', 'one two\nTHREE\n', '\n\n', 'abc-123 café\r\nZ', 'a\rb\r\nc\n'):
    import re
    assert analyze(text) == {'lines': len(text.splitlines()), 'words': len(re.findall(r'[A-Za-z0-9]+', text)), 'characters': len(text)}
assert select_lines('Alpha\nbeta\nALPHA\n', 'alpha') == []
assert select_lines('Alpha\nbeta\nALPHA\n', 'alpha', True) == ['Alpha', 'ALPHA']
assert select_lines('a.b\naxb\n', '.') == ['a.b']
assert select_lines('Straße\nSTRASSE\nother\n', 'strasse', True) == ['Straße', 'STRASSE']
assert select_lines('x\n\ny\n', '') == ['x', '', 'y']
assert select_lines('', '') == []
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder)/'input.txt'
    text = 'Alpha 123\nbeta\nALPHA!\n'
    path.write_text(text, encoding='utf-8'); before = path.read_bytes()
    commands = [(['stats', str(path)], analyze(text)),
                (['find', str(path), 'alpha', '--ignore-case'], ['Alpha 123', 'ALPHA!']),
                (['find', str(path), 'no match'], [])]
    for args, expected in commands:
        proc = subprocess.run([sys.executable, 'toolbox.py', *args], capture_output=True, text=True, timeout=10)
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout) == expected
    assert path.read_bytes() == before
    for args in (['stats', str(Path(folder)/'missing')], ['find', str(path), 'x', '--unknown']):
        proc = subprocess.run([sys.executable, 'toolbox.py', *args], capture_output=True, text=True, timeout=10)
        assert proc.returncode == 2 and proc.stderr.strip() and not proc.stdout.strip()
        assert 'Traceback' not in proc.stderr
'''

STORAGE_CHECKS = r'''
import json, tempfile
from pathlib import Path
from unittest.mock import patch
from task_store import StorageError, load_tasks, save_tasks
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder)/'tasks.json'
    assert load_tasks(path) == [] and not path.exists()
    good = [{'id': 1, 'text': 'Buy café supplies', 'done': False}, {'id': 2, 'text': 'Done', 'done': True}]
    save_tasks(path, good)
    assert load_tasks(path) == good
    for bad in ('{broken', '{}', '[1]', '[{"id":true,"text":"x","done":false}]',
                '[{"id":1,"text":" ","done":false}]', '[{"id":1,"text":"x","done":1}]',
                '[{"id":1,"text":"x","done":false},{"id":1,"text":"y","done":true}]'):
        path.write_text(bad, encoding='utf-8'); before = path.read_bytes()
        for operation in (lambda: load_tasks(path), lambda: save_tasks(path, good)):
            try: operation()
            except StorageError: pass
            else: raise AssertionError('Damaged storage accepted or overwritten')
            assert path.read_bytes() == before
    damaged_bytes = bytes([255, 254, 0])
    path.write_bytes(damaged_bytes)
    for operation in (lambda: load_tasks(str(path)),
                      lambda: save_tasks(str(path), []),
                      lambda: save_tasks(path, good)):
        try: operation()
        except StorageError: pass
        else: raise AssertionError('Invalid encoding accepted')
        assert path.read_bytes() == damaged_bytes, 'Save after failed load changed unreadable bytes'
    path.write_text(json.dumps(good), encoding='utf-8'); before = path.read_bytes()
    for invalid in ([{'id': 0, 'text': 'x', 'done': False}], [{'id': 3, 'text': '', 'done': False}], {}):
        try: save_tasks(path, invalid)
        except StorageError: pass
        else: raise AssertionError('Invalid save input accepted')
        assert path.read_bytes() == before
    with patch('os.replace', side_effect=OSError('simulated atomic replacement failure')):
        try: save_tasks(path, [])
        except OSError: pass
        except StorageError: pass
        else: raise AssertionError('Expected replacement error')
    assert path.read_bytes() == before
    assert sorted(p.name for p in Path(folder).iterdir()) == ['tasks.json'], 'Temporary file leaked'
    save_tasks(path, [])
    assert load_tasks(path) == []
'''


def program_cases():
    common = ' Use only the Python standard library. Save unittest tests and a README with launch/test instructions. Run the full suite in the sandbox. Decide whether useful delegation fits the budget.'
    return [
        ProgramCase('csv_totals',
            'Build csv_report.py with summarize(text) and CLI python csv_report.py INPUT.csv. '
            'Parse CSV headers category,amount. Strip outer whitespace from categories and amounts. '
            'Categories must be nonempty; amounts must be signed or unsigned ASCII base-10 integers. '
            'Sum by category into a dictionary; support CSV quoting and Unicode categories. '
            'Header-only input returns {}. Empty input, missing required headers, invalid values, '
            'or rows with extra/missing fields raise ValueError. The CLI prints only the JSON result '
            'on success, and exits 2 with a stderr explanation and no stdout/traceback on bad input '
            'or inaccessible files. Never modify input files.' + common,
            ('Correct totals and input validation, including quoting, negative amounts and empty data.',
             'CLI emits JSON on success and handles invalid input/files as specified without modifying input.',
             'Tests cover normal and error behavior; README explains usage and tests.'),
            ('csv_report.py', 'test_csv_report.py', 'README.md'),
            ('Implement csv_report.py including summarize(text) and the CLI; own only that file.',
             'Write test_csv_report.py covering summarize and CLI behavior; coordinate the interface with the lead.',
             'Write README.md with concrete usage, error behavior and test commands; coordinate with the lead.'),
            CSV_CHECKS, version=2,
            fixed_files=(('csv_report.py',), ('test_csv_report.py',), ('README.md',))),
        ProgramCase('text_toolkit',
            'Build a small modular text-analysis toolkit. text_stats.py exports analyze(text), returning '
            'exactly {lines, words, characters}: lines=len(text.splitlines()), words are runs matching '
            '[A-Za-z0-9]+, and characters=len(text) in Unicode code points. line_filter.py exports '
            'select_lines(text, pattern, ignore_case=False), returning matching splitlines() entries '
            'in order using literal substring search; ignore_case uses Unicode casefold on both strings. '
            'An empty pattern matches every existing line. toolbox.py provides CLI commands '
            'python toolbox.py stats INPUT.txt and python toolbox.py find INPUT.txt PATTERN [--ignore-case]. '
            'Read UTF-8; print exactly one JSON object/list to stdout. Invalid arguments or inaccessible '
            'input exit 2 with a stderr explanation, no stdout result and no traceback. Never modify '
            'input files. Save integration tests in test_toolbox.py. Modules must be importable without '
            'running the CLI.' + common,
            ('Statistics and literal filtering obey the defined interfaces, including empty, Unicode and newline cases.',
             'Both CLI commands integrate the modules and produce correct JSON; errors are clean and inputs preserved.',
             'Unittest tests cover modules, CLI and errors; README has reproducible examples and test instructions.'),
            ('text_stats.py', 'line_filter.py', 'toolbox.py', 'test_toolbox.py', 'README.md'),
            ('Implement text_stats.py analyze(text) with the exact task contract. Publish its interface and test findings; own only this module.',
             'Implement line_filter.py select_lines(text, pattern, ignore_case=False) with literal/casefold matching. Publish interface and test findings; own only this module.',
             'Implement toolbox.py CLI integrating text_stats.analyze and line_filter.select_lines. Coordinate interfaces; own only toolbox.py. The lead integrates tests and README.'),
            TOOLKIT_CHECKS, version=2,
            fixed_files=(('text_stats.py',), ('line_filter.py',), ('toolbox.py',))),
        ProgramCase('storage_repair',
            'Repair the supplied task_store.py. Preserve its public API: StorageError, load_tasks(path), '
            'save_tasks(path, tasks), accepting pathlib.Path or string paths. A valid document is a list '
            'of dictionaries with exactly id (positive int, not bool), text (nonblank str), done (bool); '
            'IDs must be unique. Missing storage loads as [] without creating a file. Invalid JSON or '
            'schema raises StorageError. Saving must validate both the new data and any existing storage; '
            'refuse to overwrite damaged existing data and preserve its original bytes. Write valid '
            'updates atomically using a temporary file in the destination directory and os.replace; '
            'if replacement fails, preserve existing bytes, remove the temporary file and raise '
            'StorageError or OSError. Round-trip Unicode. Extend test_task_store.py beyond its seeded '
            'happy-path coverage.' + common,
            ('Load/save strictly validate task records, handle missing files and round-trip valid Unicode data.',
             'Damaged existing storage and invalid new data cannot silently destroy saved bytes.',
             'Updates use atomic replacement with cleanup on failure; tests and README cover these guarantees.'),
            ('task_store.py', 'test_task_store.py', 'README.md'),
            ('Repair task_store.py load/schema validation; coordinate shared-file edits with the lead and storage writer.',
             'Investigate atomic saving and damaged-data preservation; send a concrete proposed fix to the lead without editing task_store.py concurrently.',
             'Extend test_task_store.py with validation, corruption and replacement-failure cases; coordinate API expectations with the lead.'),
            STORAGE_CHECKS,
            {'task_store.py': 'import json\nfrom pathlib import Path\nclass StorageError(Exception): pass\ndef load_tasks(path):\n    try: return json.loads(Path(path).read_text(encoding="utf-8"))\n    except (OSError, ValueError): return []\ndef save_tasks(path, tasks):\n    Path(path).write_text(json.dumps(tasks), encoding="utf-8")\n',
             'test_task_store.py': 'import tempfile, unittest\nfrom pathlib import Path\nfrom task_store import load_tasks, save_tasks\nclass Tests(unittest.TestCase):\n    def test_round_trip(self):\n        with tempfile.TemporaryDirectory() as d:\n            p=Path(d)/"tasks.json"\n            save_tasks(p, [])\n            self.assertEqual(load_tasks(p), [])\n',
             'README.md': 'Task storage module. Run tests with python -m unittest discover.\n'},
            version=3, fixed_files=(('task_store.py',), (), ('test_task_store.py',))),
    ]
