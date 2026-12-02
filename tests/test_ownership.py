import asyncio
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path

from aawf import Budget, Controller, Task
from aawf.ownership import FileOwnership
from aawf.sandbox import enable_program_workflow
from aawf.store import Store
from aawf.tools import FileWorkspace, PolicyDenied, Registry
from tests.test_runtime import IdleProvider


class OwnershipTests(unittest.IsolatedAsyncioTestCase):
    async def test_replacement_preserves_scope_tools_and_remaining_grant(self):
        from examples.program_reassignment import spawn
        child=self.c._new_agent('Original',self.root,tools=['edit_file'],files=['pending.py'],
                                budget={'max_tokens':100,'max_external_cost':0})
        args=spawn('Replacement',recover_worker_id=child.id).arguments
        with self.assertRaises(PolicyDenied):
            self.c._spawn(self.root,**args)
        self.c._block(child,'Stopped')
        for extra in ({'files':['done.py']},{'tools':['write_file']},{'budget':{'max_tokens':101}}):
            with self.assertRaises(PolicyDenied):
                self.c._spawn(self.root,**args,**extra)
        recipient=self.c._spawn(self.root,**args)['agent_id']
        self.assertEqual(self.c.file_ownership.state()['owners']['pending.py'],recipient)
        self.assertEqual(self.c.ledger.accounts[recipient].token_limit,100)
        with self.assertRaises(PolicyDenied):
            self.c._spawn(self.root,**args)
    async def test_restore_only_schedules_the_replacement(self):
        from aawf.continuation import checkpoint_state, restore_controller
        from examples.program_reassignment import spawn
        original = self.c._new_agent('Original', self.root, files=['display.py'])
        self.c._block(original, 'Cannot proceed')
        replacement = self.c._spawn(self.root, **spawn('Finish display', recover_worker_id=original.id).arguments)['agent_id']
        state = checkpoint_state(self.c, 1, 'paused')
        resumed = Controller(self.c.task, IdleProvider(), self.store, Registry(self.files.tools()))
        enable_program_workflow(resumed, self.files)
        restore_controller(resumed, state, self.c.task.budget)
        self.assertEqual(resumed.agents[original.id].status, 'blocked')
        self.assertNotIn(original.id, resumed._resumed_agents)
        self.assertIn(replacement, resumed._resumed_agents)
        self.assertEqual(resumed.file_ownership.state()['owners']['display.py'], replacement)
        self.assertEqual(resumed.ledger.accounts[original.id], self.c.ledger.accounts[original.id])

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.files = FileWorkspace(Path(self.tmp.name) / 'files')
        self.c = Controller(Task('Build', budget=Budget(max_agents=8)), IdleProvider(), self.store, Registry(self.files.tools()))
        self.c.started = time.monotonic()
        enable_program_workflow(self.c, self.files)
        self.root = self.c._new_agent('Build', role='lead'); self.c.root_id = self.root.id

    async def asyncTearDown(self):
        for runner in self.c.runners.values(): runner.cancel()
        await asyncio.gather(*self.c.runners.values(), return_exceptions=True)
        self.store.close(); self.tmp.cleanup()

    async def write(self, agent, path, content='value = 1\n'):
        return await self.c.dispatch(agent, 'call_tool', {'name': 'write_file', 'arguments': {'path': path, 'content': content}})

    async def test_assignments_enforce_disjoint_scopes_and_atomic_spawn(self):
        first = self.c._new_agent('First', self.root, files=['first.py'])
        second = self.c._new_agent('Second', self.root, files=['second.py'])
        await self.write(first, 'first.py')
        for agent, path in ((first, 'second.py'), (second, 'first.py'), (self.root, 'first.py'), (first, 'extra.py')):
            with self.assertRaises(PolicyDenied): await self.write(agent, path, 'bad')
        with self.assertRaises(PolicyDenied):
            await self.c.dispatch(second, 'call_tool', {'name': 'edit_file', 'arguments': {'path': 'first.py', 'old': '1', 'new': '2'}})
        self.assertEqual(self.files.read('first.py'), 'value = 1\n')
        before = len(self.c.agents)
        with self.assertRaises(PolicyDenied): self.c._new_agent('Overlap', self.root, files=['fresh.py', 'first.py'])
        self.assertEqual(len(self.c.agents), before)
        self.assertNotIn('fresh.py', self.c.file_ownership.state()['owners'])
        self.assertEqual(self.c.ledger.tool_calls, 1, 'Denied writes never invoke a tool')

    async def test_alias_prefix_traversal_and_peer_self_expansion_denied(self):
        worker = self.c._new_agent('First', self.root, files=['first.py'])
        for paths in (['FIRST.py'], ['first.py/child'], ['../escape.py'], ['dir//file.py'], ['x', 'X']):
            with self.assertRaises((PolicyDenied, ValueError)):
                self.c.file_ownership.assign(self.root, self.root.id, paths)
        with self.assertRaises(PolicyDenied): self.c.file_ownership.assign(worker, worker.id, ['extra.py'])
        with self.assertRaises(PolicyDenied): self.c.file_ownership.assign(worker, self.root.id, ['first.py'])
        reader = self.c._new_agent('Read only', self.root, files=[])
        with self.assertRaises(PolicyDenied): await self.write(reader, 'extra.py')
        with self.assertRaises(PolicyDenied): self.c._new_agent('Read tool only', self.root, tools=['read_file'], files=['extra.py'])

    async def test_handoff_returns_files_and_records_actual_hashes_and_own_artifacts(self):
        worker = self.c._new_agent('First', self.root, files=['first.py', 'missing.py'])
        written = await self.write(worker, 'first.py')
        unrelated = self.c._publish(self.root, 'note', 'Unrelated', {})
        for artifacts in ([], [unrelated['id']]):
            with self.assertRaises(PolicyDenied): await self.c._complete(worker, 'Done', artifacts)
        own = self.c._publish(worker, 'handoff', 'Module', {'interface': 'value', 'tests': 'not executed'})
        await self.c._complete(worker, 'Ready to integrate', [own['id']])
        self.assertEqual(self.c.file_ownership.state()['owners']['first.py'], self.root.id)
        handoff = self.c.file_ownership.context(self.root)['handoffs'][0]
        self.assertEqual(handoff['files'], {'first.py': written['sha256'], 'missing.py': None})
        self.assertEqual(self.c.mailboxes[self.root.id][0]['type'], 'HANDOFF')
        self.assertEqual(self.c.mailboxes[self.root.id][0]['artifact_refs'], [own['id']])
        await self.write(self.root, 'first.py', 'value = 2\n')
        with self.assertRaises(PolicyDenied): await self.write(worker, 'first.py')
        self.assertTrue(self.store.verify_integrity())

    async def test_stopped_child_takeover_and_ownership_survives_reconstruction(self):
        worker = self.c._new_agent('First', self.root, files=['first.py'])
        with self.assertRaises(PolicyDenied): self.c.file_ownership.assign(self.root, self.root.id, ['first.py'])
        await self.c._cancel(self.root, worker.id, 'Take over')
        self.c.file_ownership.assign(self.root, self.root.id, ['first.py'])
        await self.write(self.root, 'first.py')
        # Restored controllers use the same audited Store, not a transient lock table.
        reconstructed = Controller(self.c.task, IdleProvider(), self.store, Registry(self.files.tools()))
        reconstructed.id, reconstructed.root_id = self.c.id, self.root.id
        reconstructed.agents = self.c.agents
        restored = FileOwnership(reconstructed, self.files)
        self.assertEqual(restored.state(), self.c.file_ownership.state())
        with self.assertRaises(PolicyDenied): restored.before_write(worker, 'write_file', {'path': 'first.py'})

    async def test_nested_delegation_and_verifier_isolation(self):
        worker = self.c._new_agent('First', self.root, files=['first.py'])
        child = self.c._new_agent('Nested', worker, files=['first.py'])
        with self.assertRaises(PolicyDenied): self.c._new_agent('Scope escape', worker, files=['other.py'])
        own = self.c._publish(worker, 'handoff', 'Module', {})
        with self.assertRaises(PolicyDenied): await self.c._complete(worker, 'Done', [own['id']])
        with self.assertRaises(PolicyDenied): self.c.file_ownership.assign(self.root, self.root.id, ['first.py'])
        reviewer = self.c._new_agent('Review', self.root, role='verifier')
        with self.assertRaises(PolicyDenied): self.c.file_ownership.assign(self.root, reviewer.id, ['other.py'])
        with self.assertRaises(PolicyDenied): self.c.file_ownership.assign(reviewer, reviewer.id, ['other.py'])
        with self.assertRaises(PolicyDenied): self.c.file_ownership.before_write(reviewer, 'write_file', {'path': 'other.py'})
        self.assertEqual(self.c.file_ownership.context(reviewer), {'read_only': True})
        await self.c._cancel(self.root, worker.id, 'Take over branch')
        self.c.file_ownership.assign(self.root, self.root.id, ['first.py'])
        await self.write(self.root, 'first.py')

    async def test_unscoped_workers_first_write_claim_and_fixed_config_validation(self):
        worker = self.c._new_agent('Unscoped', self.root)
        await self.write(worker, 'new.py')
        with self.assertRaises(PolicyDenied): await self.write(self.root, 'NEW.py')
        await self.write(self.root, 'integration.py')
        self.c.task = replace(self.c.task, fixed_subtasks=('one', 'two'))
        for assignments in ([['x']], [['x'], ['X']], [['x'], ['x/child']]):
            self.c.task.context['fixed_file_assignments'] = assignments
            with self.assertRaises((PolicyDenied, ValueError)): FileOwnership(self.c, self.files)
