import contextlib
import io
import json
import tempfile
import time
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from aawf import Controller
from aawf.cli import main
from aawf.gui import ACTIVE, Dashboard, RunSettingsError, validate_request
from aawf.presets import expand_request
from aawf.tools import Registry, Tool
from tests.test_exploration import ExplorationProvider
from tests.test_gui import SETTINGS


def offline_provider():
    return ExplorationProvider()


def request(preset=None, **changes):
    return {'request_id': 'preset-test-request', 'objective': 'Find twice seven, comparing candidate answers.',
            **({'preset': preset} if preset else {}), **changes}


class PresetTests(unittest.TestCase):
    def test_flexible_cli_and_dashboard_resolve_all_policy_combinations(self):
        for delegation in ('disabled', 'adaptive', 'fixed'):
            for review in ('disabled', 'optional', 'required'):
                with self.subTest(delegation=delegation, review=review):
                    assignments = ['Investigate'] if delegation == 'fixed' else []
                    task = validate_request(request('flexible', team={'review': review, 'delegation': delegation},
                                                    fixed_subtasks=assignments))[2]
                    stream = io.StringIO()
                    with contextlib.redirect_stdout(stream):
                        args = ['--worker', 'Investigate'] if assignments else []
                        code = main(['run', 'Work', '--preset', 'flexible', '--delegation', delegation,
                                     '--review-policy', review, '--preview', *args])
                    self.assertEqual(code, 0)
                    preview = json.loads(stream.getvalue())['task']
                    self.assertEqual(preview['organization'], asdict(task.organization))
                    self.assertEqual(task.require_verification, review == 'required')
                    self.assertEqual(task.features.verification, review != 'disabled')
                    self.assertEqual(task.organization.worker_slots == 0, delegation == 'disabled')
        with self.assertRaises(ValueError):
            validate_request(request('flexible', python_sandbox=True,
                team={'delegation': 'fixed', 'communication': 'isolated'}, fixed_subtasks=['A']))

    def test_legacy_defaults_and_explicit_solo_are_distinct(self):
        old = validate_request(request())[2]
        self.assertIsNone(old.organization)
        self.assertEqual(old.features.mode, 'adaptive')
        solo = validate_request(request('solo'))[2]
        self.assertEqual(solo.features.mode, 'single')
        self.assertFalse(solo.require_verification)
        self.assertFalse(solo.features.verification)
        self.assertEqual(solo.organization.verifier_slots, 0)
        self.assertEqual(solo.budget, old.budget, 'A preset must not enlarge or shrink the authorized budget')

    def test_coordinated_and_swarm_resolve_to_existing_versioned_contracts(self):
        coordinated = validate_request(request('coordinated_team', fixed_subtasks=['Parse', 'Report']))[2]
        swarm = validate_request(request('collaborative_swarm'))[2]
        self.assertEqual(coordinated.organization.version, 2)
        self.assertEqual(coordinated.organization.communication, 'legacy')
        self.assertEqual(swarm.organization.version, 4)
        self.assertEqual(swarm.fixed_subtasks, ())
        self.assertTrue(coordinated.require_verification and swarm.require_verification)
        self.assertEqual(swarm.organization.worker_slots, 2)
        self.assertEqual(swarm.organization.verifier_slots, 2)

    def test_controlled_profiles_enforce_strategy_and_channel_compatibility(self):
        for strategy, communication in [('independent_attempts', 'isolated'),
                                        ('collaborative_exploration', 'direct_peer'),
                                        ('collaborative_exploration', 'coordinator_mediated'),
                                        ('decomposition', 'isolated')]:
            with self.subTest(strategy=strategy, communication=communication):
                t = validate_request(request('controlled_experiment', artifact_only=True,
                    fixed_subtasks=['A', 'B'] if strategy == 'decomposition' else [],
                    team={'strategy': strategy, 'communication': communication}))[2]
                self.assertEqual(t.organization.strategy, strategy)
                self.assertEqual(t.organization.communication, communication)
        with self.assertRaises(ValueError):
            validate_request(request('controlled_experiment', artifact_only=True, team={'communication': 'direct_peer'}))

    def test_capacity_shortfall_is_actionable_and_never_changes_limits(self):
        raw = request('collaborative_swarm', team={'approaches': ['Build', 'Critique', 'Alternative']})
        with self.assertRaisesRegex(RunSettingsError, 'lifetime budget slots'):
            validate_request(raw)
        t = validate_request({**raw, 'budget': {'max_agents': 6, 'max_external_cost': .5}})[2]
        self.assertEqual(t.organization.workers, 3)
        self.assertEqual(t.budget.max_external_cost, .5)
        self.assertNotIn('organization', raw)

    def test_conflicting_and_inapplicable_settings_fail_instead_of_silent_override(self):
        cases = [request('solo', fixed_subtasks=['A']), request('solo', mode='adaptive'),
                 request('solo', team={'verifier_slots': 1}), request('solo', organization={}),
                 request('collaborative_swarm', fixed_subtasks=['A']),
                 request('collaborative_swarm', team={'max_active_solvers': None}),
                 request('collaborative_swarm', team={'approaches': ['Same', ' same ']}),
                 request('coordinated_team'), request('coordinated_team', team={'approaches': ['A', 'B']}),
                 request('unknown'), request(team={'verifier_slots': 2}), request(team=[]),
                 request('collaborative_swarm', kind='demo')]
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(ValueError): validate_request(raw)

    def test_artifact_only_rejects_all_shared_tool_inputs(self):
        for changes in ({'python_sandbox': True}, {'artifact_only': 1},
                        {'web_research': {'seed_urls': ['https://example.com/']}},
                        {'project_files': {'app.py': 'pass'}}, {'required_files': ['app.py']},
                        {'fixed_file_assignments': [[], []]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_request(request('controlled_experiment', **{'artifact_only': True, **changes}))
        with self.assertRaisesRegex(ValueError, 'artifact-only'):
            validate_request(request('controlled_experiment'))

    def test_cli_preview_is_keyless_does_not_create_files_and_matches_gui(self):
        for preset, extra, raw in [('solo', [], {}), ('coordinated_team', ['--worker', 'A', '--worker', 'B'], {'fixed_subtasks': ['A', 'B']}),
                                   ('collaborative_swarm', [], {}), ('controlled_experiment', ['--artifact-only'], {'artifact_only': True})]:
            with self.subTest(preset=preset), tempfile.TemporaryDirectory() as tmp:
                output = Path(tmp) / 'must-not-exist'
                stream = io.StringIO()
                with patch('aawf.cli.provider_factory', side_effect=AssertionError('No provider')), \
                     patch('aawf.cli.openai_settings', side_effect=AssertionError('No credentials')), \
                     patch('aawf.cli.sandbox_status', side_effect=AssertionError('No Docker')), contextlib.redirect_stdout(stream):
                    code = main(['run', 'Find twice seven', '--preset', preset, *extra, '--preview', '--output', str(output)])
                self.assertEqual(code, 0)
                parsed = json.loads(stream.getvalue())
                gui = validate_request(request(preset, **raw))[2]
                self.assertEqual(parsed['task']['organization'], json.loads(json.dumps(asdict(gui.organization))))
                self.assertFalse(output.exists())

    def test_cli_and_dashboard_parse_the_same_worker_briefs(self):
        assignment = ['Implement', 'Check']
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = main(['run', 'Export CSV', '--preset', 'coordinated_team', '--worker', assignment[0],
                         '--worker', assignment[1], '--python-sandbox', '--worker-brief', '2', 'Caller layout',
                         '--review-brief', '2', '--preview'])
        self.assertEqual(code, 0)
        raw = request('coordinated_team', fixed_subtasks=assignment, python_sandbox=True,
                      worker_briefs=[{'worker': 2, 'text': 'Caller layout', 'share_with_verifiers': True}])
        self.assertEqual(json.loads(stream.getvalue())['task']['worker_briefs'],
                         [asdict(b) for b in validate_request(raw)[2].worker_briefs])
        for briefs in ([{'worker': 3, 'text': 'other'}], [{'worker': True, 'text': 'x'}],
                       [{'worker': 2, 'text': '  '}], [raw['worker_briefs'][0]] * 2,
                       [{'worker': 1, 'text': 'x', 'share_with_verifiers': 'false'}]):
            with self.subTest(briefs=briefs), self.assertRaises(ValueError):
                validate_request({**raw, 'worker_briefs': briefs})

    def test_cli_invalid_preview_never_loads_provider(self):
        for args in (['--worker-brief','1','a'], ['--review-brief','2'],
                     ['--preset', 'controlled_experiment'], ['--single', '--preset', 'collaborative_swarm'],
                     ['--solver-limit', '2'], ['--preset', 'collaborative_swarm', '--max-agents', '3'],
                     ['--artifact-only', '--web-url', 'https://example.com/'],
                     ['--artifact-only', '--project-dir', '.']):
            with self.subTest(args=args), patch('aawf.cli.provider_factory', side_effect=AssertionError('No provider')), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertNotEqual(main(['run', 'Work', '--preview', *args]), 0)

    def test_cli_controlled_run_executes_with_no_tools_and_exports_report(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['run', 'Find twice seven', '--preset', 'controlled_experiment', '--artifact-only',
                '--provider', 'tests.test_presets:offline_provider', '--output', tmp]), 0)
            result = json.loads((Path(tmp) / 'result.json').read_text())
            self.assertEqual(result['status'], 'completed')
            self.assertTrue(result['verified'])
            report = (Path(tmp) / 'trace-report.md').read_text(encoding='utf-8')
            self.assertIn('Controlled Experiment', report)
            self.assertIn('artifacts only', report)


class PresetDashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.providers = []
        def factory(**settings):
            p = ExplorationProvider()
            self.providers.append(p)
            return p
        self.dashboard = Dashboard(Path(self.tmp.name), settings_loader=lambda: dict(SETTINGS), live_factory=factory)

    def tearDown(self):
        self.dashboard.close()
        self.tmp.cleanup()

    def wait(self, id_):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            snapshot = self.dashboard.snapshot(id_)
            if snapshot['state'] not in ACTIVE: return snapshot
            time.sleep(.02)
        self.fail('Run did not settle')

    def test_invalid_request_does_not_create_run_or_load_credentials(self):
        with patch.object(self.dashboard, 'load_settings', side_effect=AssertionError('No credentials')):
            with self.assertRaisesRegex(ValueError, 'artifact-only'):
                self.dashboard.start(request('controlled_experiment'))
        self.assertFalse(self.dashboard.runs)
        self.assertFalse(self.providers)

    def test_controlled_dashboard_run_has_no_tools_and_verifies_final_result(self):
        id_ = self.dashboard.start(request('controlled_experiment', artifact_only=True))
        snapshot = self.wait(id_)
        self.assertEqual(snapshot['state'], 'completed', snapshot['error'])
        self.assertTrue(snapshot['result']['verified'])
        self.assertTrue(snapshot['task_context']['artifact_only'])
        self.assertEqual(snapshot['task_context']['execution_preset']['name'], 'controlled_experiment')
        self.assertTrue(all(not ctx['tools'] for ctx in self.providers[0].contexts))
        self.assertEqual(snapshot['metrics']['tool_calls'], 0)

    def test_direct_peer_dashboard_retains_file_tools(self):
        id_ = self.dashboard.start(request('collaborative_swarm'))
        snapshot = self.wait(id_)
        self.assertEqual(snapshot['state'], 'completed', snapshot['error'])
        self.assertTrue(any(ctx['tools'] for ctx in self.providers[0].contexts))

    def test_flexible_dashboard_can_deliver_unreviewed_draft(self):
        from aawf import Decision, Usage
        from tests.test_runtime import IdleProvider
        class Draft(IdleProvider):
            async def next(self, ctx, limit):
                if ctx['agent']['step'] == 0:
                    return Decision('publish_artifact', {'type':'draft', 'title':'Note', 'content':'14'}, Usage(1,1,0))
                return Decision('complete_agent', {'summary':'Draft answer', 'artifacts':[ctx['last_result']['id']]}, Usage(1,1,0))
        self.dashboard.live_factory = lambda **kwargs: Draft()
        id_ = self.dashboard.start(request('flexible', artifact_only=True,
                                            team={'review':'optional', 'delegation':'disabled'}))
        result = self.wait(id_)['result']
        self.assertEqual(result['status'], 'completed')
        self.assertFalse(result['verified'])
        self.assertEqual(result['agents_used'], 1)
        self.assertEqual(result['verification_summary'], [])
        self.assertIn('Independent review is optional', self.dashboard.report(id_, markdown=True))

    def test_artifact_only_continuation_preserves_policy_and_completed_workers(self):
        first = ExplorationProvider(stop=True)
        self.dashboard.live_factory = lambda **kw: first
        id_ = self.dashboard.start(request('controlled_experiment', artifact_only=True))
        before = self.wait(id_)
        self.assertEqual(before['state'], 'blocked', before['error'])
        with self.assertRaises(ValueError):
            self.dashboard.resume(id_, {'request_id': 'invalid-tool-upgrade', 'python_sandbox': True})
        with self.assertRaises(ValueError):
            self.dashboard.resume(id_, {'request_id': 'invalid-profile-change', 'preset': 'solo'})
        final = ExplorationProvider()
        self.dashboard.live_factory = lambda **kw: final
        self.dashboard.resume(id_, {'request_id': 'continue-controlled-run'})
        after = self.wait(id_)
        self.assertEqual(after['state'], 'completed', after['error'])
        self.assertEqual(after['task_context']['execution_preset'], before['task_context']['execution_preset'])
        self.assertTrue(after['task_context']['artifact_only'])
        self.assertFalse(any(ctx['tools'] or ctx['agent']['role'] == 'worker' for ctx in final.contexts))


class ArtifactHostTests(unittest.IsolatedAsyncioTestCase):
    async def test_artifact_only_boundary_is_enforced_by_controller_not_just_forms(self):
        from aawf.store import Store
        with tempfile.TemporaryDirectory() as tmp, contextlib.closing(Store(Path(tmp) / 'trace.sqlite')) as store:
            task = validate_request(request('collaborative_swarm', artifact_only=True))[2]
            tools = Registry([Tool('read', 'Shared capability', lambda: 'secret')])
            with self.assertRaises(ValueError): Controller(task, None, store, tools)
            c = Controller(task, None, store)
            c.tools = tools
            with self.assertRaises(ValueError): await c.run()
            self.assertFalse(store.events())
