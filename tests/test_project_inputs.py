from aawf.dependencies import environment
import asyncio
import io
import json
import os
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aawf import Controller, Task, Budget
from aawf.cli import main
from aawf.continuation import load_checkpoint, restore_controller, save_checkpoint
from aawf.gui import Dashboard, Run, BusyError, validate_request
from aawf.project_inputs import (validate_files, read_selected, seed_project, changes,
                                 changes_zip, ProjectInputError, preview)
from aawf.providers import Decision, Usage
from aawf.sandbox import DockerPython, sandbox_status, enable_program_workflow
from aawf.store import Store
from aawf.tools import FileWorkspace, Registry, PolicyDenied
from tests.test_runtime import IdleProvider
from tests import test_gui as gui_tests
from tests.validation_fixtures import inspection_checks


SOURCE = {'calc.py': 'def add(a, b):\n    return a - b\n',
          'test_calc.py': 'import unittest\nfrom calc import add\nclass TestAdd(unittest.TestCase):\n    def test_add(self): self.assertEqual(add(2, 3), 5)\n',
          'README.md': 'Run python -m unittest discover.\n'}


class ProjectInputTests(unittest.IsolatedAsyncioTestCase):
    async def test_import_context_distinguishes_claimed_from_actual_test_and_doc_changes(self):
        from aawf.project_inputs import input_change_summary
        from aawf.sandbox import source_snapshot
        seed_project(self.c,self.workspace,SOURCE)
        self.workspace.write('calc.py','def add(a,b): return a+b\n')
        lead=self.c._new_agent('Fix',role='lead');self.c.root_id=lead.id
        self.c._publish(lead,'note','Claims','Added tests and updated README')
        enable_program_workflow(self.c,self.workspace)
        summary=self.c.context_provider(lead)['import_changes']
        self.assertEqual(summary['modified'],['calc.py'])
        self.assertEqual(summary['unchanged'],['README.md','test_calc.py'])
        self.assertEqual(summary['changed_test_files'],[])
        self.assertEqual(summary['changed_documentation_files'],[])
        self.workspace.write('test_regression.py','import unittest\n')
        self.workspace.write('README.md','Updated instructions\n')
        summary=input_change_summary(self.c,source_snapshot(self.workspace.root)[0])
        self.assertEqual(summary['changed_test_files'],['test_regression.py'])
        self.assertEqual(summary['changed_documentation_files'],['README.md'])
        self.assertEqual(summary['unchanged'],['test_calc.py'])

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.original = FileWorkspace(self.root / 'original')
        for name, body in SOURCE.items(): self.original.write(name, body)
        self.workspace = FileWorkspace(self.root / 'run/files')
        self.store = Store(self.root / 'run/trace.sqlite')
        self.c = Controller(Task('Fix addition', budget=Budget(max_wall_time=120)), IdleProvider(), self.store, Registry(self.workspace.tools()))

    async def asyncTearDown(self):
        for job in self.c.runners.values(): job.cancel()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        self.store.close(); self.tmp.cleanup()

    async def test_explicit_selection_exact_bytes_baseline_and_patch_export(self):
        self.original.write('.env', 'PRIVATE=do-not-import')
        self.original.write('not_selected.py', '# not authorized')
        files = read_selected(self.original.root, list(SOURCE))
        seed_project(self.c, self.workspace, files)
        self.assertEqual(set(self.workspace.list_files()['files']), set(SOURCE))
        self.assertNotIn(str(self.original.root), json.dumps(self.c.task.context))
        self.assertNotIn(SOURCE['calc.py'], json.dumps(self.c.task.context))
        self.workspace.write('calc.py', 'def add(a, b):\n    return a + b\n')
        self.workspace.write('new.py', 'value = 1')
        self.workspace.path('README.md').unlink()  # Host test simulates a removed file.
        report = changes(self.store, self.c.id, self.workspace.root)
        self.assertEqual({r['path']:r['change'] for r in report['files']},
                         {'README.md':'deleted', 'calc.py':'modified', 'new.py':'added'})
        self.assertIn('-    return a - b', report['patch'])
        self.assertIn('+    return a + b', report['patch'])
        self.assertIn('\\ No newline at end of file', report['patch'])
        self.assertFalse(report['verification_applies_to_current_source'])
        with zipfile.ZipFile(io.BytesIO(changes_zip(self.store, self.c.id, self.workspace.root))) as archive:
            self.assertEqual(set(archive.namelist()), {'changes.patch','changes.json','README.txt','files/calc.py','files/new.py'})
            self.assertEqual(archive.read('files/new.py'), b'value = 1')
        for name, body in SOURCE.items(): self.assertEqual(self.original.read(name), body)
        from aawf.apply_change import review_change
        bundle = self.workspace.root.parent / 'review.zip'
        bundle.write_bytes(changes_zip(self.store, self.c.id, self.workspace.root))
        plan = review_change(bundle, self.original.root, 'calc.py')
        self.assertEqual(plan['status'], 'preview')
        review_change(bundle, self.original.root, 'calc.py', plan['confirm'])
        self.assertEqual(self.original.read('calc.py'), self.workspace.read('calc.py'))
        self.assertTrue(self.original.path('README.md').is_file())
        self.assertTrue(self.store.verify_integrity())

    async def test_bad_paths_binary_limits_and_credentials_rejected_without_echo(self):
        for name in ('../x.py', '/x.py', 'a//x.py', 'A:stream.py', 'a\\x.py', 'a./x.py',
                     '.env', '.git/config', 'venv/main.py', 'data/x.json', 'secrets.json', 'key.pem', 'app.exe'):
            with self.subTest(name=name), self.assertRaises(ProjectInputError): validate_files({name:'x'})
        for files in ({'a.py':'x','A.py':'y'}, {'a.py':'x','a.py/b.py':'y'}, {},
                      {'x.py': '\x00'}, {'x.py':'\ud800'}, {'x.py':'x'*1_000_001},
                      {f'f{i}.py':'x' for i in range(201)}):
            with self.assertRaises(ProjectInputError): validate_files(files)
        private = 'sk-proj-' + 'a'*40
        for body in (private, 'password="not-for-the-model"', '-----BEGIN RSA PRIVATE KEY-----'):
            with self.assertRaises(ProjectInputError) as caught: validate_files({'app.py':body})
            self.assertNotIn(body, str(caught.exception))
        self.assertEqual(validate_files({'config.py':'import os\nkey = os.environ.get("API_KEY")\n'}),
                         {'config.py':'import os\nkey = os.environ.get("API_KEY")\n'})
        self.assertEqual(self.workspace.list_files()['files'], [])

    async def test_links_and_missing_paths_not_read_and_existing_workspace_not_overwritten(self):
        missing = self.root/'does-not-exist'
        with self.assertRaises(ProjectInputError): read_selected(missing, ['app.py'])
        self.assertFalse(missing.exists())
        with patch.object(FileWorkspace, '_reject_link', side_effect=PolicyDenied('link')):
            with self.assertRaises(PolicyDenied): read_selected(self.original.root, ['calc.py'])
        self.workspace.write('keep.py', 'preserve')
        with self.assertRaises(ProjectInputError): seed_project(self.c, self.workspace, SOURCE)
        self.assertEqual(self.workspace.read('keep.py'), 'preserve')
        self.assertEqual(self.store.records(self.c.id, 'project_input'), [])

    async def test_hard_link_and_exact_text_encodings(self):
        os.link(self.original.path('calc.py'), self.original.root/'linked.py')
        with self.assertRaises(PolicyDenied): read_selected(self.original.root, ['linked.py'])
        body = '\ufeff# café\r\nvalue = 1'
        self.original.write('encoding.py', body)
        seed_project(self.c, self.workspace, read_selected(self.original.root, ['encoding.py']))
        self.assertEqual(self.workspace.path('encoding.py').read_bytes(), body.encode('utf-8'))
        self.assertEqual(changes(self.store,self.c.id,self.workspace.root)['files'], [])

    async def test_continuation_keeps_baseline_and_never_reimports_original(self):
        seed_project(self.c, self.workspace, SOURCE)
        self.c.started = time.monotonic()
        lead = self.c._new_agent('Fix', role='lead'); self.c.root_id = lead.id
        self.workspace.write('calc.py', 'changed copy')
        self.c.request_pause()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        save_checkpoint(self.c, SimpleNamespace(elapsed_time=1, status='paused'))
        state = load_checkpoint(self.store, self.c.id)
        restored = Controller(self.c.task, IdleProvider(), self.store, Registry(self.workspace.tools()))
        restore_controller(restored, state, self.c.task.budget)
        self.assertEqual(restored.task.context['project_input'], self.c.task.context['project_input'])
        self.original.write('calc.py', 'outside changed later')
        report = changes(self.store, restored.id, self.workspace.root)
        self.assertIn('return a - b', report['patch'])
        self.assertNotIn('outside changed later', report['patch'])
        self.assertEqual(self.workspace.read('calc.py'), 'changed copy')

    async def test_changed_baseline_record_fails_closed(self):
        seed_project(self.c, self.workspace, SOURCE)
        original = self.store.records(self.c.id, 'project_input')[0]
        self.store.put(self.c.id, 'project_input', {**original, 'files':{'calc.py':'changed'}}, 'OTHER_EVENT')
        with self.assertRaisesRegex(ProjectInputError, 'audited original'):
            changes(self.store, self.c.id, self.workspace.root)

    async def test_readonly_export_does_not_create_or_write_trace(self):
        import sqlite3
        missing = self.root / 'missing.sqlite'
        with self.assertRaises(sqlite3.OperationalError): Store.readonly(missing)
        self.assertFalse(missing.exists())
        seed_project(self.c,self.workspace,SOURCE)
        reader=Store.readonly(self.store.path)
        try:
            self.assertTrue(changes(reader,self.c.id,self.workspace.root)['available'])
            with self.assertRaises(sqlite3.OperationalError): reader.event(self.c.id,'WRITE',{})
        finally:reader.close()



