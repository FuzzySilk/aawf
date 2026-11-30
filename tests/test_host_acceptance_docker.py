"""Opt-in real Docker completion-gate regression, no API requests."""
import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path

from aawf import Controller, Task
from aawf.acceptance_profiles import contract
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status
from aawf.store import Store
from aawf.tools import FileWorkspace, PolicyDenied, Registry
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks

FILES = {'log_reader.py': 'import json\n'
                  'def parse_logs(text):\n'
                  '    result=[]\n'
                  '    for i,line in enumerate(text.splitlines(),1):\n'
                  '        if not line.strip(): continue\n'
                  '        try:\n'
                  '            row=json.loads(line)\n'
                  "            if not isinstance(row,dict) or row.get('level') not in "
                  "('INFO','WARN','ERROR') or not isinstance(row.get('service'),str) or not "
                  "row['service'].strip() or not isinstance(row.get('message'),str): raise "
                  "ValueError('Invalid record')\n"
                  '            '
                  "result.append(dict(level=row['level'],service=row['service'].strip(),message=row['message']))\n"
                  "        except (ValueError,TypeError) as e: raise ValueError(f'line {i}: "
                  "invalid log record') from e\n"
                  '    return result\n',
 'log_summary.py': 'def summarize(records):\n'
                   '    levels=dict(INFO=0,WARN=0,ERROR=0);services={}\n'
                   '    for row in records:\n'
                   "        levels[row['level']]+=1\n"
                   '        '
                   "entry=services.setdefault(row['service'],dict(service=row['service'],count=0,errors=0))\n"
                   "        entry['count']+=1;entry['errors']+=row['level']=='ERROR'\n"
                   '    return dict(total=len(records),levels=levels,services=[services[s] '
                   'for s in sorted(services)])\n',
 'log_report.py': 'import argparse,json,sys\n'
                  'from pathlib import Path\n'
                  'from log_reader import parse_logs\n'
                  'from log_summary import summarize\n'
                  'def main():\n'
                  '    '
                  "parser=argparse.ArgumentParser();parser.add_argument('path');parser.add_argument('--service');args=parser.parse_args()\n"
                  '    try:\n'
                  "        rows=parse_logs(Path(args.path).read_text(encoding='utf-8'))\n"
                  '        if args.service is not None: rows=[r for r in rows if '
                  "r['service']==args.service]\n"
                  '        print(json.dumps(summarize(rows)))\n'
                  '    except (ValueError,OSError) as e:\n'
                  '        print(str(e),file=sys.stderr);return 1\n'
                  '    return 0\n'
                  "if __name__=='__main__':sys.exit(main())\n",
 'README.md': '# Fixture only\n',
 'test_fixture.py': 'import unittest\n'
                    'from log_summary import summarize\n'
                    'class Smoke(unittest.TestCase):\n'
                    ' def test_empty(self): self.assertEqual(summarize([])["total"],0)\n'}


@unittest.skipUnless(os.environ.get('AAWF_DOCKER_TESTS')=='1','Opt-in Docker integration')
class DockerAcceptanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_counter_gate_checks_the_settled_source_against_unseen_readings(self):
        from contextlib import closing
        from aawf.gui import validate_request
        from examples.counter_capture import CAPTURES, SEED, candidate_sources, live_request
        state = sandbox_status()
        self.assertTrue(state['ready'], state['message'])
        task = validate_request(live_request(0))[2]
        task.context['execution_environment'] = state['execution_environment']
        sources = candidate_sources()
        table = {bytes.fromhex(pair): count for pair, count in CAPTURES['B']}
        sources['Memorized B samples'] = SEED.replace('raw[0] * 257', f'{table!r}.get(raw, raw[0] * 257)')
        with tempfile.TemporaryDirectory() as folder, closing(Store(Path(folder) / 'trace.sqlite')) as store:
            workspace = FileWorkspace(Path(folder) / 'files')
            c = Controller(task, IdleProvider(), store)
            enable_program_workflow(c, workspace)
            gate = c.program_delivery.program.host_acceptance
            for label, code in sources.items():
                with self.subTest(label=label):
                    workspace.write('counter.py', code)
                    passed = label == 'Low byte first'
                    self.assertEqual(await gate.evaluate() is True, passed)
                    record = gate.latest(gate.key())
                    self.assertEqual(record['status'], 'passed' if passed else 'failed')
                    if not passed:
                        self.assertIn('AssertionError: counter reading mismatch', record['diagnostic'])

    async def test_real_completion_blocks_utf8_bug_and_accepts_fixed_source(self):
        state=sandbox_status()
        self.assertTrue(state['ready'],state['message'])
        for broken in (True,False):
            with self.subTest(broken=broken),tempfile.TemporaryDirectory() as folder:
                workspace=FileWorkspace(Path(folder)/'files')
                for name,content in FILES.items():
                    if broken and name=='log_report.py':
                        content=content.replace('except (ValueError,OSError) as e:',
                            'except (ValueError,OSError) as e:\n        if isinstance(e,UnicodeError): raise')
                    workspace.write(name,content)
                task=Task('Validate log report',context={'python_sandbox':True,'execution_environment':state['execution_environment'],
                          'host_acceptance':contract('log_report_v1')})
                store=Store(Path(folder)/'trace.sqlite')
                runner=DockerPython(workspace,state['image_id'],state['execution_environment'])
                c=Controller(task,IdleProvider(),store,Registry(workspace.tools()+runner.tools()))
                c.started=time.monotonic();root=c._new_agent('Build',role='lead');c.root_id=root.id
                enable_program_workflow(c,workspace)
                try:
                    self.assertTrue((await c._tool(root,'run_tests',{}))['success'])
                    artifact=await c.dispatch(root,'publish_program',{'title':'Fixture','summary':'Candidate'})
                    reviewer=c.agents[c._verify(root,artifact['id'])['agent_id']]
                    for path in FILES:await c._tool(reviewer,'read_file',{'path':path})
                    self.assertTrue((await c._tool(reviewer,'run_tests',{}))['success'])
                    await c._tool(reviewer,'run_check',{'code':'from log_summary import summarize\nassert summarize([])["total"]==0'})
                    evidence=c._publish(reviewer,'review','Fixture approval','Deliberate model-like approval that misses CLI errors')['id']
                    c._report(reviewer,'passed',['Fixture approval'],[evidence],criterion_checks=inspection_checks(task,[evidence]))
                    self.assertTrue(c._verified(artifact['id']))
                    args={'artifact_id':artifact['id'],'summary':'Finished'}
                    if broken:
                        with self.assertRaisesRegex(PolicyDenied,'Host acceptance check failed'):
                            await c.dispatch(root,'complete_program',args)
                        self.assertIsNone(c.final)
                    else:
                        await c.dispatch(root,'complete_program',args)
                        self.assertIsNotNone(c.final)
                    self.assertEqual(c.program_delivery.program.host_acceptance.context()['status'],'failed' if broken else 'passed')
                    self.assertTrue(store.verify_integrity())
                finally:
                    for pending in c.runners.values():pending.cancel()
                    await asyncio.gather(*c.runners.values(),return_exceptions=True)
                    store.close()
