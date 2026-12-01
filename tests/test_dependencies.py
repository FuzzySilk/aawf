import asyncio
import copy
import io
import json
import os
import tarfile
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stderr
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aawf.cli import main
from aawf.dependencies import (LABEL, YAML_REQUIREMENTS, build_context, environment,
                               prepare_profile, profile_spec, validate_environment)
from aawf.gui import Dashboard, validate_request
from aawf.runtime import Controller
from aawf.store import Store
from aawf.models import Task
from aawf.providers import Decision, Usage
from aawf.sandbox import DockerPython, sandbox_status, source_snapshot, source_zip, enable_program_workflow
from aawf.tools import FileWorkspace, PolicyDenied, Registry
from tests import test_program_gates as gates
from tests.test_gui import SETTINGS
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks

IMAGE = 'sha256:' + 'a' * 64
OTHER = 'sha256:' + 'b' * 64


class ProfileTests(unittest.TestCase):
    def test_profiles_reject_arbitrary_packages_images_and_client_environment(self):
        request = dict(request_id='profile-request', objective='Build', python_sandbox=True)
        for value in ('requests', '../yaml', '--network=host', 'yaml\nRUN anything', {}, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_request({**request, 'python_profile': value})
        with self.assertRaises(ValueError):
            validate_request({**request, 'python_profile':'yaml', 'python_sandbox':False})
        with self.assertRaises(ValueError):
            validate_request({**request, 'execution_environment':environment('yaml', IMAGE)})
        with patch('aawf.cli.provider_factory') as factory, redirect_stderr(io.StringIO()):
            self.assertEqual(main(['run','Build','--python-profile','yaml']),2)
            factory.assert_not_called()

    def test_lock_metadata_and_image_identity_are_validated(self):
        value = environment('yaml', IMAGE)
        self.assertEqual(validate_environment(value), value)
        for key, replacement in [('packages',['Other==1']),('lock_sha256','wrong'),('image_id','python:latest')]:
            with self.assertRaises(ValueError): validate_environment({**value,key:replacement})
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError): DockerPython(FileWorkspace(folder), OTHER, value)

    def test_build_context_contains_only_pinned_recipe_and_hash_lock(self):
        with tarfile.open(fileobj=io.BytesIO(build_context('python@' + IMAGE))) as archive:
            self.assertEqual(archive.getnames(), ['Dockerfile','requirements.lock'])
            dockerfile = archive.extractfile('Dockerfile').read().decode()
            self.assertIn('FROM python@'+IMAGE, dockerfile)
            for flag in ('--require-hashes','--only-binary=:all:','--no-deps','--isolated'):
                self.assertIn(flag,dockerfile)
            self.assertEqual(archive.extractfile('requirements.lock').read().decode(), YAML_REQUIREMENTS)
        with self.assertRaises(ValueError): build_context('python:latest\nRUN whoami')

    def test_probe_rejects_missing_or_wrong_lock_and_inspects_saved_id(self):
        def probe(*args):
            if args[0]=='context': text='unix:///var/run/docker.sock'
            elif args[0]=='info': text=json.dumps(dict(OSType='linux',MemoryLimit=True,SwapLimit=True,PidsLimit=True,CpuCfsQuota=True))
            elif args[-1]=='{{.Id}}': text=IMAGE
            else: text=json.dumps({LABEL:profile_spec('yaml')['lock_sha256']})
            return SimpleNamespace(returncode=0,stdout=text)
        with patch('aawf.sandbox.shutil.which',return_value='docker'), patch.dict(os.environ,{},clear=True), \
             patch('aawf.sandbox._probe',side_effect=probe) as command:
            self.assertEqual(sandbox_status('yaml',IMAGE)['execution_environment'],environment('yaml',IMAGE))
            self.assertTrue(any(c.args[2]==IMAGE for c in command.call_args_list if c.args[:2]==('image','inspect')))
            def wrong(*args):
                return SimpleNamespace(returncode=0,stdout='{}') if args[-1]=='{{json .Config.Labels}}' else probe(*args)
            command.side_effect=wrong
            self.assertFalse(sandbox_status('yaml')['ready'])
            def missing(*args):
                return SimpleNamespace(returncode=1,stdout='') if args[0]=='image' else probe(*args)
            command.side_effect=missing
            self.assertIn('saved immutable',sandbox_status('yaml',IMAGE)['message'])

    def test_zip_includes_runtime_and_requirements_without_modifying_source(self):
        with tempfile.TemporaryDirectory() as folder:
            ws=FileWorkspace(folder);ws.write('app.py','import yaml')
            before=source_snapshot(ws.root)[2]
            with zipfile.ZipFile(io.BytesIO(source_zip(ws.root,environment('yaml',IMAGE)))) as archive:
                self.assertIn('PyYAML==6.0.3',archive.read('AAWF-requirements.txt').decode())
                self.assertEqual(json.loads(archive.read('AAWF-runtime.json'))['image_id'],IMAGE)
            self.assertEqual(source_snapshot(ws.root)[2],before)
            ws.write('aawf-RUNTIME.json','user content')
            with self.assertRaisesRegex(ValueError,'conflicts'): source_zip(ws.root,environment('yaml',IMAGE))
            ws.path('aawf-RUNTIME.json').unlink()
            ws.write('AAWF-runtime.json/nested.py','user content')
            with self.assertRaisesRegex(ValueError,'conflicts'): source_zip(ws.root,environment('yaml',IMAGE))


