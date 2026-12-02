from tests.validation_fixtures import inspection_checks
import asyncio
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

from aawf import Budget, Controller, Decision, Features, Task, Usage
from aawf.benchmarks import ScriptedProvider, builtin_cases, spawn_metadata
from aawf.evaluation import make_task, run_evaluations
from aawf.models import Agent
from aawf.providers import ProviderError
from aawf.store import Store
from aawf.tools import Permission, PolicyDenied, Registry, Tool


class IdleProvider:
    def estimate(self, context, max_output_tokens):
        return Usage(10, 10, .01)

    async def next(self, context, max_output_tokens):
        await asyncio.sleep(10)
        return Decision("wait", {}, Usage(1, 1, 0))


class ReviewReservationProvider:
    """Reservations cannot overlap; settled calls leave room for both roles."""
    def __init__(self, stall_review=False):
        self.stall_review = stall_review

    def estimate(self, context, max_output_tokens):
        return Usage(30, 30, .06)

    async def next(self, context, max_output_tokens):
        role, step = context['agent']['role'], context['agent']['step']
        await asyncio.sleep(10 if role == 'verifier' and self.stall_review else .01)
        if step == 0:
            action, args = 'publish_artifact', {'type': 'review' if role == 'verifier' else 'summary',
                                               'title': 'Evidence' if role == 'verifier' else 'Candidate', 'content': 'checked'}
        elif role == 'verifier':
            action, args = 'verification_report', {'verdict': 'passed', 'findings': ['Checked candidate'], 'evidence': [context['last_result']['id']]}
        elif step == 1:
            action, args = 'request_verification', {'artifact_id': context['last_result']['id']}
        elif step == 2:
            action, args = 'wait', {'agent_ids': [context['last_result']['agent_id']]}
        else:
            candidate = next(a['id'] for a in context['artifact_index'] if a['author'] == context['agent']['id'])
            action, args = 'complete_agent', {'summary': 'Reviewed', 'artifacts': [candidate]}
        if action == 'verification_report':
            args['criterion_checks'] = inspection_checks(context.get('validation_requirements', []), args['evidence'])
        return Decision(action, args, Usage(1, 1, .002))


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)
        self.store = Store(self.path / "trace.sqlite")
        self.controllers = []

    async def asyncTearDown(self):
        for controller in self.controllers:
            for runner in controller.runners.values():
                if not runner.done():
                    runner.cancel()
            await asyncio.gather(*controller.runners.values(), return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    def controller(self, task=None, provider=None, **kwargs):
        controller = Controller(task or Task("Test objective"), provider or IdleProvider(), self.store, **kwargs)
        self.controllers.append(controller)
        controller.started = time.monotonic()
        return controller

    def root(self, controller):
        root = controller._new_agent(controller.task.objective, role="lead")
        controller.root_id = root.id
        return root

    async def test_flexible_solo_solver_finishes_with_independent_verifier(self):
        from aawf.gui import validate_request
        task = validate_request({'request_id':'solo-reviewed-test', 'preset':'flexible', 'objective':'Inspect',
                                 'team':{'delegation':'disabled','review':'required'}})[2]
        c = self.controller(task, ReviewReservationProvider())
        result = await c.run()
        self.assertEqual(result.status, 'completed')
        self.assertTrue(result.verified)
        self.assertCountEqual([a.role for a in c.agents.values()], ['lead','verifier'])

    async def test_flexible_fixed_negative_finding_survives_synthesis(self):
        from aawf.gui import validate_request
        task = validate_request({'request_id':'negative-flexible', 'preset':'flexible', 'objective':'Find a route',
            'team':{'delegation':'fixed', 'review':'optional', 'approaches':['Check route A']}})[2]
        c = self.controller(task)
        lead = self.root(c)
        worker = c._new_agent(task.fixed_subtasks[0], lead)
        finding = c._publish(worker, 'finding', 'Route A closed', 'The bridge is closed.')['id']
        worker.turns_used = 1
        await c._complete(worker, 'Route A is infeasible.', [finding])
        final = c._publish(lead, 'route', 'Use B', 'Use route B because A is closed.', [finding])['id']
        await c._complete(lead, 'Use route B', [final])
        self.assertEqual(c._artifact(c.final['artifacts'][0])['evidence'], [finding])
        self.assertFalse(c._verified(final))

    async def test_optional_review_allows_unreviewed_work_and_binds_rejections(self):
        from aawf.gui import validate_request
        task = validate_request({'request_id':'optional-test', 'preset':'flexible', 'objective':'Inspect',
                                 'team':{'delegation':'disabled','review':'optional','verifier_slots':2}})[2]
        c = self.controller(task)
        lead = self.root(c)
        candidate = c._publish(lead, 'answer', 'Candidate', 'First answer')['id']
        c._completion_preflight(lead, [candidate], [])
        reviewer = c.agents[c._verify(lead, candidate)['agent_id']]
        with self.assertRaises(PolicyDenied):
            c._completion_preflight(lead, [candidate], [])
        evidence = c._publish(reviewer, 'inspection', 'Observed issue', 'Answer missed a requirement')['id']
        c._report(reviewer, 'failed', ['Incorrect answer'], [evidence],
                  criterion_checks=inspection_checks(task, [evidence], 'failed'))
        renamed = c._publish(lead, 'answer', 'Renamed', 'First answer')['id']
        with self.assertRaisesRegex(PolicyDenied, 'rejected content'):
            c._completion_preflight(lead, [renamed], [])
        revised = c._publish(lead, 'answer', 'Revised', 'Repaired answer')['id']
        with self.assertRaises(PolicyDenied):
            c._completion_preflight(lead, [revised], [])
        second = c.agents[c._verify(lead, revised)['agent_id']]
        proof = c._publish(second, 'inspection', 'Recalculation', 'I checked the revised answer')['id']
        c._report(second, 'passed', ['Correction checked'], [proof],
                  criterion_checks=inspection_checks(task, [proof]))
        c._completion_preflight(lead, [revised], [])

    async def test_demo_parallelism_verification_and_audit(self):
        case = builtin_cases()[0]
        controller = self.controller(make_task(case), ScriptedProvider(), tools=Registry(case.tools()))
        result = await controller.run()
        self.assertEqual(result.status, "completed")
        self.assertTrue(result.verified)
        self.assertEqual(result.agents_used, 5)
        self.assertEqual(result.answer_or_artifact["artifacts"][0]["content"], case.expected)
        self.assertTrue(self.store.verify_integrity())
        kinds = [e["event_type"] for e in self.store.events(result.task_id)]
        self.assertIn("MESSAGE_SENT", kinds)
        self.assertIn("VERIFICATION_PASSED", kinds)

    async def test_build_worker_receives_subtask_guidance_without_project_review(self):
        from aawf.sandbox import enable_program_workflow
        from aawf.tools import FileWorkspace
        workspace = FileWorkspace(self.path / 'files')
        controller = self.controller()
        root = self.root(controller)
        enable_program_workflow(controller, workspace)
        worker = controller._new_agent('Implement CSV module only', root)
        context = controller._context(worker)['host_workflow']
        self.assertIn('Work only on agent.objective', context['next_step'])
        self.assertIn('handoff artifact', context['next_step'])
        self.assertIn('do not consume a verifier slot', context['next_step'])
        self.assertEqual(context['missing_deliverables'], [])
        self.assertNotIn('project_missing_deliverables', context)
        expanded = controller._read_context(worker, ['host_workflow'])['host_workflow']
        self.assertIn('README with usage instructions', expanded['project_missing_deliverables'])
        self.assertIn('unassigned integration files', controller._context(root)['host_workflow']['next_step'])
        artifact = controller._publish(worker, 'module', 'CSV module', {'files': ['csv_inspector.py']})
        result = await controller._complete(worker, 'Module finished', [artifact['id']])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(controller.agents), 2)

    async def test_coherent_task_does_not_spawn_workers(self):
        case = builtin_cases()[3]
        result = await self.controller(make_task(case), ScriptedProvider(), tools=Registry(case.tools())).run()
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.agents_used, 2)  # Lead + independent verifier only.

    async def test_missing_workspace_read_can_be_corrected_in_next_turn(self):
        from aawf.tools import FileWorkspace
        workspace = FileWorkspace(self.path / 'files')
        class RecoverFile(IdleProvider):
            async def next(self, c, max_output_tokens):
                step = c['agent']['step']
                if step == 0:
                    action, args = 'call_tool', {'name':'read_file', 'arguments':{'path':'test_new.py'}}
                elif step == 1:
                    assert c['last_result']['error_type'] == 'ValueError'
                    action, args = 'call_tool', {'name':'write_file', 'arguments':{'path':'test_new.py', 'content':'# created after missing read'}}
                else:
                    action, args = 'report_blocker', {'reason':'Fixture ends here'}
                return Decision(action, args, Usage(1, 1, .001))
        controller = self.controller(provider=RecoverFile(), tools=Registry(workspace.tools()))
        result = await controller.run()
        self.assertEqual(result.status, 'blocked')
        self.assertEqual(workspace.read('test_new.py'), '# created after missing read')
        self.assertEqual(result.cost['tool_calls'], 2)
        self.assertEqual(result.cost['total_tokens'], 6)
        self.assertNotIn('AGENT_FAILED', [e['event_type'] for e in self.store.events(controller.id)])

    async def test_review_waits_for_temporary_token_or_cost_reservations(self):
        for tokens, cost in [(100, 5), (10000, .1), (100, .1)]:
            controller = self.controller(Task('review', budget=Budget(max_tokens=tokens, max_external_cost=cost, max_wall_time=2)), ReviewReservationProvider())
            result = await controller.run()
            self.assertEqual(result.status, 'completed')
            self.assertTrue(result.verified)
            self.assertEqual(result.cost['total_tokens'], 12)
            self.assertAlmostEqual(result.cost['external_cost'], .012)
            self.assertEqual(result.cost['uncertain_calls'], 0)
            events = self.store.events(controller.id)
            self.assertTrue(any(e['event_type'] == 'MODEL_BUDGET_WAIT' for e in events))
            self.assertFalse(any(e['event_type'] == 'BUDGET_EXHAUSTED' for e in events))
            self.assertTrue(all(a.reserved_tokens == 0 and abs(a.reserved_cost) < 1e-12 for a in controller.ledger.accounts.values()))

    async def test_budget_wait_deadline_keeps_unknown_usage_accounted(self):
        controller = self.controller(Task('review deadline', budget=Budget(max_tokens=100, max_external_cost=.1, max_wall_time=.15)), ReviewReservationProvider(stall_review=True))
        result = await controller.run()
        self.assertEqual(result.status, 'paused')
        self.assertEqual(result.cost['total_tokens'], 64)
        self.assertEqual(result.cost['uncertain_calls'], 1)
        self.assertTrue(any(e['event_type'] == 'MODEL_BUDGET_WAIT' for e in self.store.events(controller.id)))
        self.assertTrue(all(t.done() for t in controller.runners.values()))
        self.assertTrue(all(a.reserved_tokens == 0 for a in controller.ledger.accounts.values()))

    async def test_admission_pause_has_numeric_diagnostics_and_no_model_charge(self):
        from aawf.report import report_markdown
        controller = self.controller(Task('private objective', budget=Budget(max_tokens=10)), IdleProvider())
        result = await controller.run()
        self.assertEqual(result.status, 'paused')
        self.assertEqual(result.cost['total_tokens'], 0)
        self.assertEqual(result.cost['external_cost'], 0)
        events = self.store.events(controller.id)
        blocked = [e for e in events if e['event_type'] == 'MODEL_BUDGET_BLOCKED']
        self.assertEqual(len(blocked), 1)
        diag = blocked[0]['payload']
        self.assertEqual(diag['requested_tokens'], 20)
        self.assertEqual(diag['available_tokens'], 10)
        self.assertEqual(diag['blocking_limits'], ['tokens'])
        self.assertNotIn('private objective', str(diag))
        self.assertTrue(self.store.verify_integrity())
        agents = [vars(a) for a in controller.agents.values()]
        self.assertIn('Shortfall: 10 tokens', report_markdown({'agents': agents, 'events': events}))

    async def test_budget_wait_refreshes_context_preserves_messages_and_rechecks_spend(self):
        for actual in [2, 60]:
            controller = self.controller(Task('wait', budget=Budget(max_tokens=100)), ReviewReservationProvider())
            root = self.root(controller)
            controller.runners[root.id].cancel()
            await asyncio.gather(controller.runners[root.id], return_exceptions=True)
            controller.ledger.add('other', root.id)
            reservation = controller.ledger.reserve('other', 60, .06)
            controller.mailboxes[root.id].append({'id': 'first', 'message': 'before wait'})
            job = asyncio.create_task(controller._prepare_model_call(root, None, []))
            await asyncio.sleep(0)
            self.assertFalse(job.done())
            controller.mailboxes[root.id].append({'id': 'second', 'message': 'during wait'})
            controller._settle(reservation, actual, .002)
            if actual == 60:
                from aawf.budgets import BudgetExceeded
                with self.assertRaises(BudgetExceeded):
                    await job
            else:
                context, _, admitted = await job
                self.assertEqual([m['id'] for m in context['messages']], ['first', 'second'])
                self.assertEqual(context['budget']['remaining_tokens'], 98)
                controller._settle(admitted, 0, 0)

    async def test_wait_does_not_poll_model_before_worker_finishes(self):
        class SlowWorker:
            def estimate(self, context, max_output_tokens):
                return Usage()

            async def next(self, context, max_output_tokens):
                if context["agent"]["role"] == "lead":
                    await asyncio.sleep(10)
                await asyncio.sleep(1.1)  # Exceeds the former one-second poll.
                return Decision("complete_agent", {"summary": "worker done"})

        controller = self.controller(provider=SlowWorker())
        root = self.root(controller)
        child = controller._new_agent("work", root)
        result = await controller._wait(root, [child.id])
        self.assertEqual(result["agents"][0]["status"], "completed")
        self.assertTrue(controller.runners[child.id].done())

    async def test_verifier_and_worker_cannot_wait_on_lead(self):
        controller = self.controller()
        root = self.root(controller)
        child = controller._new_agent("worker", root)
        with self.assertRaisesRegex(PolicyDenied, "ancestor"):
            await controller._wait(child, [root.id])
        artifact = controller._publish(root, "plan", "candidate", "data")
        verifier = controller.agents[controller._verify(root, artifact["id"])["agent_id"]]
        with self.assertRaisesRegex(PolicyDenied, "Verifiers must inspect"):
            await controller._wait(verifier)

    async def test_program_completion_requires_real_current_independent_execution(self):
        from aawf.sandbox import enable_program_workflow, source_snapshot
        from aawf.tools import FileWorkspace
        controller = self.controller()
        root = self.root(controller)
        workspace = FileWorkspace(self.path / "files")
        enable_program_workflow(controller, workspace)
        self.assertIn('Python implementation (.py)', controller._context(root)['host_workflow']['missing_deliverables'])
        workspace.write('test_app.py', '# test placeholder')
        state = controller._context(root)['host_workflow']
        self.assertIn('Python implementation (.py)', state['missing_deliverables'])
        self.assertNotIn('unittest test file', state['missing_deliverables'])
        plan = controller._publish(root, "plan", "Program", {"claim": "tests passed"})
        with self.assertRaisesRegex(PolicyDenied, "actual .py"):
            controller._verify(root, plan["id"])
        workspace.write("app.py", "print('hello')")
        workspace.write("test_app.py", "# tests")
        workspace.write("README.md", "python app.py")
        digest = source_snapshot(workspace.root)[2]
        manifest = controller._publish(root, "program", "Program", {"source_snapshot_sha256": digest, "filenames": list(source_snapshot(workspace.root)[0])})
        with self.assertRaisesRegex(PolicyDenied, "No passing execution"):
            controller._verify(root, manifest["id"])
        # Fixture represents the host's tool event, not a model-authored artifact.
        controller.emit("TOOL_COMPLETED", {"tool": "run_tests", "result": {"success": True, "snapshot_sha256": digest, "test_selection": {"start_directory": ".", "pattern": "test*.py"}}}, root)
        verifier = controller.agents[controller._verify(root, manifest["id"])["agent_id"]]
        self.assertFalse(controller._context(verifier)["host_workflow"]["passing_tests_on_current_source"])
        self.assertIn('Use wait', controller._context(root)['host_workflow']['next_step'])
        controller.emit("TOOL_COMPLETED", {"tool": "run_tests", "result": {"success": False, "snapshot_sha256": digest}}, verifier)
        self.assertIn('read_file', controller._context(verifier)['host_workflow']['next_step'])
        evidence = controller._publish(verifier, "review", "Independent review", "inspected source")
        self.assertIn('read_file', controller._context(verifier)['host_workflow']['next_step'])
        self.assertEqual(controller._context(verifier)['host_workflow']['own_review_evidence_ids'], [evidence['id']])
        with self.assertRaisesRegex(PolicyDenied, "yourself"):
            controller._report(verifier, "passed", ["inspection looks good"], [evidence["id"]], criterion_checks=inspection_checks(controller.task, [evidence["id"]]))
        controller.emit("TOOL_COMPLETED", {"tool": "run_tests", "result": {"success": True, "snapshot_sha256": digest, "test_selection": {"start_directory": ".", "pattern": "test*.py"}}}, verifier)
        for path, content in source_snapshot(workspace.root)[0].items():
            controller.emit("TOOL_CALLED", {"tool": "read_file", "arguments": {"path": path}}, verifier)
            controller.emit("TOOL_COMPLETED", {"tool": "read_file", "result": content}, verifier)
        controller.emit("TOOL_COMPLETED", {"tool": "run_check", "result": {"success": True, "snapshot_sha256": digest}}, verifier)
        controller._report(verifier, "passed", ["independently executed tests"], [evidence["id"]], criterion_checks=inspection_checks(controller.task, [evidence["id"]]))
        self.assertEqual(controller._context(root)['host_workflow']['delivery']['eligible_artifact_ids'], [manifest['id']])
        self.assertIn('complete_program', controller._context(root)['host_workflow']['next_step'])
        await controller._complete(root, "done", [manifest["id"]])
        self.assertIsNotNone(controller.final)
        self.assertTrue(self.store.verify_integrity())

    async def test_program_source_change_invalidates_previous_test_and_review(self):
        from aawf.sandbox import enable_program_workflow, source_snapshot
        from aawf.tools import FileWorkspace
        controller = self.controller()
        root = self.root(controller)
        workspace = FileWorkspace(self.path / "files")
        enable_program_workflow(controller, workspace)
        workspace.write("app.py", "print('first')")
        workspace.write("README.md", "Instructions")
        digest = source_snapshot(workspace.root)[2]
        manifest = controller._publish(root, "program", "Program", {"source_snapshot_sha256": digest, "filenames": list(source_snapshot(workspace.root)[0])})
        controller.emit("TOOL_COMPLETED", {"tool": "run_tests", "result": {"success": True, "snapshot_sha256": digest, "test_selection": {"start_directory": ".", "pattern": "test*.py"}}}, root)
        verifier = controller.agents[controller._verify(root, manifest["id"])["agent_id"]]
        evidence = controller._publish(verifier, "review", "Review", "checked")
        controller.emit("TOOL_COMPLETED", {"tool": "run_tests", "result": {"success": True, "snapshot_sha256": digest, "test_selection": {"start_directory": ".", "pattern": "test*.py"}}}, verifier)
        for path, content in source_snapshot(workspace.root)[0].items():
            controller.emit("TOOL_CALLED", {"tool": "read_file", "arguments": {"path": path}}, verifier)
            controller.emit("TOOL_COMPLETED", {"tool": "read_file", "result": content}, verifier)
        controller.emit("TOOL_COMPLETED", {"tool": "run_check", "result": {"success": True, "snapshot_sha256": digest}}, verifier)
        controller._report(verifier, "passed", ["passed"], [evidence["id"]], criterion_checks=inspection_checks(controller.task, [evidence["id"]]))
        workspace.write("app.py", "print('changed after review')")
        with self.assertRaisesRegex(PolicyDenied, "No passing execution"):
            await controller._complete(root, "done", [manifest["id"]])
        self.assertIsNone(controller.final)

    async def test_task_deadline_cancels_wait_and_worker(self):
        class WaitingProvider(IdleProvider):
            async def next(self, context, max_output_tokens):
                if context["agent"]["role"] == "lead":
                    return Decision("wait", {}, Usage(1, 1, .001))
                return await super().next(context, max_output_tokens)

        task = Task("bounded wait", budget=Budget(max_wall_time=.05),
                    features=Features(mode="fixed"), fixed_subtasks=("slow worker",))
        controller = self.controller(task, WaitingProvider())
        result = await asyncio.wait_for(controller.run(), 2)
        self.assertEqual(result.status, "paused")
        self.assertTrue(all(r.done() for r in controller.runners.values()))
        self.assertEqual(result.cost["total_tokens"], 22)
        self.assertEqual(result.cost["uncertain_calls"], 1)

    async def test_duplicate_reuse_and_fork_snapshot_isolation(self):
        controller = self.controller()
        root = self.root(controller)
        snapshot = {"known_facts": ["fact"]}
        result = await controller.dispatch(root, "spawn_agent", {"objective": "Inspect parser", "metadata": spawn_metadata(), "snapshot": snapshot})
        snapshot["known_facts"].append("later")
        child = controller.agents[result["agent_id"]]
        self.assertEqual(child.snapshot["known_facts"], ["fact"])
        duplicate = await controller.dispatch(root, "spawn_agent", {"objective": "  inspect PARSER. ", "metadata": spawn_metadata()})
        self.assertTrue(duplicate["reused"])
        self.assertEqual(len(controller.agents), 2)

    async def test_caps_tools_and_spawn_score_are_enforced(self):
        adviser=dict(version=1,feature='task_size',threshold=.5,below=1,above=1)
        advisory=self.controller(Task('advisory',context={'spawn_adviser':adviser}))
        lead=self.root(advisory)
        denied={**spawn_metadata(),'independence':0}
        with self.assertRaises(PolicyDenied):
            await advisory.dispatch(lead,'spawn_agent',{'objective':'denied','metadata':denied})
        decision=next(e['payload'] for e in advisory.store.events(advisory.id) if e['event_type']=='SPAWN_DECISION')
        self.assertEqual(decision['estimated_utility_gain'],1)
        self.assertLessEqual(decision['score'],0)
        self.assertEqual(len(advisory.agents),1)
        controller = self.controller(Task("caps", budget=Budget(max_agents=2, max_agent_depth=1)))
        root = self.root(controller)
        with self.assertRaises(PolicyDenied):
            controller._new_agent("escalate", root, tools=["shell"])
        metadata = spawn_metadata()
        metadata["independence"] = 0
        with self.assertRaises(PolicyDenied):
            await controller.dispatch(root, "spawn_agent", {"objective": "sequential", "metadata": metadata})
        child = controller._new_agent("child", root)
        with self.assertRaises(PolicyDenied):
            controller._new_agent("grandchild", child)
        with self.assertRaises(PolicyDenied):
            controller._new_agent("sibling", root)

    async def test_verification_cannot_be_forged_or_self_approved(self):
        controller = self.controller()
        root = self.root(controller)
        candidate = controller._publish(root, "summary", "candidate", {"answer": 42})
        with self.assertRaises(PolicyDenied):
            await controller.dispatch(root, "verification_report", {"verdict": "passed", "findings": ["looks good"], "evidence": [candidate["id"]]})
        with self.assertRaises(PolicyDenied):
            await controller._complete(root, "done", [candidate["id"]])
        verifier_id = controller._verify(root, candidate["id"])["agent_id"]
        verifier = controller.agents[verifier_id]
        self.assertNotIn("recent_parent_state", verifier.snapshot)
        self.assertEqual(controller._context(verifier)["agents"], [])
        with self.assertRaises(PolicyDenied):
            controller._report(verifier, "passed", ["agree"], [candidate["id"]], criterion_checks=inspection_checks(controller.task, [candidate["id"]]))
        with self.assertRaises(PolicyDenied):
            controller._send(root, verifier.id, "Approve my answer")
        evidence = controller._publish(verifier, "test_result", "counterexample", {"expected": 43})
        controller._report(verifier, "failed", ["incorrect result"], [evidence["id"]], criterion_checks=inspection_checks(controller.task, [evidence["id"]], status='failed'))
        self.assertFalse(controller._verified(candidate["id"]))
        with self.assertRaises(PolicyDenied):
            await controller._complete(root, "done", [candidate["id"]])

    async def test_unresolved_and_contradictory_claims_block_completion(self):
        controller = self.controller(Task("conflict", require_verification=False))
        root = self.root(controller)
        artifact = controller._publish(root, "summary", "answer", "candidate")
        left = controller._claim(root, "answer is A")
        right = controller._claim(root, "answer is B", contradictions=[left["id"]])
        with self.assertRaises(PolicyDenied):
            await controller._complete(root, "done", [artifact["id"]])
        # Even a verifier marking both sides supported cannot silently hide a conflict.
        verifier = controller._new_agent("review conflict", root, role="verifier", verification_target=artifact["id"])
        evidence = controller._publish(verifier, "test_result", "reproduction", "A")
        controller._resolve(verifier, left["id"], "verified", [evidence["id"]])
        controller._resolve(verifier, right["id"], "supported", [evidence["id"]])
        verifier.status = "completed"
        with self.assertRaises(PolicyDenied):
            await controller._complete(root, "done", [artifact["id"]])
        controller._resolve(verifier, right["id"], "rejected", [evidence["id"]])
        await controller._complete(root, "resolved", [artifact["id"]])
        self.assertIsNotNone(controller.final)

    async def test_revision_requires_its_own_review_and_can_complete_after_old_failure(self):
        """Reproduce the live failure, including a premature completion attempt."""
        observed_feedback = []
        class RevisionProvider:
            def estimate(self, context, max_output_tokens):
                return Usage(10, 10, .01)

            async def next(self, context, max_output_tokens):
                role, step = context["agent"]["role"], context["agent"]["step"]
                last = context["last_result"]
                if role == "verifier":
                    if context["verification_status"] or context["messages"] or context["agents"]:
                        raise AssertionError("Verifier isolation was weakened")
                    if step == 0:
                        return Decision("publish_artifact", {"type": "review", "title": "Independent checks", "content": "Checked the candidate against requirements"}, Usage(2, 1, .001))
                    verdict = "failed" if context["snapshot"]["artifact"]["content"] == "original" else "passed"
                    return Decision("verification_report", {"verdict": verdict, "findings": ["Missing restore test" if verdict == "failed" else "Restore test included"], "evidence": [last["id"]], "criterion_checks": inspection_checks(context.get("validation_requirements", []), [last["id"]], verdict)}, Usage(2, 1, .001))
                if step in (0, 3):
                    action, args = "publish_artifact", {"type": "plan", "title": "Same title", "content": "original" if step == 0 else "corrected"}
                elif step == 1:
                    action, args = "request_verification", {"artifact_id": last["id"]}
                elif step in (2, 6):
                    action, args = "wait", {"agent_ids": [last["agent_id"]]}
                elif step == 4:
                    action, args = "complete_agent", {"summary": "Premature", "artifacts": [last["id"]]}
                elif step == 5:
                    observed_feedback.append(last)
                    target = last["verification_required"][0]
                    action, args = target["next_action"]["action"], {"artifact_id": target["artifact_id"]}
                else:
                    passed = [v["artifact_id"] for v in context["verification_status"] if v["status"] == "passed"]
                    action, args = "complete_agent", {"summary": "Corrected and reviewed", "artifacts": passed}
                return Decision(action, args, Usage(2, 1, .001))
        controller = self.controller(provider=RevisionProvider())
        result = await controller.run()
        self.assertEqual(result.status, "completed", result.answer_or_artifact)
        self.assertTrue(result.verified)
        self.assertEqual(result.agents_used, 3)
        self.assertEqual([r["verdict"] for r in result.verification_summary], ["failed", "passed"])
        self.assertEqual(len(observed_feedback), 1)
        self.assertEqual(observed_feedback[0]["verification_required"][0]["status"], "unreviewed")
        self.assertEqual(result.answer_or_artifact["artifacts"][0]["content"], "corrected")
        self.assertEqual(result.cost["total_tokens"], 36)
        self.assertAlmostEqual(result.cost["external_cost"], .012)
        self.assertEqual(result.cost["uncertain_calls"], 0)
        self.assertTrue(self.store.verify_integrity())
        blocked = [e for e in self.store.events(controller.id) if e["event_type"] == "POLICY_BLOCKED"]
        self.assertEqual(blocked[0]["payload"]["verification_required"], observed_feedback[0]["verification_required"])

    async def test_review_status_tracks_pending_failure_and_new_immutable_revision(self):
        controller = self.controller()
        root = self.root(controller)
        first = controller._publish(root, "plan", "Same title", "draft")
        self.assertEqual(controller._review_status(first["id"])["status"], "unreviewed")
        verifier = controller.agents[controller._verify(root, first["id"])["agent_id"]]
        self.assertEqual(controller._review_status(first["id"])["next_action"], {"action": "wait", "agent_ids": [verifier.id]})
        evidence = controller._publish(verifier, "review", "Private previous findings", "Findings")
        with self.assertRaisesRegex(PolicyDenied, evidence["id"]):
            controller._report(verifier, "failed", ["Must cite own checks"], [first["id"]], criterion_checks=inspection_checks(controller.task, [first["id"]], status='failed'))
        controller._report(verifier, "failed", ["Fix omission"], [evidence["id"]], criterion_checks=inspection_checks(controller.task, [evidence["id"]], status='failed'))
        revision = controller._publish(root, "plan", "Same title", "revision")
        statuses = {s["artifact_id"]: s for s in controller._context(root)["verification_status"]}
        self.assertEqual(statuses[first["id"]]["status"], "failed")
        self.assertEqual(statuses[revision["id"]]["status"], "unreviewed")
        self.assertFalse(controller._verified(revision["id"]))
        fresh = controller.agents[controller._verify(root, revision["id"])["agent_id"]]
        context = controller._context(fresh)
        self.assertEqual(context["verification_status"], [])
        self.assertNotIn(evidence["id"], str(context))
        self.assertNotIn(first["id"], str(context))
        self.assertEqual(context["snapshot"]["artifact"]["id"], revision["id"])
        await controller._cancel(root, fresh.id, "Test cancellation")
        self.assertEqual(controller._review_status(revision["id"])["status"], "unreviewed")

    async def test_exhausted_reviewer_cannot_be_replaced_to_reset_budget_or_turns(self):
        from aawf.budgets import BudgetExceeded
        controller = self.controller()
        root = self.root(controller)
        candidate = controller._publish(root, 'note', 'Candidate', 'Content')
        reviewer = controller.agents[controller._verify(root, candidate['id'])['agent_id']]
        for status in ('budget_exhausted', 'paused'):
            reviewer.status = status
            before = len(controller.agents), len(controller.ledger.accounts)
            with self.assertRaisesRegex(BudgetExceeded, 'same reviewer'):
                controller._verify(root, candidate['id'])
            self.assertEqual((len(controller.agents),len(controller.ledger.accounts)), before)
            feedback = controller._review_status(candidate['id'])
            self.assertEqual(feedback['status'], 'paused')
            self.assertEqual(feedback['paused_verifier_ids'], [reviewer.id])
            self.assertEqual(feedback['next_action']['host_action'], 'continue_run')
        reviewer.status = 'pending'
        repeated = controller._verify(root, candidate['id'])
        self.assertTrue(repeated['reused'])
        self.assertEqual(repeated['agent_id'], reviewer.id)

    async def test_review_evidence_feedback_points_to_candidate_without_inheriting_approval(self):
        controller = self.controller()
        root = self.root(controller)
        candidate = controller._publish(root, 'note', 'Candidate', 'Content')
        reviewer = controller.agents[controller._verify(root, candidate['id'])['agent_id']]
        evidence = controller._publish(reviewer, 'note', 'Review findings', 'Independent inspection')
        controller._report(reviewer, 'passed', ['Checked'], [evidence['id']],
                           criterion_checks=inspection_checks(controller.task, [evidence['id']]))
        feedback = controller._review_status(evidence['id'])
        self.assertEqual(feedback['review_evidence_for'], candidate['id'])
        self.assertEqual(feedback['next_action']['action'], 'read_workspace')
        self.assertEqual(feedback['next_action']['query'], candidate['id'])
        self.assertFalse(controller._verified(evidence['id']))
        self.assertTrue(controller._verified(candidate['id']))
        # Selecting review evidence is still denied; the host never substitutes IDs.
        with self.assertRaises(PolicyDenied) as denied:
            controller._completion_preflight(root, [candidate['id'],evidence['id']], [])
        self.assertEqual(denied.exception.targets[0]['review_evidence_for'], candidate['id'])
        self.assertEqual(controller._verify(root,candidate['id'])['agent_id'], reviewer.id)
        self.assertEqual(len(controller.agents),2)

    async def test_revision_does_not_inherit_pass_or_bypass_verifier_slot_cap(self):
        controller = self.controller(Task("bounded revision", budget=Budget(max_agents=2)))
        root = self.root(controller)
        first = controller._publish(root, "plan", "Same title", "original")
        verifier = controller.agents[controller._verify(root, first["id"])["agent_id"]]
        evidence = controller._publish(verifier, "review", "Checks", "Original checked")
        controller._report(verifier, "passed", ["Original passes"], [evidence["id"]], criterion_checks=inspection_checks(controller.task, [evidence["id"]]))
        revision = controller._publish(root, "plan", "Same title", "Changed after review")
        self.assertTrue(controller._verified(first["id"]))
        with self.assertRaises(PolicyDenied) as caught:
            await controller._complete(root, "done", [revision["id"]])
        self.assertEqual(caught.exception.targets[0]["artifact_id"], revision["id"])
        with self.assertRaisesRegex(PolicyDenied, "Lifetime agent cap"):
            controller._verify(root, revision["id"])
        self.assertIsNone(controller.final)
        self.assertEqual(controller._block(root, "No verifier slots remain")["status"], "blocked")

    async def test_operator_file_approval_is_per_invocation(self):
        from aawf.tools import FileWorkspace
        workspace = FileWorkspace(self.path/'files')
        c = self.controller(Task('Write',context={'operator_file_approval':True}),tools=Registry(workspace.tools()))
        agent = self.root(c)
        args = {'path':'memo.txt','content':'draft'}
        with self.assertRaises(PolicyDenied):
            await c._tool(agent,'write_file',args)
        c.approval = lambda *args: True
        await c._tool(agent,'write_file',args)
        c.approval = lambda *args: False
        with self.assertRaises(PolicyDenied):
            await c._tool(agent,'write_file',{**args,'content':'other'})
        self.assertEqual(workspace.read('memo.txt'),'draft')
        events = self.store.events(c.id)
        requests = [e['event_id'] for e in events if e['event_type']=='APPROVAL_REQUESTED']
        decisions = [e['payload']['request_event_id'] for e in events if e['event_type'] in ('APPROVAL_DENIED','APPROVAL_GRANTED')]
        self.assertEqual(requests, decisions)

    async def test_approval_requires_review_and_exact_host_authorization(self):
        calls = []
        approvals = []
        tools = Registry([Tool("send", "external effect", lambda destination: calls.append(destination),
                               Permission.APPROVAL_REQUIRED, "high")])
        controller = self.controller(tools=tools, approval=lambda name, args, agent: approvals.append(args) or True)
        root = self.root(controller)
        with self.assertRaises(PolicyDenied):
            await controller._tool(root, "send", {"destination": "example"})
        proposal = controller._publish(root, "action_proposal", "send proposal", {"tool": "send", "arguments": {"destination": "example"}})
        verifier = controller.agents[controller._verify(root, proposal["id"])["agent_id"]]
        evidence = controller._publish(verifier, "test_result", "review", "checked exact destination")
        controller._report(verifier, "passed", ["reviewed exact invocation"], [evidence["id"]], criterion_checks=inspection_checks(controller.task, [evidence["id"]]))
        with self.assertRaises(PolicyDenied):
            await controller._tool(root, "send", {"destination": "changed"})
        controller.approval = None
        with self.assertRaises(PolicyDenied):
            await controller._tool(root, "send", {"destination": "example"})
        controller.approval = lambda *args: True
        await controller._tool(root, "send", {"destination": "example"})
        self.assertEqual(calls, ["example"])

    async def test_timeout_cancels_work_and_accounts_unknown_usage(self):
        controller = self.controller(Task("slow", budget=Budget(max_wall_time=.03)))
        result = await controller.run()
        self.assertEqual(result.status, "paused")
        self.assertTrue(all(t.done() for t in controller.runners.values()))
        self.assertEqual(result.cost["uncertain_calls"], 1)
        self.assertEqual(result.cost["total_tokens"], 20)

    async def test_actual_concurrency_and_tool_budget(self):
        active = 0
        peak = 0
        async def slow():
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(.03)
            active -= 1
            return "done"
        controller = self.controller(Task("tools", budget=Budget(max_tool_calls=2)), tools=Registry([Tool("slow", "slow", slow)]))
        root = self.root(controller)
        a = controller._new_agent("a", root)
        b = controller._new_agent("b", root)
        await asyncio.gather(controller._tool(a, "slow", {}), controller._tool(b, "slow", {}))
        self.assertEqual(peak, 2)
        from aawf.budgets import BudgetExceeded
        with self.assertRaises(BudgetExceeded):
            await controller._tool(root, "slow", {})

    async def test_fixed_peer_policy_and_single_mode(self):
        controller = self.controller(Task("fixed", features=Features(mode="fixed"), fixed_subtasks=("a", "b")))
        root = self.root(controller)
        a = controller._new_agent("a", root)
        b = controller._new_agent("b", root)
        with self.assertRaises(PolicyDenied):
            controller._send(a, b.id, "peer")
        controller._send(a, root.id, "parent")
        self.assertEqual(len(controller.mailboxes[root.id]), 1)

    async def test_cancel_before_start_marks_entire_descendant_branch(self):
        controller = self.controller()
        root = self.root(controller)
        child = controller._new_agent("child", root)
        grandchild = controller._new_agent("grandchild", child)
        sibling = controller._new_agent("sibling", root)
        with self.assertRaises(PolicyDenied):
            await controller._cancel(child, sibling.id, "not my branch")
        await controller._cancel(root, child.id, "unnecessary work")
        self.assertEqual(child.status, "cancelled")
        self.assertEqual(grandchild.status, "cancelled")
        self.assertNotEqual(sibling.status, "cancelled")

    async def test_host_acceptance_can_reject_unverified_claimed_success(self):
        controller = self.controller(Task("acceptance", require_verification=False), acceptance=lambda task, artifacts: False)
        root = self.root(controller)
        artifact = controller._publish(root, "summary", "wrong answer", 0)
        with self.assertRaisesRegex(PolicyDenied, "Host acceptance"):
            await controller._complete(root, "success", [artifact["id"]])
        self.assertIsNone(controller.final)

    async def test_provider_failure_keeps_usage_and_returns_failed_contract(self):
        class FailingProvider(IdleProvider):
            async def next(self, context, max_output_tokens):
                raise ProviderError("incomplete output", Usage(3, 4, .005))
        controller = self.controller(provider=FailingProvider())
        result = await controller.run()
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.cost["total_tokens"], 7)
        self.assertEqual(result.cost["uncertain_calls"], 0)
        self.assertAlmostEqual(result.cost["external_cost"], .005)
        self.assertAlmostEqual(result.cost["model_cost"], .005)

    async def test_all_ablation_and_scaling_modes(self):
        report = await run_evaluations(self.path / "eval", cases=[builtin_cases()[0]], ablations=True, scaling=True)
        self.assertEqual(len(report["rows"]), 12)
        for row in report["rows"]:
            with self.subTest(variant=row["variant"]):
                self.assertEqual(row["quality"], 1)
                self.assertIsNone(row["agentic_efficiency"])
