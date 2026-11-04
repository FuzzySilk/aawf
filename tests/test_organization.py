import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aawf import Budget, Controller, Features, Organization, Task
from aawf.benchmarks import ScriptedProvider, builtin_cases
from aawf.cli import main
from aawf.continuation import load_checkpoint, restore_controller, task_from_dict
from aawf.evaluation import make_task, score
from aawf.gui import validate_request
from aawf.organization import describe, legacy_organization
from aawf.report import report_markdown
from aawf.store import Store
from aawf.tools import Registry
from aawf.validation import contract_hash
from tests.test_continuation import SequenceProvider


class OrganizationContractTests(unittest.TestCase):
    def test_strict_json_schema_and_versions(self):
        encoded = asdict(Organization())
        self.assertEqual(Organization.from_dict(json.loads(json.dumps(encoded))), Organization())
        for bad in [None, [], {}, {**encoded, 'model': 'anything'},
                    {**encoded, 'version': True}, {**encoded, 'version': 2},
                    {**encoded, 'strategy': []}, {**encoded, 'workers': False},
                    {**encoded, 'max_active_solvers': True}, {**encoded, 'max_active_solvers': 0},
                    {**encoded, 'max_active_solvers': 1.5}, {**encoded, 'verification': 'skip'}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                Organization.from_dict(bad)

    def test_population_and_strategy_invariants(self):
        for changes in [{'population': 'single'}, {'strategy': 'direct'},
                        {'population': 'fixed'}, {'population': 'fixed', 'workers': 0},
                        {'workers': 2}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                Organization(**changes)
        # Explicitly represent planned strategies without pretending they execute.
        for strategy in ('independent_attempts', 'collaborative_exploration'):
            config = Organization(strategy=strategy, population='fixed', workers=3,
                                  max_active_solvers=2, communication='direct_peer')
            self.assertFalse(describe(config)['runtime_dimensions_supported'])
            self.assertEqual(len(config.runtime_limitations()), 3)

    def test_unsupported_settings_cannot_start_or_silently_fall_back(self):
        for changes in [{'strategy': 'independent_attempts'}, {'strategy': 'collaborative_exploration'},
                        {'max_active_solvers': 2}, {'communication': 'direct_peer'},
                        {'communication': 'coordinator_mediated'}, {'communication': 'isolated'}]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'cannot execute'):
                Task('Work', organization=Organization(**changes))

    def test_conflicts_and_infeasible_explicit_population(self):
        fixed = dict(features=Features(mode='fixed'), fixed_subtasks=('A', 'B'))
        for config in [Organization(), Organization(population='fixed', workers=1),
                       Organization(population='fixed', workers=2, verification='optional')]:
            with self.subTest(config=config), self.assertRaisesRegex(ValueError, 'conflicts'):
                Task('Work', organization=config, **fixed)
        config = Organization(population='fixed', workers=2)
        for budget in (Budget(max_agents=3), Budget(max_agent_depth=0)):
            with self.subTest(budget=budget), self.assertRaisesRegex(ValueError, 'Organization'):
                Task('Work', organization=config, budget=budget, **fixed)
        self.assertEqual(Task('Work', organization=config, budget=Budget(max_agents=4), **fixed).organization, config)

    def test_optional_and_disabled_verification_remain_distinct(self):
        optional = Task('Work', require_verification=False, organization=Organization(verification='optional'))
        disabled = Task('Work', require_verification=False, features=Features(verification=False),
                        organization=Organization(verification='disabled'))
        self.assertTrue(optional.features.verification)
        self.assertFalse(disabled.features.verification)
        with self.assertRaisesRegex(ValueError, 'conflicts'):
            replace(optional, organization=Organization(verification='disabled'))

    def test_legacy_serialization_does_not_backfill_or_relabel_history(self):
        task = Task('Keep contract', acceptance_criteria=('Exact requirement',))
        encoded = asdict(task)
        encoded.pop('organization')
        restored = task_from_dict(encoded)
        self.assertIsNone(restored.organization)
        self.assertEqual(contract_hash(task), contract_hash(restored))
        explicit = replace(task, organization=legacy_organization(task))
        self.assertEqual(task_from_dict(asdict(explicit)), explicit)
        self.assertEqual(contract_hash(task), contract_hash(explicit))

    def test_dashboard_request_supports_legacy_equivalent_contract(self):
        config = Organization(population='fixed', workers=2)
        request = {'request_id': 'organization-case', 'objective': 'Work',
                   'fixed_subtasks': ['A', 'B'], 'organization': asdict(config)}
        task = validate_request(request)[2]
        self.assertEqual(task.features.mode, 'fixed')
        self.assertEqual(task.organization, config)
        self.assertTrue(task.require_verification)
        for changes in [{'mode': 'adaptive'}, {'organization': asdict(replace(config, workers=3))},
                        {'organization': asdict(replace(config, communication='direct_peer'))},
                        {'kind': 'demo'}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_request({**request, **changes})

    def test_cli_inspection_needs_no_provider_and_reports_unsupported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'organization.json'
            for config, expected in [(Organization(), 0), (Organization(communication='direct_peer'), 1)]:
                path.write_text(json.dumps(asdict(config)), encoding='utf-8')
                stream = io.StringIO()
                with patch('aawf.cli.provider_factory', side_effect=AssertionError('No provider allowed')):
                    with contextlib.redirect_stdout(stream):
                        self.assertEqual(main(['organization-check', str(path)]), expected)
                output = json.loads(stream.getvalue())
                self.assertIs(output['runtime_dimensions_supported'], expected == 0)
                self.assertIn('lifetime budgets', output['note'])

    def test_readable_report_labels_only_explicit_configuration(self):
        task = Task('Work', organization=Organization())
        report = report_markdown({'events': [{'event_type': 'TASK_STARTED', 'payload': asdict(task)}]})
        self.assertIn('## Team configuration', report)
        self.assertIn('does not imply swarm topology enforcement', report)
        old = asdict(task); old.pop('organization')
        report = report_markdown({'events': [{'event_type': 'TASK_STARTED', 'payload': old}]})
        self.assertNotIn('## Team configuration', report)


class OrganizationExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_contract_matches_legacy_results_in_each_mode(self):
        case = builtin_cases()[0]
        with tempfile.TemporaryDirectory() as directory:
            for mode in ('single', 'fixed', 'adaptive'):
                legacy = make_task(case, Features(mode=mode, verification=mode != 'single'))
                outcomes = []
                for explicit in (False, True):
                    task = replace(legacy, organization=legacy_organization(legacy)) if explicit else legacy
                    store = Store(Path(directory) / f'{mode}-{explicit}.sqlite')
                    try:
                        controller = Controller(task, ScriptedProvider(), store, Registry(case.tools()))
                        result = await controller.run()
                        outcomes.append((result.status, result.verified, result.agents_used, score(result, case.expected)))
                        self.assertEqual(result.status, 'completed')
                        self.assertTrue(store.verify_integrity())
                        if mode != 'single':
                            workers = [a for a in controller.agents.values() if a.role == 'worker']
                            if len(workers) >= 2:
                                self.assertIs(controller._peer_allowed(*workers[:2]), mode != 'fixed')
                    finally:
                        store.close()
                self.assertEqual(outcomes[0], outcomes[1])

    async def test_explicit_configuration_survives_pause_and_cannot_change(self):
        task = Task('Continue once', budget=Budget(max_steps_per_agent=1),
                    features=Features(mode='single', verification=False), require_verification=False,
                    organization=Organization(strategy='direct', population='single', workers=0, verification='disabled'))
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / 'trace.sqlite')
            try:
                c = Controller(task, SequenceProvider([('wait', {})]), store)
                result = await c.run()
                self.assertEqual(result.status, 'paused')
                state = load_checkpoint(store, c.id)
                budget = replace(task.budget, max_steps_per_agent=3)
                resumed = Controller(task_from_dict(state['task']),
                                     SequenceProvider([('wait', {}), ('report_blocker', {'reason': 'Need input'})]), store)
                restore_controller(resumed, state, budget)
                self.assertEqual(resumed.task.organization, task.organization)
                self.assertEqual(resumed.id, c.id)
                self.assertEqual(resumed.ledger.totals(c.root_id), c.ledger.totals(c.root_id))
                # No silent migration from explicit to omitted, or old to explicit.
                for saved, requested in [(state, replace(task, organization=None)),
                                         ({**state, 'task': {**state['task'], 'organization': None}}, task)]:
                    with self.assertRaisesRegex(ValueError, 'same saved organization'):
                        restore_controller(SimpleNamespace(task=requested), saved, budget)
                continued = await resumed.run()
                self.assertEqual(continued.status, 'blocked')
                self.assertEqual(len(resumed.provider.contexts), 1)
                self.assertEqual(resumed.task.organization, task.organization)
                self.assertAlmostEqual(continued.cost['external_cost'], result.cost['external_cost'] + .004)
                self.assertTrue(store.verify_integrity())
            finally:
                store.close()