class ProjectCLITests(unittest.TestCase):
    def test_cli_import_and_changes_export_without_api_calls_or_overwrite(self):
        class OfflineProvider:
            def estimate(self,*args): return Usage()
            async def next(self,context,max_output_tokens):
                return Decision('report_blocker',{'reason':'Offline CLI control'})
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);original=FileWorkspace(root/'original');original.write('app.py','value=1\n')
            output=root/'run'
            args=['run','Fix','--python-sandbox','--project-dir',str(original.root),
                  '--project-file','app.py','--output',str(output)]
            with patch('aawf.cli.provider_factory',return_value=OfflineProvider), \
                 patch('aawf.cli.sandbox_status',return_value={'ready':True,'image_id':'sha256:'+'a'*64,'execution_environment':environment('stdlib','sha256:'+'a'*64)}), \
                 redirect_stdout(io.StringIO()):
                self.assertEqual(main(args),1)  # Deliberately blocked, but persisted/exportable.
            FileWorkspace(output/'files').write('app.py','value=2\n')
            archive=root/'changes.zip'
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(['changes',str(output),'--output',str(archive)]),0)
                before=archive.read_bytes()
                self.assertEqual(main(['changes',str(output),'--output',str(archive)]),2)
                self.assertEqual(archive.read_bytes(),before)
            with zipfile.ZipFile(archive) as z:self.assertIn('+value=2',z.read('changes.patch').decode())
            self.assertEqual(original.read('app.py'),'value=1\n')
            with patch('aawf.cli.provider_factory') as provider, redirect_stderr(io.StringIO()):
                self.assertEqual(main(args),2)
                provider.assert_not_called()

    def test_preview_and_reject_in_place_before_provider(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); (root/'app.py').write_text('x=1')
            with patch('aawf.cli.provider_factory') as provider, redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(['project-preview',folder,'--file','app.py']),0)
                provider.assert_not_called()
            self.assertEqual(json.loads(output.getvalue())['file_count'],1)
            with patch('aawf.cli.provider_factory') as provider, redirect_stderr(io.StringIO()):
                self.assertEqual(main(['run','Fix','--python-sandbox','--project-dir',folder,
                                      '--project-file','app.py','--output',str(root/'run')]),2)
                provider.assert_not_called()
            self.assertFalse((root/'run').exists())


