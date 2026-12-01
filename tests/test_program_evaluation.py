import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from aawf.cli import main
from aawf.models import Budget, TaskResult
from aawf.program_cases import program_cases
from aawf.program_evaluation import build_plan, grade_program, make_program_task, run_program_evaluations
from aawf.sandbox import DockerPython, sandbox_status, source_snapshot
from aawf.tools import FileWorkspace


class PlanTests(unittest.TestCase):
    def test_cap_validation_before_provider_or_workspace(self):
        for kwargs in ({'total_cost': 2}, {'total_cost': float('nan')}, {'total_cost': 3, 'modes': []},
                       {'total_cost': 3, 'repetitions': True}, {'total_cost': 3, 'case_names': ['unknown']},
                       {'total_cost': 3, 'budget': Budget(max_agents=4, max_external_cost=1)}):
            args = dict(case_names=['text_toolkit'])
            args.update(kwargs)
            with self.assertRaises(ValueError): build_plan(**args)

    def test_rotation_fingerprints_and_public_context(self):
        plan = build_plan(['text_toolkit'], repetitions=2, total_cost=6)
        self.assertEqual([c['mode'] for c in plan['cells']], ['single', 'fixed', 'adaptive', 'fixed', 'adaptive', 'single'])
        case = program_cases()[1]
        self.assertEqual(case.fingerprint(), program_cases()[1].fingerprint())
        self.assertNotEqual(case.fingerprint(), replace(case, checks=case.checks + '# changed').fingerprint())
        tasks = [make_program_task(case, m, Budget()) for m in ('single', 'fixed', 'adaptive')]
        self.assertEqual([t.budget.max_agents for t in tasks], [1, 5, 5])
        self.assertEqual([t.require_verification for t in tasks], [False, True, True])
        self.assertEqual(len(tasks[1].fixed_subtasks), 3)
        for task in tasks:
            self.assertNotIn(case.checks, json.dumps(task.context))
            self.assertEqual(task.objective, case.objective)
            self.assertEqual(task.budget.max_external_cost, 5)

    def test_cli_plan_needs_no_credentials_or_docker(self):
        with patch('aawf.cli.openai_settings', side_effect=AssertionError('credentials read')), \
             patch('aawf.program_evaluation.sandbox_status', side_effect=AssertionError('Docker read')), \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['eval-programs', '--plan', '--case', 'text_toolkit', '--total-cost', '3']), 0)
        self.assertEqual(json.loads(output.getvalue())['planned_cost_cap'], 3)


class GradingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workspace = FileWorkspace(Path(self.tmp.name) / 'files')
        self.case = program_cases()[1]
        for name in self.case.required_files: self.workspace.write(name, '# placeholder')

    def runner(self, marker=True):
        digest = source_snapshot(self.workspace.root)[2]
        async def check(code):
            # Simulate output without executing generated or benchmark code on the host.
            import re
            sent = re.findall(r'AAWF_ACCEPTANCE_[0-9a-f]+', code)[-1] if marker else ''
            return dict(success=True, stdout=sent + '\n', snapshot_sha256=digest)
        return SimpleNamespace(run_tests=AsyncMock(return_value=dict(success=True, snapshot_sha256=digest)),
                               run_check=AsyncMock(side_effect=check))

    async def test_grade_pass_empty_success_and_missing_files(self):
        grade = await grade_program(self.case, self.workspace, self.runner())
        self.assertTrue(grade['passed'])
        self.assertTrue(grade['producer_suite_pass'])
        self.assertTrue(grade['host_behavior_pass'])
        runner = self.runner()
        runner.run_tests.return_value['success'] = False
        grade = await grade_program(self.case, self.workspace, runner)
        self.assertFalse(grade['passed'])
        self.assertFalse(grade['producer_suite_pass'])
        self.assertTrue(grade['host_behavior_pass'])
        self.assertFalse((await grade_program(self.case, self.workspace, self.runner(False)))['passed'])
        self.workspace.write('README.md', '')
        runner = self.runner()
        result = await grade_program(self.case, self.workspace, runner)
        self.assertEqual(result['category'], 'missing_required_files')
        runner.run_tests.assert_not_called()

    async def test_infrastructure_and_changed_snapshot_are_not_failures(self):
        runner = self.runner()
        runner.run_tests.side_effect = ValueError('private system details')
        result = await grade_program(self.case, self.workspace, runner)
        self.assertIsNone(result['passed'])
        self.assertNotIn('private system details', json.dumps(result))
        runner = self.runner()
        runner.run_tests.return_value['snapshot_sha256'] = 'different'
        result = await grade_program(self.case, self.workspace, runner)
        self.assertIsNone(result['passed'])
        self.assertEqual(result['category'], 'source_changed_during_grading')

    async def test_matrix_fresh_workspaces_preserved_failures_and_accounting(self):
        created = []
        def controller(task, provider, store, registry):
            obj = SimpleNamespace(id='task_test', agents={})
            async def run():
                created.append(task)
                store.event(obj.id, 'TASK_STARTED', {})
                return TaskResult(obj.id, 'blocked' if task.features.mode == 'fixed' else 'completed',
                                  {'summary': 'test fixture'}, task.require_verification, None, [], [],
                                  1, {'external_cost': .25, 'total_tokens': 10, 'uncertain_calls': 1,
                                      'budget_overrun': False}, 1, [])
            obj.run = run
            return obj
        factory = Mock(return_value=SimpleNamespace(model='fixture', input_price=1, output_price=1,
                                                    reasoning_effort=None, api_key='never serialize'))
        folder = Path(self.tmp.name) / 'matrix'
        with patch('aawf.program_evaluation.sandbox_status', return_value={'ready': True, 'image_id': 'sha256:' + 'a'*64}), \
             patch('aawf.program_evaluation.Controller', side_effect=controller), \
             patch('aawf.program_evaluation.enable_program_workflow'), \
             patch('aawf.program_evaluation.grade_program', AsyncMock(return_value={'passed': True, 'elapsed_seconds': 1, 'category': 'passed'})):
            result = await run_program_evaluations(folder, factory, case_names=['text_toolkit'], total_cost=3)
            self.assertEqual(factory.call_count, 3)
            self.assertEqual(sum(r['external_cost'] for r in result['rows']), .75)
            self.assertFalse(result['rows'][1]['automated_success'])
            self.assertEqual(result['rows'][1]['uncertain_calls'], 1)
            self.assertEqual(len(list(folder.glob('*/files'))), 3)
            self.assertNotIn('never serialize', (folder / 'results.json').read_text())
            with self.assertRaises(FileExistsError):
                await run_program_evaluations(folder, factory, case_names=['text_toolkit'], total_cost=3)
            self.assertEqual(factory.call_count, 3)

    async def test_overrun_stops_remaining_cells_and_exception_retains_usage(self):
        for fail in (False, True):
            with self.subTest(exception=fail):
                factory = Mock(return_value=SimpleNamespace())
                cost = {'external_cost': 1.01, 'total_tokens': 10, 'uncertain_calls': 1, 'budget_overrun': True}
                def controller(task, provider, store, registry):
                    obj = SimpleNamespace(id='task_test', root_id='lead', agents={}, ledger=SimpleNamespace(totals=lambda _: cost))
                    async def run():
                        store.event(obj.id, 'TASK_STARTED', {})
                        if fail: raise RuntimeError('sensitive error not for summary')
                        return TaskResult(obj.id, 'paused', {'summary': 'test fixture'}, False, None,
                                          [], [], 1, cost, 1, [])
                    obj.run = run
                    return obj
                folder = Path(self.tmp.name) / ('abort' if fail else 'overrun')
                with patch('aawf.program_evaluation.sandbox_status', return_value={'ready': True, 'image_id': 'sha256:' + 'a'*64}), \
                     patch('aawf.program_evaluation.Controller', side_effect=controller), \
                     patch('aawf.program_evaluation.enable_program_workflow'), \
                     patch('aawf.program_evaluation.grade_program', AsyncMock(return_value={'passed': False, 'elapsed_seconds': 1, 'category': 'acceptance_failed'})):
                    if fail:
                        with self.assertRaises(RuntimeError):
                            await run_program_evaluations(folder, factory, case_names=['text_toolkit'], total_cost=3)
                        self.assertEqual(json.loads((folder / 'text_toolkit_r1_single/interrupted-usage.json').read_text()), cost)
                        self.assertIn('reconcile', (folder / 'report.md').read_text())
                        self.assertNotIn('sensitive error', (folder / 'results.json').read_text())
                    else:
                        result = await run_program_evaluations(folder, factory, case_names=['text_toolkit'], total_cost=3)
                        self.assertEqual(result['status'], 'stopped_budget_overrun')
                        self.assertEqual(len(result['rows']), 1)
                    self.assertEqual(factory.call_count, 1)


