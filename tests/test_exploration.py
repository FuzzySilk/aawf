import asyncio
import copy
import json
import tempfile
import time
import unittest
from dataclasses import asdict, replace
from pathlib import Path

from aawf import Controller, Decision, Features, Organization, OrganizationV3, OrganizationV4, Task, Usage
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.gui import validate_request
from aawf.report import report_markdown
from aawf.sandbox import enable_program_workflow, source_snapshot
from aawf.store import Store
from aawf.tools import FileWorkspace, PolicyDenied, Registry, Tool
from tests.test_runtime import IdleProvider
from tests.validation_fixtures import inspection_checks


def task(policy='direct_peer', **options):
    config = OrganizationV4(communication=policy, max_active_solvers=1,
                           strategy='independent_attempts' if policy == 'isolated' else 'collaborative_exploration')
    return Task('Find twice seven, comparing candidate answers.', features=Features(mode='fixed'),
                organization=config, **options)


class ExplorationProvider(IdleProvider):
    """Deterministic plumbing control; deliberately includes a wrong alternative."""
    def __init__(self, stop=False):
        self.stop = stop
        self.contexts = []

    async def next(self, context, limit):
        self.contexts.append(copy.deepcopy(context))
        role, step = context['agent']['role'], context['agent']['step']
        last = context['last_result']
        if role == 'worker':
            if step == 0:
                index = context['exploration']['assignment']['approach_index']
                action, args = 'publish_artifact', {'type': 'attempt', 'title': 'Candidate ' + str(index),
                    'content': {'value': 14 if index == 0 else 15, 'method': context['exploration']['assignment']['approach']}}
            else:
                action, args = 'complete_agent', {'summary': 'Candidate submitted', 'artifacts': [last['id']]}
        elif role == 'verifier':
            if step == 0:
                assert context['snapshot']['artifact']['content']['value'] == 14
                assert context['messages'] == [] and context['agents'] == []
                action, args = 'publish_artifact', {'type': 'review', 'title': 'Independent arithmetic',
                    'content': 'Adding seven twice gives fourteen; fifteen is rejected.'}
            else:
                refs = [last['id']]
                action, args = 'verification_report', {'verdict': 'passed', 'findings': ['14 is correct'],
                    'evidence': refs, 'criterion_checks': inspection_checks(context['validation_requirements'], refs)}
        elif any(a['role'] == 'worker' and a['status'] != 'completed' for a in context['agents']):
            action, args = 'wait', {}
        elif self.stop:
            action, args = 'report_blocker', {'reason': 'Scripted continuation boundary after worker submissions'}
        else:
            candidate = next((a for a in context['artifact_index'] if a['type'] == 'answer'), None)
            if candidate:
                status = next(r['status'] for r in context['verification_status'] if r['artifact_id'] == candidate['id'])
                if status == 'unreviewed':
                    action, args = 'request_verification', {'artifact_id': candidate['id']}
                elif status == 'passed':
                    action, args = 'complete_agent', {'summary': 'Compared both attempts; selected 14 and rejected 15', 'artifacts': [candidate['id']]}
                else:
                    action, args = 'wait', {}
            elif isinstance(last, dict) and 'artifacts' in last and len(last['artifacts']) == 2:
                attempts = last['artifacts']
                action, args = 'publish_artifact', {'type': 'answer', 'title': 'Compared answer',
                    'content': {'value': min(a['content']['value'] for a in attempts), 'rejected': 15,
                                'reason': 'Seven plus seven is fourteen, not fifteen'},
                    'evidence': [a['id'] for a in attempts]}
            else:
                action, args = 'read_workspace', {'artifact_types': ['attempt']}
        return Decision(action, args, Usage(1, 1, .001))


class ExplorationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / 'trace.sqlite')
        self.controllers = []

    async def asyncTearDown(self):
        for c in self.controllers:
            for runner in c.runners.values(): runner.cancel()
            await asyncio.gather(*c.runners.values(), return_exceptions=True)
        self.store.close()
        self.tmp.cleanup()

    def controller(self, t=None, provider=None, tools=None):
        c = Controller(t or task(), provider or IdleProvider(), self.store, tools)
        c.started = time.monotonic()
        self.controllers.append(c)
        return c

    async def actors(self, t=None, workspace=None):
        c = self.controller(t, tools=Registry(workspace.tools()) if workspace else None)
        if workspace: enable_program_workflow(c, workspace)
        root = c._new_agent(c.task.objective, role='lead'); c.root_id = root.id
        workers = [c._new_agent(c.task.objective, root, snapshot={'exploration': c.exploration.assignment(i)},
                    files=c.task.context['fixed_file_assignments'][i] if workspace else None) for i in range(2)]
        for runner in c.runners.values(): runner.cancel()
        await asyncio.gather(*c.runners.values(), return_exceptions=True)
        for a in c.agents.values(): a.status = 'running'; a.turns_used = 1
        return c, root, *workers

    async def test_strict_schema_roundtrip_and_immutable_approaches(self):
        original = ['Build a solution', 'Find counterexamples']
        config = OrganizationV4(approaches=original)
        original[0] = 'changed externally'
        self.assertEqual(config.approaches[0], 'Build a solution')
        encoded = json.loads(json.dumps(asdict(config)))
        self.assertEqual(Organization.from_dict(encoded), config)
        t = replace(task(), organization=config)
        self.assertEqual(task_from_dict(json.loads(json.dumps(asdict(t)))).organization, config)
        for values in ({'approaches': ['A']}, {'approaches': [' Same ', 'same']}, {'approaches': ['A', 1]},
                       {'approaches': 'AB'}, {'approaches': ['A', ' ' * 5]}, {'approaches': ['A', 'B' * 4001]},
                       {'strategy': 'decomposition'}, {'population': 'adaptive', 'workers': None},
                       {'workers': 1, 'worker_slots': 1}, {'strategy': 'independent_attempts'}, {'communication': 'isolated'}):
            with self.subTest(values=values), self.assertRaises(ValueError): OrganizationV4(**values)
        with self.assertRaises(ValueError): Organization.from_dict({**encoded, 'unknown': 1})
        self.assertTrue(OrganizationV3(strategy='collaborative_exploration').runtime_limitations())

    async def test_admission_rejects_conflicting_assignments_and_capacities(self):
        for changes in ({'fixed_subtasks': ('A', 'B')}, {'features': Features(mode='adaptive')},
                        {'context': {'fixed_file_assignments': [[]]}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError): replace(task(), **changes)
        with self.assertRaises(ValueError): replace(task(), budget=replace(task().budget, max_agents=4))
        with self.assertRaisesRegex(ValueError, 'artifact-only'):
            self.controller(task('isolated'), tools=Registry([Tool('read', 'shared', lambda: 'secret')]))
        with self.assertRaisesRegex(ValueError, 'artifact-only'):
            replace(task('isolated'), context={'web_research': {'enabled': True}})

    async def test_gui_accepts_collaborative_approaches_and_keeps_restricted_modes_out(self):
        request = {'request_id': 'exploration-test', 'objective': 'Investigate', 'organization': asdict(task().organization)}
        t = validate_request(request)[2]
        self.assertEqual(t.fixed_subtasks, ())
        self.assertEqual(t.organization.workers, 2)
        for policy in ('isolated', 'coordinator_mediated'):
            with self.assertRaisesRegex(ValueError, 'artifact-only'):
                validate_request({**request, 'organization': asdict(task(policy).organization)})
        t = validate_request({**request, 'python_sandbox': True, 'fixed_file_assignments': [['a.py'], ['b.py']]})[2]
        self.assertEqual(t.context['fixed_file_assignments'], [['a.py'], ['b.py']])
        with self.assertRaises(ValueError): validate_request({**request, 'fixed_subtasks': ['A', 'B']})

    async def test_full_objective_attempts_synthesis_and_independent_review_in_all_policies(self):
        for policy in ('direct_peer', 'coordinator_mediated', 'isolated'):
            with self.subTest(policy=policy):
                provider = ExplorationProvider()
                c = self.controller(task(policy), provider)
                result = await asyncio.wait_for(c.run(), 5)
                self.assertEqual(result.status, 'completed', result.answer_or_artifact)
                self.assertTrue(result.verified)
                final = result.answer_or_artifact['artifacts'][0]
                self.assertEqual(final['content']['value'], 14)
                self.assertEqual(len(final['evidence']), 2)
                workers = [a for a in c.agents.values() if a.role == 'worker']
                self.assertEqual([a.objective for a in workers], [c.task.objective] * 2)
                self.assertEqual({a.snapshot['exploration']['approach_index'] for a in workers}, {0, 1})
                self.assertEqual(len(c.exploration.attempts()), 2)
                events = self.store.events(c.id)
                self.assertFalse(any(e['event_type'] in ('SPAWN_DECISION', 'DUPLICATE_PREVENTED') for e in events))
                self.assertTrue(all(e['payload']['active'] == 1 for e in events if e['event_type'] == 'SOLVER_SLOT_ACQUIRED'))
                if policy == 'isolated':
                    self.assertFalse(self.store.records(c.id, 'message'))
                    for ctx in provider.contexts:
                        if ctx['agent']['role'] == 'worker':
                            self.assertTrue(all(a['author'] == ctx['agent']['id'] for a in ctx['artifact_index']))
                report = report_markdown({'events': events, 'agents': self.store.records(c.id, 'agent')})
                self.assertIn('Same-problem exploration', report)
                self.assertEqual(report.count('submitted:'), 2)
                self.assertTrue(self.store.verify_integrity())

    async def test_worker_submission_and_final_coverage_cannot_be_skipped(self):
        c, root, a, b = await self.actors()
        first = c._publish(a, 'attempt', 'A', 14)
        second = c._publish(b, 'attempt', 'B', 15)
        for refs in ([], [second['id']]):
            with self.assertRaises(PolicyDenied): await c._complete(a, 'Done', refs)
        with self.assertRaises(PolicyDenied): await c._complete(a, 'Done', [first['id']], ['Still blocked'])
        await c._complete(a, 'Done', [first['id']])
        incomplete = c._publish(root, 'answer', 'Incomplete', 14, evidence=[first['id']])
        with self.assertRaisesRegex(PolicyDenied, 'population incomplete'):
            c._completion_preflight(root, [incomplete['id']], [])
        await c._complete(b, 'Done', [second['id']])
        with self.assertRaisesRegex(PolicyDenied, 'every submitted'):
            c._completion_preflight(root, [incomplete['id']], [])
        combined = c._publish(root, 'comparison', 'Both', '14 wins', evidence=[first['id'], second['id']])
        final = c._publish(root, 'answer', 'Final', 14, evidence=[combined['id']])
        c.exploration.check_completion(root, [final['id']], [])  # Transitive provenance is accepted.
        with self.assertRaises(PolicyDenied): c._completion_preflight(root, [final['id']], [])  # Review still required.
        self.assertIsNone(c.final)

    async def test_peer_routes_and_no_model_spawn_override(self):
        for policy in ('direct_peer', 'coordinator_mediated', 'isolated'):
            c, root, a, b = await self.actors(task(policy))
            if policy == 'direct_peer':
                c._message(a, b.id, 'Challenge the shared objective')
            else:
                with self.assertRaises(PolicyDenied): c._message(a, b.id, 'Hidden answer')
            with self.assertRaisesRegex(PolicyDenied, 'Spawning is unavailable'):
                c._spawn(root, c.task.objective, {}, duplication_mode='independent_validation')
            await c._cancel(root, b.id, 'Stop a branch')
            with self.assertRaisesRegex(PolicyDenied, 'population incomplete'): c.admission.completion_check()

    async def test_program_file_assignments_remain_disjoint_for_same_objective_workers(self):
        files = FileWorkspace(Path(self.tmp.name) / 'files')
        t = task(context={'fixed_file_assignments': [['a.py'], ['b.py']]})
        c, root, a, b = await self.actors(t, files)
        await c._tool(a, 'write_file', {'path': 'a.py', 'content': 'value = 14\n'})
        with self.assertRaises(PolicyDenied): await c._tool(b, 'write_file', {'path': 'a.py', 'content': 'value = 15\n'})
        with self.assertRaises(PolicyDenied): c.file_ownership.assign(b, b.id, ['a.py'])
        own = c._publish(a, 'attempt', 'A', 'Proposed implementation')
        await c._complete(a, 'Hand off', [own['id']])
        self.assertEqual(c.file_ownership.state()['owners']['a.py'], root.id)
        self.assertEqual(files.read('a.py'), 'value = 14\n')

    async def test_typed_publication_keeps_attempt_provenance_without_claiming_inspection(self):
        c, root, a, b = await self.actors()
        refs = []
        for worker in (a, b):
            artifact = c._publish(worker, 'attempt', 'Candidate', {'value': 14})
            refs.append(artifact['id'])
            await c._complete(worker, 'Done', [artifact['id']])
        for kind in ('program', 'research_answer'):
            content = {'value': 14}
            if kind == 'research_answer':
                from aawf.research import configure_research
                c.task.context['web_research'] = {'enabled': True}
                configure_research(c.task.context, ['What is twice seven?'])
                content = {'answers': [{'question_id': 'research_1', 'status': 'unresolved', 'claims': [],
                                       'limitations': 'No sources fetched in this offline publication control'}]}
            published = c._publish(root, kind, 'Synthesis', content)
            self.assertEqual(published['evidence'], refs)
            self.assertEqual(published['exploration_inputs'], refs)
            c.exploration.check_completion(root, [published['id']], [])
        self.assertNotIn('exploration_inputs', c._publish(a, 'note', 'Worker note', 'text'))
        self.assertIsNone(c.final)
        self.assertFalse(self.store.records(c.id, 'verification'))

    async def test_host_assembled_program_attaches_attempts_and_reuses_exact_candidate(self):
        files = FileWorkspace(Path(self.tmp.name) / 'program')
        for path, content in {'app.py': 'value = 14\n', 'test_app.py': '# fixture test\n', 'README.md': 'Run app.py'}.items():
            files.write(path, content)
        c, root, a, b = await self.actors(task(context={'fixed_file_assignments': [[], []]}), files)
        refs = []
        for worker in (a, b):
            result = c._publish(worker, 'attempt', 'Approach finding', 'Candidate analysis')
            refs.append(result['id'])
            await c._complete(worker, 'Done', [result['id']])
        with self.assertRaises(PolicyDenied): c.program_delivery.publish(root, 'Program', 'Compared approaches')
        # Synthetic host event tests metadata integration; this is not a Docker execution claim.
        c.emit('TOOL_COMPLETED', {'tool': 'run_tests', 'result': {'success': True,
            'snapshot_sha256': source_snapshot(files.root)[2],
            'test_selection': {'start_directory': '.', 'pattern': 'test*.py'}}}, root)
        first = c.program_delivery.publish(root, 'Program', 'Compared approaches')
        again = c.program_delivery.publish(root, 'Program', 'Compared approaches')
        self.assertEqual(first['exploration_inputs'], refs)
        self.assertEqual(again['id'], first['id'])
        self.assertTrue(again['reused'])
        with self.assertRaises(PolicyDenied): await c.program_delivery.complete(root, first['id'], 'Done')
        self.assertIsNone(c.final, 'Independent verification cannot be skipped by typed publication')

    async def test_budget_pause_continues_saved_attempts_with_total_usage(self):
        class PauseBeforeSynthesis(ExplorationProvider):
            def estimate(self, context, limit):
                if (context['agent']['role'] == 'lead' and context['agents']
                        and all(a['status'] == 'completed' for a in context['agents'] if a['role'] == 'worker')):
                    return Usage(1_000_000, 0, .001)
                return super().estimate(context, limit)
        c = self.controller(provider=PauseBeforeSynthesis())
        result = await c.run()
        self.assertEqual(result.status, 'paused')
        self.assertEqual(len(c.exploration.attempts()), 2)
        state = load_checkpoint(self.store, c.id)
        provider = ExplorationProvider()
        resumed = self.controller(task_from_dict(state['task']), provider)
        restore_controller(resumed, state, replace(c.task.budget, max_tokens=2_000_000))
        final = await resumed.run()
        self.assertEqual(final.status, 'completed')
        self.assertEqual(len(resumed.exploration.attempts()), 2)
        self.assertFalse(any(ctx['agent']['role'] == 'worker' for ctx in provider.contexts))
        self.assertGreater(final.cost['total_tokens'], result.cost['total_tokens'])

    async def test_continuation_preserves_attempts_costs_and_assignments_without_rerunning_workers(self):
        c = self.controller(provider=ExplorationProvider(stop=True))
        first = await c.run()
        self.assertEqual(first.status, 'blocked')
        state = load_checkpoint(self.store, c.id)
        saved_ids = set(c.agents)
        before = len(c.exploration.attempts())
        provider = ExplorationProvider()
        resumed = self.controller(task_from_dict(state['task']), provider)
        restore_controller(resumed, state, c.task.budget)
        second = await resumed.run()
        self.assertEqual(second.status, 'completed')
        self.assertTrue(saved_ids.issubset(resumed.agents))
        self.assertEqual(len(resumed.exploration.attempts()), before)
        self.assertFalse(any(ctx['agent']['role'] == 'worker' for ctx in provider.contexts))
        self.assertGreater(second.cost['external_cost'], first.cost['external_cost'])
        self.assertAlmostEqual(second.cost['external_cost'], .001 * sum(e['event_type'] == 'MODEL_COMPLETED' for e in self.store.events(c.id)))
        self.assertTrue(self.store.verify_integrity())

    async def test_continuation_rejects_changed_strategy_and_corrupt_assignment(self):
        c = self.controller(provider=ExplorationProvider(stop=True))
        await c.run()
        state = load_checkpoint(self.store, c.id)
        changed = replace(c.task, organization=replace(c.task.organization, approaches=('Different', 'Other')))
        with self.assertRaisesRegex(ValueError, 'same saved organization'):
            restore_controller(self.controller(changed), state, c.task.budget)
        for mutate in ('index', 'objective', 'missing'):
            bad = copy.deepcopy(state)
            workers = [a for a in bad['agents'] if a['role'] == 'worker']
            if mutate == 'index': workers[1]['snapshot']['exploration'] = workers[0]['snapshot']['exploration']
            elif mutate == 'objective': workers[0]['objective'] = 'A different problem'
            else: bad['agents'].remove(workers[0])
            with self.subTest(mutate=mutate), self.assertRaisesRegex(ValueError, 'exploration'):
                restore_controller(self.controller(c.task), bad, c.task.budget)

    async def test_ordinary_adaptive_duplicate_prevention_is_unchanged(self):
        c = self.controller(Task('Decompose', organization=OrganizationV3()))
        root = c._new_agent('Lead', role='lead'); c.root_id = root.id
        metadata = {k: 'declared' for k in ('reason_for_spawn', 'success_condition', 'dependency', 'existing_agent_overlap')}
        metadata.update(independence=1, expected_information_gain=1, task_size=1, uncertainty=1, coordination_cost=0, execution_cost=0)
        first = c._spawn(root, 'Ordinary subtask', metadata)
        again = c._spawn(root, 'Ordinary subtask', metadata)
        self.assertEqual(again['agent_ids'], [first['agent_id']])
        self.assertTrue(again['reused'])
        self.assertEqual(len(c.agents), 2)
