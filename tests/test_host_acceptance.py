import ast
import asyncio
import copy
import unittest
from dataclasses import asdict, replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aawf import Controller
from aawf.acceptance_profiles import contract, validate
from aawf.budgets import BudgetExceeded
from aawf.continuation import load_checkpoint, restore_controller, save_checkpoint
from aawf.dependencies import environment
from aawf.gui import validate_request
from aawf.report import report_markdown
from aawf.sandbox import enable_program_workflow, source_snapshot
from aawf.tools import PolicyDenied, Registry
from tests import test_delivery as delivery
from tests.test_runtime import IdleProvider


class HostAcceptanceTests(unittest.IsolatedAsyncioTestCase):
    asyncTearDown = delivery.DeliveryTests.asyncTearDown
    publish = delivery.DeliveryTests.publish
    approve = delivery.DeliveryTests.approve
    reviewer = delivery.DeliveryTests.reviewer
    evidence = delivery.DeliveryTests.evidence
    delivery = delivery.DeliveryTests.delivery

    async def asyncSetUp(self):
        await delivery.DeliveryTests.asyncSetUp(self)
        self.env = environment('stdlib', 'sha256:' + 'a' * 64)
        self.c.task = replace(self.c.task, context={'python_sandbox':True,
            'execution_environment':self.env, 'host_acceptance':contract('log_report_v1')})
        enable_program_workflow(self.c, self.files)
        self.gate = self.c.program_delivery.program.host_acceptance
        self.success = False
        self.marker = True
        async def check(code, timeout_seconds):
            token = ast.literal_eval(code.splitlines()[-1][6:-1])
            return {'success':self.success, 'stdout':token if self.marker else '',
                    'stderr':'' if self.success else 'AssertionError: invalid UTF-8 must not expose a traceback',
                    'snapshot_sha256':source_snapshot(self.files.root)[2], 'execution_environment':copy.deepcopy(self.env)}
        self.runner = SimpleNamespace(run_check=AsyncMock(side_effect=check))
        self.gate.runner = self.runner

    def passed_tests(self, agent, pattern='test*.py'):
        result = {'success':True, 'snapshot_sha256':source_snapshot(self.files.root)[2],
                  'execution_environment':self.env, 'test_selection':{'start_directory':'.','pattern':pattern}}
        self.c.emit('TOOL_COMPLETED', {'tool':'run_tests','result':result}, agent)
        if agent.role=='verifier':
            self.c.emit('TOOL_COMPLETED', {'tool':'run_check','result':result}, agent)

    async def prepared(self):
        self.passed_tests(self.root)
        artifact=await self.publish()
        await self.approve(artifact)
        return artifact

    async def test_model_pass_cannot_bypass_host_failure_or_repeat_execution(self):
        artifact=await self.prepared()
        before=self.c.ledger.tool_calls
        self.assertTrue(self.c._verified(artifact['id']))
        for action,args in [('complete_program',{'artifact_id':artifact['id'],'summary':'Done'}),
                            ('complete_agent',{'artifacts':[artifact['id']],'summary':'Done'})]:
            with self.assertRaisesRegex(PolicyDenied,'invalid UTF-8'):
                await self.c.dispatch(self.root,action,args)
        self.assertIsNone(self.c.final)
        self.assertEqual(self.runner.run_check.await_count,1)
        self.assertEqual(self.c.ledger.tool_calls,before+1)
        self.assertEqual(self.delivery()['eligible_artifact_ids'],[])
        self.assertEqual(self.gate.context()['status'],'failed')
        self.assertTrue(self.store.verify_integrity())
        text=report_markdown({'events':[{'event_type':'TASK_STARTED','payload':asdict(self.c.task)},*self.store.events(self.c.id)]})
        self.assertIn('Host executable acceptance',text)
        self.assertIn('invalid UTF-8',text)

    async def test_source_repair_requires_new_review_and_new_bound_check(self):
        old=await self.prepared()
        with self.assertRaises(PolicyDenied):await self.c._complete(self.root,'Done',[old['id']])
        self.files.write('app.py','print(2)')
        self.success=True
        with self.assertRaises(PolicyDenied):await self.c._complete(self.root,'Done',[old['id']])
        self.assertEqual(self.runner.run_check.await_count,1)
        self.assertEqual(self.gate.context()['status'],'pending')
        new=await self.prepared()
        await self.c.dispatch(self.root,'complete_program',{'artifact_id':new['id'],'summary':'Repaired'})
        self.assertEqual(self.c.final['artifacts'],[new['id']])
        self.assertEqual(self.runner.run_check.await_count,2)
        self.assertEqual(self.gate.context()['status'],'passed')
        self.assertIs(await self.gate.evaluate(),True)
        self.assertEqual(self.runner.run_check.await_count,2)

    async def test_premature_success_and_mismatched_snapshot_are_not_passes(self):
        self.success=True;self.marker=False
        self.assertIsNot(await self.gate.evaluate(),True)
        self.assertEqual(self.gate.context()['status'],'failed')
        self.files.write('app.py','print(3)')
        self.runner.run_check.side_effect=None
        self.runner.run_check.return_value={'success':True,'stdout':'wrong marker',
            'snapshot_sha256':'stale','execution_environment':self.env}
        self.assertIsNot(await self.gate.evaluate(),True)
        self.assertEqual(self.gate.context()['status'],'unavailable')

    async def test_failed_host_check_retains_only_own_current_complete_reads_for_repair(self):
        self.files.write('app.py', 'print("broken")')
        self.files.write('large.py', '#' + 'x' * 9000)
        await self.c._tool(self.root, 'read_file', {'path': 'app.py'})
        await self.c._tool(self.root, 'read_file', {'path': 'large.py'})
        await self.gate.evaluate()
        self.root.history = []  # Read memory survives the short action-history window.
        context = self.c.context_provider(self.root)
        rows = {r['path']: r for r in context['source_inspections']['files']}
        self.assertEqual(set(rows), {'app.py', 'large.py'})
        self.assertEqual(rows['app.py']['content'], 'print("broken")')
        self.assertFalse(rows['large.py']['content_included'])
        self.assertNotIn('content', rows['large.py'])
        self.assertIn('concrete repair', context['next_step'])
        # Independent reviewers receive only their own reads, never the lead's.
        review = self.c._new_agent('Review', self.root, role='verifier')
        self.assertEqual(self.c.context_provider(review)['source_inspections']['files'], [])
        # Host reconstruction retains read evidence without replaying it.
        enable_program_workflow(self.c, self.files)
        self.assertEqual(self.c.context_provider(self.root)['source_inspections'], context['source_inspections'])
        self.files.write('app.py', 'print("changed")')
        self.assertEqual(self.c.context_provider(self.root)['host_acceptance']['status'], 'pending')
        program = self.c.program_delivery.program
        self.assertNotIn('app.py', program.current_reads(self.root, source_snapshot(self.files.root)[0]))
        # Retain other current reads after an edit invalidates the failed snapshot.
        self.assertEqual([r['path'] for r in self.c.context_provider(self.root)['source_inspections']['files']], ['large.py'])
        await self.c._tool(self.root, 'read_file', {'path': 'app.py'})
        current = {r['path']: r for r in self.c.context_provider(self.root)['source_inspections']['files']}
        self.assertEqual(current['app.py']['content'], 'print("changed")')

    async def test_failure_cache_survives_resume_and_contract_cannot_change(self):
        await self.gate.evaluate()
        self.c.request_pause()
        await asyncio.gather(*self.c.runners.values(),return_exceptions=True)
        save_checkpoint(self.c,SimpleNamespace(elapsed_time=1,status='paused'))
        state=load_checkpoint(self.store,self.c.id)
        changed=replace(self.c.task,context={**self.c.task.context,'host_acceptance':None})
        with self.assertRaisesRegex(ValueError,'same host acceptance'):
            restore_controller(SimpleNamespace(task=changed),state,self.c.task.budget)
        restored=Controller(self.c.task,IdleProvider(),self.store,Registry(self.files.tools()))
        restore_controller(restored,state,self.c.task.budget)
        enable_program_workflow(restored,self.files)
        gate=restored.program_delivery.program.host_acceptance
        gate.runner=SimpleNamespace(run_check=AsyncMock(side_effect=AssertionError('Cached execution must not repeat')))
        self.assertIsNot(await gate.evaluate(),True)
        gate.runner.run_check.assert_not_awaited()
        self.assertEqual(restored.ledger.tool_calls,self.c.ledger.tool_calls)

    async def test_single_mode_and_tool_budget_still_enforce_host_checks(self):
        self.c.task=replace(self.c.task,require_verification=False,
            features=replace(self.c.task.features,mode='single',verification=False))
        self.passed_tests(self.root);artifact=await self.publish()
        with self.assertRaises(PolicyDenied):await self.c._complete(self.root,'Done',[artifact['id']])
        self.files.write('app.py','print(4)')
        self.c.ledger.tool_calls=self.c.task.budget.max_tool_calls
        with self.assertRaises(BudgetExceeded):await self.gate.evaluate()
        self.assertEqual(self.runner.run_check.await_count,1)

    async def test_cancellation_and_infrastructure_error_never_record_pass(self):
        self.runner.run_check.side_effect=asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):await self.gate.evaluate()
        self.assertEqual(self.gate.context()['status'],'interrupted')
        self.runner.run_check.side_effect=OSError('private environment detail')
        self.assertIsNot(await self.gate.evaluate(),True)
        self.assertEqual(self.gate.context()['status'],'unavailable')
        self.assertNotIn('private',self.gate.context()['diagnostic'])


class AcceptanceContractTests(unittest.TestCase):
    def test_only_host_profiles_and_python_builds_are_accepted(self):
        base={'request_id':'host-acceptance-test','objective':'Build logs','python_sandbox':True,'acceptance_profile':'log_report_v1'}
        task=validate_request(base)[2]
        self.assertEqual(task.context['host_acceptance'],contract('log_report_v1'))
        for value in ('unknown','../../checks.py',{},True):
            with self.subTest(value=value),self.assertRaises(ValueError):validate_request({**base,'acceptance_profile':value})
        with self.assertRaises(ValueError):validate_request({**base,'python_sandbox':False})
        for field,value in [('version',True),('check_sha256','changed')]:
            with self.assertRaises(ValueError):validate({**contract('log_report_v1'),field:value})
        self.assertNotIn('host_acceptance',validate_request({**base,'acceptance_profile':'none'})[2].context)