class ProjectHTTPTests(unittest.TestCase):
    setUp = gui_tests.DashboardHTTPTests.setUp
    tearDown = gui_tests.DashboardHTTPTests.tearDown
    request = gui_tests.DashboardHTTPTests.request

    def test_preview_requires_session_and_rejects_credentials_before_run(self):
        body={'project_files':SOURCE}
        self.assertEqual(self.request('POST','/api/project-preview',body)[0],403)
        code,_,raw=self.request('POST','/api/project-preview',body,authenticated=True)
        self.assertEqual(code,200);self.assertEqual(json.loads(raw)['file_count'],3)
        self.assertEqual(self.dashboard.runs,{})
        code,_,raw=self.request('POST','/api/project-preview',{'project_files':{'x.py':'password="private-value"'}},authenticated=True)
        self.assertEqual(code,400);self.assertNotIn('private-value',raw)
        for extra in ({'project_files':{'../x.py':'x'}},{'project_files':SOURCE,'python_sandbox':False}):
            with self.assertRaises(ProjectInputError):
                validate_request({'request_id':'import-request','objective':'Fix','python_sandbox':True,**extra})

    def test_dashboard_import_preview_and_export_survive_restart(self):
        class StopProvider:
            def __init__(self, **settings): pass
            def estimate(self, *args): return Usage()
            async def next(self, context, max_output_tokens):
                return Decision('report_blocker', {'reason':'Offline import/export control'})
        self.dashboard.live_factory=StopProvider
        self.dashboard.load_settings=lambda:dict(gui_tests.SETTINGS)
        self.dashboard.sandbox_probe=lambda **kwargs:{'ready':True,'message':'test','image_id':'sha256:'+'a'*64}
        data={'request_id':'import-http-request','objective':'Fix addition','python_sandbox':True,'project_files':SOURCE}
        code,_,body=self.request('POST','/api/runs',data,authenticated=True)
        self.assertEqual(code,202);id_=json.loads(body)['id']
        self.dashboard.runs[id_].future.result(timeout=5)
        self.assertEqual(self.dashboard.start(data),id_)
        folder=self.dashboard.runs[id_].directory
        FileWorkspace(folder/'files').write('calc.py','def add(a,b): return a+b\n')
        self.assertEqual(self.request('GET',f'/api/runs/{id_}/changes')[0],403)
        code,_,body=self.request('GET',f'/api/runs/{id_}/changes',authenticated=True)
        self.assertEqual(code,200);self.assertEqual(json.loads(body)['files'][0]['change'],'modified')
        code,_,body=self.request('GET',f'/api/runs/{id_}/changes.zip',authenticated=True)
        self.assertEqual(code,200)
        with zipfile.ZipFile(io.BytesIO(body)) as z:self.assertIn('files/calc.py',z.namelist())
        self.dashboard.runs[id_].state='running'
        self.assertEqual(self.request('GET',f'/api/runs/{id_}/changes',authenticated=True)[0],409)
        self.dashboard.runs[id_].state='blocked'
        other=Dashboard(self.dashboard.root,settings_loader=lambda:dict(gui_tests.SETTINGS))
        try:
            saved=other.history()[0]
            self.assertTrue(other.project_changes(saved['id'])['available'])
            self.assertIn('project_input',other.snapshot(saved['id'])['task_context'])
        finally:other.close()