class PreparationTests(unittest.IsolatedAsyncioTestCase):
    async def test_setup_is_explicit_and_failures_do_not_expose_raw_output(self):
        base={'ready':True,'image_id':IMAGE,'message':'ready'}
        metadata=SimpleNamespace(returncode=0,stdout=json.dumps({'Architecture':'amd64','RepoDigests':['python@'+IMAGE]}))
        with patch('aawf.sandbox.sandbox_status',return_value=base), patch('aawf.sandbox._probe',return_value=metadata), \
             patch('aawf.sandbox.capture_command',new_callable=AsyncMock) as command:
            command.return_value=dict(exit_code=1,stopped_reason=None,stderr='private docker detail',stdout='')
            with self.assertRaises(ValueError) as caught: await prepare_profile('yaml')
            self.assertNotIn('private',str(caught.exception))
            self.assertEqual(command.call_args.args[0][-1],'-')
            self.assertIn('--network=default',command.call_args.args[0])
            with self.assertRaises(ValueError): await prepare_profile('arbitrary')
            self.assertEqual(command.await_count,1)


class EnvironmentGateTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = gates.ProgramGateTests.asyncSetUp
    asyncTearDown = gates.ProgramGateTests.asyncTearDown

    def executed(self, actor, runtime, tool='run_tests'):
        result={'success':True,'snapshot_sha256':source_snapshot(self.files.root)[2],
                'test_selection':{'start_directory':'.','pattern':'test*.py'}}
        if runtime is not None: result['execution_environment']=runtime
        self.c.emit('TOOL_COMPLETED',{'tool':tool,'result':result},actor)

    async def test_test_evidence_and_manifests_require_same_environment(self):
        env=environment('yaml',IMAGE);self.c.task.context['execution_environment']=env
        for wrong in (None,environment('stdlib',IMAGE),environment('yaml',OTHER)):
            self.executed(self.root,wrong)
            with self.assertRaises(PolicyDenied): self.c._publish_program(self.root,'Program','Tested')
        self.executed(self.root,env)
        artifact=self.c._publish_program(self.root,'Program','Tested')
        self.assertEqual(artifact['content']['execution_environment'],env)
        self.assertTrue(self.store.verify_integrity())
        manual=copy.deepcopy(artifact);manual['content'].pop('execution_environment')
        self.assertIn('environment',self.c.acceptance(self.c.task,[manual]))
        reviewer=self.c._new_agent('Review',self.root,role='verifier',verification_target=artifact['id'])
        for wrong in (None,environment('yaml',OTHER)):
            self.executed(reviewer,wrong,tool='run_check')
        workflow=self.c.context_provider.__self__
        self.assertEqual(workflow.independent_checks(reviewer,source_snapshot(self.files.root)[2]),[])
        self.executed(reviewer,env,tool='run_check')
        self.assertEqual(len(workflow.independent_checks(reviewer,source_snapshot(self.files.root)[2])),1)

    async def test_requirement_citations_cannot_reuse_other_environment_checks(self):
        from aawf.validation import validate_checks
        env=environment('yaml',IMAGE);self.c.task.context['execution_environment']=env
        self.executed(self.root,env)
        artifact=self.c._publish_program(self.root,'Program','Tested')
        reviewer=self.c._new_agent('Review',self.root,role='verifier',verification_target=artifact['id'])
        evidence=self.c._publish(reviewer,'review','Checks','Independent assertions')['id']
        self.executed(reviewer,environment('yaml',OTHER),tool='run_check')
        event=self.store.events(self.c.id)[-1]
        rows=inspection_checks(self.c.task,[evidence])
        rows[0].update(method='execution',tool_event_ids=[event['event_id']])
        with self.assertRaisesRegex(PolicyDenied,'environment'):
            validate_checks(self.c,reviewer,'passed',rows,[evidence])