# Reference implementations are test fixtures only, never model input. All execution is Docker-only.
STATS = "import re\ndef analyze(text): return dict(lines=len(text.splitlines()), words=len(re.findall(r'[A-Za-z0-9]+', text)), characters=len(text))\n"
FILTER = "def select_lines(text, pattern, ignore_case=False):\n    return [s for s in text.splitlines() if (pattern.casefold() in s.casefold() if ignore_case else pattern in s)]\n"
CLI = '''import argparse, json, sys
from pathlib import Path
from text_stats import analyze
from line_filter import select_lines
def main():
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest='command',required=True)
    s=sub.add_parser('stats'); s.add_argument('path')
    f=sub.add_parser('find'); f.add_argument('path'); f.add_argument('pattern'); f.add_argument('--ignore-case',action='store_true')
    a=p.parse_args()
    try: text=Path(a.path).read_text(encoding='utf-8')
    except (OSError, UnicodeError) as e: p.error(str(e))
    print(json.dumps(analyze(text) if a.command=='stats' else select_lines(text,a.pattern,a.ignore_case)))
if __name__=='__main__': main()
'''
CSV = '''import csv, io, re, json, sys
from pathlib import Path
def summarize(text):
    reader=csv.DictReader(io.StringIO(text)); result={}
    if not reader.fieldnames or not {'category','amount'} <= set(reader.fieldnames): raise ValueError('headers')
    for row in reader:
        if None in row or any(v is None for v in row.values()): raise ValueError('fields')
        cat=row['category'].strip(); amount=row['amount'].strip()
        if not cat or not re.fullmatch(r'[+-]?[0-9]+',amount): raise ValueError('values')
        result[cat]=result.get(cat,0)+int(amount)
    return result
if __name__=='__main__':
    try: print(json.dumps(summarize(Path(sys.argv[1]).read_text(encoding='utf-8'))))
    except (ValueError,OSError,IndexError) as e: print(str(e),file=sys.stderr); sys.exit(2)
'''
STORAGE = '''import json, os, tempfile
from pathlib import Path
class StorageError(Exception): pass
def validate(tasks):
    if not isinstance(tasks,list): raise StorageError('list')
    seen=set()
    for t in tasks:
        if not isinstance(t,dict) or set(t)!={'id','text','done'}: raise StorageError('record')
        if type(t['id']) is not int or t['id']<1 or t['id'] in seen: raise StorageError('id')
        if not isinstance(t['text'],str) or not t['text'].strip() or type(t['done']) is not bool: raise StorageError('values')
        seen.add(t['id'])
    return tasks
def load_tasks(path):
    try: return validate(json.loads(Path(path).read_text(encoding='utf-8')))
    except FileNotFoundError: return []
    except (ValueError,UnicodeError) as e: raise StorageError(str(e)) from e
def save_tasks(path,tasks):
    path=Path(path); validate(tasks); load_tasks(path)
    name=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
            name=f.name; json.dump(tasks,f)
        os.replace(name,path)
    finally:
        if name and os.path.exists(name): os.unlink(name)
'''


@unittest.skipUnless(os.environ.get('AAWF_DOCKER_TESTS') == '1', 'opt-in real Docker checks')
class RealAcceptanceTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        state = sandbox_status()
        if not state['ready']: raise RuntimeError(state['message'])
        cls.image_id = state['image_id']

    async def test_all_reference_programs_pass_and_seeded_bug_fails(self):
        references = [{'csv_report.py': CSV}, {'text_stats.py': STATS, 'line_filter.py': FILTER, 'toolbox.py': CLI},
                      {'task_store.py': STORAGE}]
        for case, reference in zip(program_cases(), references):
            with self.subTest(case=case.name), tempfile.TemporaryDirectory() as folder:
                workspace = FileWorkspace(Path(folder) / 'files')
                for name in case.required_files:
                    workspace.write(name, reference.get(name, 'import unittest\nclass Test(unittest.TestCase):\n def test_fixture(self): self.assertTrue(True)\n' if name.startswith('test_') else 'Fixture documentation.'))
                runner = DockerPython(workspace, self.image_id)
                grade = await grade_program(case, workspace, runner)
                self.assertTrue(grade['passed'], grade)
                if case.name == 'storage_repair':
                    # This variant refuses the save but destroys the bytes first.
                    damaged_save = STORAGE.replace('validate(tasks); load_tasks(path)',
                        "validate(tasks)\n    if path.exists() and path.read_bytes().startswith(bytes([255])):"
                        "\n        path.write_text('[]'); raise StorageError('unreadable')\n    load_tasks(path)")
                    workspace.write('task_store.py', damaged_save)
                    grade = await grade_program(case, workspace, runner)
                    self.assertTrue(grade['producer_suite_pass'])
                    self.assertFalse(grade['host_behavior_pass'])
                    self.assertIn('Save after failed load changed unreadable bytes', grade['host_checks']['stderr'])
                    for name, content in case.seed_files.items(): workspace.write(name, content)
                    grade = await grade_program(case, workspace, runner)
                    self.assertTrue(grade['producer_suite']['success'])
                    self.assertFalse(grade['passed'])

    async def test_early_exit_cannot_pass_host_checks(self):
        case = program_cases()[1]
        with tempfile.TemporaryDirectory() as folder:
            workspace = FileWorkspace(Path(folder) / 'files')
            for name in case.required_files: workspace.write(name, '# placeholder')
            workspace.write('text_stats.py', 'import sys\nsys.exit(0)\n')
            workspace.write('test_toolbox.py', 'import unittest\nclass Test(unittest.TestCase):\n def test_fixture(self): pass\n')
            grade = await grade_program(case, workspace, DockerPython(workspace, self.image_id))
            self.assertTrue(grade['host_checks']['success'])
            self.assertFalse(grade['passed'])