@unittest.skipUnless(os.environ.get('AAWF_DOCKER_TESTS')=='1','opt-in real Docker check')
class ImportedRepairIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_imported_bug_fixed_tested_independently_reviewed_and_exported(self):
        state=sandbox_status();self.assertTrue(state['ready'],state)
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);original=FileWorkspace(root/'original')
            for name,body in SOURCE.items():original.write(name,body)
            workspace=FileWorkspace(root/'run/files');store=Store(root/'run/trace.sqlite')
            c=Controller(Task('Fix addition and preserve project usage',('Addition must work',),
                budget=Budget(max_wall_time=120)),IdleProvider(),store,
                Registry(workspace.tools()+DockerPython(workspace,state['image_id']).tools()))
            try:
                seed_project(c,workspace,read_selected(original.root,list(SOURCE)))
                enable_program_workflow(c,workspace);c.started=time.monotonic()
                lead=c._new_agent('Fix addition',role='lead');c.root_id=lead.id
                c.emit('TASK_STARTED',__import__('dataclasses').asdict(c.task))
                failed=await c._tool(lead,'run_tests',{'start_directory':'.','pattern':'test*.py'})
                self.assertFalse(failed['success'])
                await c._tool(lead,'edit_file',{'path':'calc.py','old_text':'return a - b','new_text':'return a + b'})
                passed=await c._tool(lead,'run_tests',{'start_directory':'.','pattern':'test*.py'})
                self.assertTrue(passed['success'],passed)
                artifact=c._publish_program(lead,'Fixed addition','Corrected the operator; existing tests pass.')
                verifier=c.agents[c._verify(lead,artifact['id'])['agent_id']]
                for name in SOURCE:await c._tool(verifier,'read_file',{'path':name})
                self.assertTrue((await c._tool(verifier,'run_tests',{'start_directory':'.','pattern':'test*.py'}))['success'])
                self.assertTrue((await c._tool(verifier,'run_check',{'code':'from calc import add\nassert add(-2,3)==1\nassert add(0,0)==0\n'}))['success'])
                evidence=c._publish(verifier,'review','Independent checks','Read source; full suite and negative/zero assertions passed.')
                c._report(verifier,'passed',['Addition works'],[evidence['id']],criterion_checks=inspection_checks(c.task,[evidence['id']]))
                await c._complete_program(lead,artifact['id'],'Fixed and verified')
                report=changes(store,c.id,workspace.root)
                self.assertEqual([(r['path'],r['change']) for r in report['files']],[('calc.py','modified')])
                self.assertEqual(original.read('calc.py'),SOURCE['calc.py'])
                self.assertTrue(store.verify_integrity())
            finally:
                for job in c.runners.values():job.cancel()
                await asyncio.gather(*c.runners.values(),return_exceptions=True)
                store.close()