class DashboardProfileTests(unittest.TestCase):
    def test_unprepared_profile_rejected_before_provider_and_no_implicit_setup(self):
        with tempfile.TemporaryDirectory() as folder:
            factory=AsyncMock()
            dashboard=Dashboard(folder,settings_loader=lambda:dict(SETTINGS),live_factory=factory,
                sandbox_probe=lambda **kw:dict(ready=False,message='Run sandbox-prepare --profile yaml'))
            try:
                with self.assertRaisesRegex(ValueError,'sandbox-prepare'):
                    dashboard.start(dict(request_id='missing-profile',objective='Build',python_sandbox=True,python_profile='yaml'))
                factory.assert_not_called();self.assertEqual(dashboard.runs,{})
            finally: dashboard.close()

    def test_continuation_keeps_image_and_rejects_changed_runtime_before_model_calls(self):
        class Stop:
            def __init__(self,**kw):pass
            def estimate(self,*args):return Usage()
            async def next(self,context,max_output_tokens):return Decision('report_blocker',{'reason':'Offline fixture'})
        seen=[]
        def probe(**kw):
            seen.append(kw)
            return dict(ready=True,image_id=IMAGE,message='Fixture')
        with tempfile.TemporaryDirectory() as folder:
            dashboard=Dashboard(folder,settings_loader=lambda:dict(SETTINGS),live_factory=Stop,sandbox_probe=probe)
            try:
                id_=dashboard.start(dict(request_id='profile-start',objective='Build',python_sandbox=True,python_profile='yaml'))
                dashboard.runs[id_].future.result(timeout=5)
                env=dashboard.snapshot(id_)['task_context']['execution_environment']
                self.assertEqual(env,environment('yaml',IMAGE))
                dashboard.resume(id_,dict(request_id='profile-resume'))
                dashboard.runs[id_].future.result(timeout=5)
                self.assertEqual(seen[-1],dict(profile='yaml',image_id=IMAGE))
                self.assertEqual(dashboard.snapshot(id_)['task_context']['execution_environment'],env)
                with zipfile.ZipFile(io.BytesIO(dashboard.project_files(id_,True))) as z:
                    self.assertIn('AAWF-requirements.txt',z.namelist())
                dashboard.sandbox_probe=lambda **kw:dict(ready=True,image_id=OTHER,message='Changed')
                with self.assertRaisesRegex(ValueError,'same immutable'):
                    dashboard.resume(id_,dict(request_id='profile-changed'))
                with self.assertRaises(ValueError):
                    dashboard.resume(id_,dict(request_id='profile-switch',python_profile='stdlib'))
                seen.clear()
                dashboard.sandbox_probe=probe
                self.assertEqual(dashboard.resume(id_,dict(request_id='profile-changed')),id_)
                dashboard.runs[id_].future.result(timeout=5)
                self.assertEqual(seen[-1],dict(profile='yaml',image_id=IMAGE))
            finally:dashboard.close()


@unittest.skipUnless(os.environ.get('AAWF_VERSION_TESTS')=='1','opt-in prepared release-version profile')
class ReleaseVersionTests(unittest.IsolatedAsyncioTestCase):
    async def test_pep440_release_order_under_locked_environment(self):
        state = sandbox_status('versions')
        self.assertTrue(state['ready'], state)
        env = state['execution_environment']
        with tempfile.TemporaryDirectory() as directory:
            workspace = FileWorkspace(directory)
            workspace.write('releases.py', "from packaging.version import Version\ndef ordered(rows): return sorted(rows, key=Version)\n")
            runner = DockerPython(workspace, state['image_id'], env)
            result = await runner.run_check("from releases import ordered\n"
                "rows = ['2.0', '2.0rc1', '1!0.1', '2.0.post1', '2.0.dev1']\n"
                "assert ordered(rows) == ['2.0.dev1','2.0rc1','2.0','2.0.post1','1!0.1']")
            self.assertTrue(result['success'], result)
            self.assertEqual(result['execution_environment'], env)
            self.assertEqual(env['packages'], ['packaging==25.0'])


@unittest.skipUnless(os.environ.get('AAWF_DEPENDENCY_TESTS')=='1','opt-in prepared YAML image check')
class YAMLIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_yaml_program_publication_independent_review_and_exact_completion(self):
        state=sandbox_status('yaml');self.assertTrue(state['ready'],state)
        env=state['execution_environment']
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);ws=FileWorkspace(root/'files');store=Store(root/'trace.sqlite')
            ws.write('app.py','import yaml\ndef parse(text): return yaml.safe_load(text)\n')
            ws.write('test_app.py','import unittest\nfrom app import parse\nclass T(unittest.TestCase):\n def test_yaml(self): self.assertEqual(parse("answer: 42"), {"answer":42})\n')
            ws.write('README.md','Uses Python 3.12 and PyYAML==6.0.3. parse(text) loads safe YAML. Run python -m unittest discover.\n')
            c=Controller(Task('Parse safe YAML',context={'python_sandbox':True,'python_profile':'yaml','execution_environment':env}),
                         IdleProvider(),store,Registry(ws.tools()+DockerPython(ws,state['image_id'],env).tools()))
            try:
                c.started=time.monotonic();lead=c._new_agent('Build',role='lead');c.root_id=lead.id
                c.emit('TASK_STARTED',asdict(c.task));enable_program_workflow(c,ws)
                self.assertTrue((await c._tool(lead,'run_tests',{}))['success'])
                artifact=c._publish_program(lead,'YAML parser','Source and tests ready')
                reviewer=c.agents[c._verify(lead,artifact['id'])['agent_id']]
                for name in source_snapshot(ws.root)[0]: await c._tool(reviewer,'read_file',{'path':name})
                self.assertTrue((await c._tool(reviewer,'run_tests',{}))['success'])
                self.assertTrue((await c._tool(reviewer,'run_check',{'code':"from app import parse\nassert parse('items: [1, 2]') == {'items':[1,2]}\nassert parse('') is None\n"}))['success'])
                evidence=c._publish(reviewer,'review','Checks','Read source, ran suite and independent YAML assertions')['id']
                c._report(reviewer,'passed',['Safe YAML checked'],[evidence],criterion_checks=inspection_checks(c.task,[evidence]))
                await c._complete_program(lead,artifact['id'],'Verified YAML parser')
                self.assertEqual(c.final['artifacts'],[artifact['id']])
                self.assertEqual(artifact['content']['execution_environment'],env)
                self.assertTrue(store.verify_integrity())
            finally:
                for job in c.runners.values():job.cancel()
                await asyncio.gather(*c.runners.values(),return_exceptions=True)
                store.close()

    async def test_yaml_runs_offline_nonroot_readonly_and_discards_writes(self):
        state=sandbox_status('yaml');self.assertTrue(state['ready'],state)
        with tempfile.TemporaryDirectory() as folder:
            ws=FileWorkspace(folder);ws.write('app.py','import yaml\ndef parse(text): return yaml.safe_load(text)\n')
            ws.write('test_app.py','import unittest\nfrom app import parse\nclass T(unittest.TestCase):\n def test_yaml(self): self.assertEqual(parse("answer: 42"), {"answer":42})\n')
            runner=DockerPython(ws,state['image_id'],state['execution_environment'])
            self.assertTrue((await runner.run_tests())['success'])
            check=await runner.run_check('''import os,socket
from pathlib import Path
from app import parse
assert parse('items: [1, 2]') == {'items':[1,2]}
assert os.getuid() == 65534
assert not Path('/var/run/docker.sock').exists()
try: Path('/usr/local/lib/forbidden').write_text('x')
except OSError: pass
else: raise AssertionError('Writable root')
try: socket.create_connection(('1.1.1.1',443),timeout=1)
except OSError: pass
else: raise AssertionError('Network enabled')
Path('app.py').write_text('changed')
''')
            self.assertTrue(check['success'],check)
            self.assertEqual(check['execution_environment'],state['execution_environment'])
            self.assertIn('safe_load',ws.read('app.py'))
            std=sandbox_status();self.assertTrue(std['ready'])
            missing=await DockerPython(ws,std['image_id']).run_tests()
            self.assertFalse(missing['success'])
            self.assertIn('yaml',missing['stderr'])
