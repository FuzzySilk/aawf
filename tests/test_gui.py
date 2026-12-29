from tests.validation_fixtures import inspection_checks
import asyncio
import http.client
import io
import json
import re
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from aawf.gui import ACTIVE, BusyError, Dashboard, make_server, validate_request
from aawf.providers import Usage
from aawf.tools import PolicyDenied


SETTINGS = dict(model="test-model", input_price=1, output_price=2, api_key="test-secret-never-display")


class WaitingProvider:
    def estimate(self, context, max_output_tokens):
        return Usage(12, 8, .02)

    async def next(self, context, max_output_tokens):
        await asyncio.sleep(30)
        raise AssertionError("Test must cancel the pending request")


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.dashboard = Dashboard(self.root, settings_loader=lambda: dict(SETTINGS), demo_delay=.01)

    def tearDown(self):
        self.dashboard.close()
        self.tmp.cleanup()

    def wait(self, id_, predicate=None):
        predicate = predicate or (lambda s: s["state"] not in ACTIVE)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            result = self.dashboard.snapshot(id_)
            if predicate(result):
                return result
            time.sleep(.02)
        self.fail("Run did not reach expected state")

    def test_saved_history_reads_only_new_results_and_tracks_external_continuation(self):
        from aawf.store import Store
        from contextlib import closing
        with closing(Store(self.root / 'external' / 'trace.sqlite')) as store:
            for number in range(105):
                task = f'task{number}'
                store.event(task, 'TASK_STARTED', dict(objective=task))
                store.put(task, 'result', dict(id='r', status='paused'), 'TASK_COMPLETED')
            rows = self.dashboard.history()
            self.assertEqual(len(rows), 105)
            with patch('aawf.gui.json.loads', side_effect=AssertionError('Unchanged history was decoded again')):
                self.assertEqual(rows, self.dashboard.history())
            store.put('task0', 'result', dict(id='r', status='completed'), 'TASK_COMPLETED')
            rows = self.dashboard.history()
            self.assertEqual([r['objective'] for r in rows if r['state'] == 'completed'], ['task0'])

    def test_history_search_reaches_old_goals_and_cursor_survives_insert(self):
        from aawf.gui import Run
        for i in range(180):
            key = f'run_{i:03}'
            goal = 'x' * 180 + (' Rare goal' if i == 0 else ' Other goal')
            self.dashboard.runs[key] = Run(key, self.root, objective=goal, created='same',
                                           state='running' if i == 179 else 'completed')
        self.assertEqual(len(self.dashboard.history()), 150)
        result = self.dashboard.history_page('RARE GOAL')
        self.assertEqual(([r['id'] for r in result['runs']], result['active_id']), (['run_000'], 'run_179'))
        ids = []
        page = self.dashboard.history_page()
        self.dashboard.runs['new'] = Run('new', self.root, objective='later', created='tomorrow')
        while True:
            ids.extend(r['id'] for r in page['runs'])
            if not page['next']:
                break
            page = self.dashboard.history_page(before=page['next'])
        self.assertEqual(ids, [f'run_{i:03}' for i in reversed(range(180))])

    def test_demo_end_to_end_and_history_survives_restart(self):
        id_ = self.dashboard.start(dict(request_id="demo-request-1", kind="demo"))
        result = self.wait(id_)
        self.assertEqual(result["state"], "completed", result["error"])
        self.assertTrue(result["result"]["verified"])
        self.assertTrue(any(a["role"] == "worker" for a in result["agents"]))
        self.assertTrue(result["messages"])
        self.assertTrue(result["artifacts"])
        self.assertTrue(result["verification"])
        self.assertTrue(result["integrity"])
        self.assertEqual(result["metrics"]["tokens"], result["result"]["cost"]["total_tokens"])
        self.assertAlmostEqual(result["metrics"]["cost"], result["result"]["cost"]["external_cost"])
        self.assertEqual(result["metrics"]["requests_in_flight"], 0)
        self.assertIn(result["task_id"], self.dashboard.export(id_))
        self.assertTrue((self.root / id_ / "result.json").is_file())
        self.assertTrue((self.root / id_ / "trace-report.html").is_file())
        self.assertTrue((self.root / id_ / "trace-report.md").is_file())
        self.assertIn("Agent contributions", self.dashboard.report(id_))
        self.dashboard.close()
        self.dashboard = Dashboard(self.root, settings_loader=lambda: dict(SETTINGS))
        saved = self.dashboard.history()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["kind"], "demo")
        restored = self.dashboard.snapshot(saved[0]["id"])
        self.assertEqual(restored["result"], result["result"])
        self.assertTrue(restored["integrity"])

    def test_incremental_snapshots_match_replay_across_worker_failure_and_resume(self):
        from datetime import datetime, timezone
        from aawf.gui import Run
        from aawf.store import Store
        directory = self.root / 'fixture'
        from contextlib import closing
        with closing(Store(directory / 'trace.sqlite')) as store:
            task = 'task'
            run = Run('fixture', directory, task_id=task, state='running',
                      created=datetime.now(timezone.utc).isoformat())
            self.dashboard.runs[run.id] = run
            def compare():
                with patch('aawf.gui.datetime', wraps=datetime) as clock:
                    clock.now.return_value = datetime.now(timezone.utc)
                    cached = self.dashboard.snapshot(run.id)
                    full = self.dashboard.snapshot(run.id, full_events=True)
                self.assertEqual(cached, full)
                return cached

            store.event(task, 'TASK_STARTED', {})
            store.put(task, 'agent', dict(id='lead', role='lead'), 'AGENT_STARTED', 'lead')
            store.event(task, 'WAIT_STARTED', {'agent_ids': ['peer']}, 'lead')
            compare()
            store.put(task, 'agent', dict(id='peer', role='worker'), 'AGENT_SPAWNED', 'peer')
            store.event(task, 'MODEL_REQUESTED', dict(reserved_cost=.3, reserved_tokens=60), 'peer')
            pending = compare()
            self.assertEqual(pending['metrics']['reserved_cost'], .3)
            pending['agents'][0]['role'] = 'changed'
            pending['events'][-1]['payload'].clear()
            self.assertEqual(compare()['agent_timing']['current']['lead']['detail'], 'Worker 1')
            store.event(task, 'MODEL_FAILED', {'usage_uncertain': True}, 'peer', token_cost=60, tool_cost=.3)
            store.event(task, 'CHECKPOINT_SAVED', {})
            store.event(task, 'TASK_RESUMED', dict(task={}, elapsed_before=1))
            store.event(task, 'TOOL_CALLED', {'tool': 'read_file'}, 'lead')
            finished = compare()
            self.assertEqual(finished['metrics']['uncertain_calls'], 1)
            self.assertEqual(finished['metrics']['cost'], .3)
            self.assertEqual(finished['agent_timing']['segments'], 2)
            run.state = 'paused'
            self.assertTrue(compare()['integrity'])
            with store.db:
                store.db.execute('DROP TRIGGER events_no_update')
                store.db.execute("UPDATE events SET hash='invalid' WHERE seq=1")
            self.assertFalse(compare()['integrity'])

    def test_stop_preserves_inflight_accounting_and_settings(self):
        captured = {}
        def factory(**settings):
            captured.update(settings)
            return WaitingProvider()
        self.dashboard.live_factory = factory
        id_ = self.dashboard.start(dict(request_id="live-request-1", objective="Wait for cancellation",
            reasoning_effort="low", budget={"max_external_cost": .5, "max_tokens": 9000}))
        pending = self.wait(id_, lambda s: s["metrics"]["requests_in_flight"] == 1)
        live_rows = list(pending['agent_timing']['current'].values())
        self.assertEqual([(r['kind'], r['outcome']) for r in live_rows], [('model', 'in progress')])
        self.assertEqual(pending["metrics"]["reserved_tokens"], 20)
        with self.assertRaises(BusyError):
            self.dashboard.report(id_)
        self.assertEqual(pending["budget"]["max_external_cost"], .5)
        self.assertEqual(captured["reasoning_effort"], "low")
        self.assertTrue(self.dashboard.stop(id_))
        result = self.wait(id_)
        self.assertEqual(result["state"], "paused")
        self.assertEqual(result['agent_timing']['current'], {})
        self.assertEqual(result["metrics"]["tokens"], 20)
        self.assertAlmostEqual(result["metrics"]["cost"], .02)
        self.assertEqual(result["metrics"]["uncertain_calls"], 1)
        self.assertEqual(result["metrics"]["reserved_tokens"], 0)
        self.assertEqual(result["result"]["cost"]["uncertain_calls"], 1)
        self.assertTrue(result["integrity"])
        self.assertFalse(self.dashboard.stop(id_))
        self.assertNotIn(SETTINGS["api_key"], json.dumps(result))

    def test_continue_same_run_after_restart_keeps_usage_and_is_idempotent(self):
        from aawf import Decision
        from aawf.gui import RunSettingsError
        self.dashboard.live_factory = lambda **kw: WaitingProvider()
        id_ = self.dashboard.start(dict(request_id='pause-resume-1', objective='Wait'))
        self.wait(id_, lambda s: s['metrics']['requests_in_flight'] == 1)
        self.dashboard.stop(id_)
        before = self.wait(id_)
        self.assertTrue(before['can_resume'])
        self.dashboard.close()
        class Blocker(WaitingProvider):
            async def next(self, context, max_output_tokens):
                await asyncio.sleep(.05)
                return Decision('report_blocker', {'reason': 'Input needed'}, Usage(1, 1, .002))
        self.dashboard = Dashboard(self.root, settings_loader=lambda: dict(SETTINGS), live_factory=lambda **kw: Blocker())
        id_ = self.dashboard.history()[0]['id']
        with self.assertRaisesRegex(RunSettingsError, 'cannot be reduced'):
            self.dashboard.resume(id_, {'request_id':'resume-reduce', 'budget':{'max_tokens':10}})
        request = {'request_id':'resume-new-total', 'budget':{'max_external_cost':2}}
        self.assertEqual(self.dashboard.resume(id_, request), id_)
        self.assertEqual(self.dashboard.resume(id_, request), id_)
        after = self.wait(id_)
        self.assertEqual(after['state'], 'blocked', after['error'])
        self.assertEqual(after['task_id'], before['task_id'])
        self.assertEqual(after['agents'][0]['id'], before['agents'][0]['id'])
        self.assertEqual(after['metrics']['tokens'], 22)
        self.assertAlmostEqual(after['metrics']['cost'], .022)
        self.assertEqual(after['budget']['max_external_cost'], 2)
        self.assertEqual(after['metrics']['uncertain_calls'], 1)
        self.dashboard.close()
        self.dashboard = Dashboard(self.root, settings_loader=lambda: self.fail('Retry loaded a provider'))
        self.assertEqual(self.dashboard.resume(id_, request), id_)
        self.assertIsNone(self.dashboard.runs[id_].future)
        self.assertEqual(self.dashboard.snapshot(id_)['metrics']['cost'], after['metrics']['cost'])
        self.assertEqual(len(self.dashboard.history()), 1)

    def test_worker_briefs_follow_worker_ids_across_dashboard_restart(self):
        from aawf.providers import OpenAIProvider
        seen = {}
        class Recording(WaitingProvider):
            async def next(self, context, max_output_tokens):
                agent = context['agent']
                seen[agent['display_name']] = (agent['id'], OpenAIProvider._input(context))
                return await super().next(context, max_output_tokens)
        def configure():
            self.dashboard.live_factory = lambda **kw: Recording()
            self.dashboard.sandbox_probe = lambda **kw: {'ready': True, 'image_id': 'sha256:' + 'a'*64}
        configure()
        id_ = self.dashboard.start(dict(request_id='brief-start-1', objective='Compare two cases', mode='fixed',
            python_sandbox=True, fixed_subtasks=['Investigate', 'Investigate'],
            worker_briefs=[{'worker': 1, 'text': 'case_alpha_private'}, {'worker': 2, 'text': 'case_beta_private',
                           'share_with_verifiers': True}]))
        def inspect():
            self.wait(id_, lambda s: len(seen) == 3)
            self.dashboard.stop(id_)
            self.assertTrue(self.wait(id_)['integrity'])
            for name, (_, payload) in seen.items():
                self.assertEqual('case_alpha_private' in payload, name == 'Worker 1')
                self.assertEqual('case_beta_private' in payload, name == 'Worker 2')
            return {name: agent_id for name, (agent_id, _) in seen.items()}
        before = inspect()
        self.dashboard.close()
        self.dashboard = Dashboard(self.root, settings_loader=lambda: dict(SETTINGS))
        configure()
        seen.clear()
        id_ = self.dashboard.history()[0]['id']
        self.dashboard.resume(id_, {'request_id': 'brief-resume-1'})
        self.assertEqual(inspect(), before)

    def test_resume_preserves_numbered_research_requirements(self):
        from aawf import Decision
        seen=[]
        class Blocker(WaitingProvider):
            async def next(self,context,max_output_tokens):
                seen.append(context)
                return Decision('report_blocker',{'reason':'Fixture stop'},Usage(1,1,.002))
        self.dashboard.live_factory=lambda **kw: Blocker()
        id_=self.dashboard.start({'request_id':'research-parts-save','objective':'Research',
            'web_research':{'seed_urls':['https://docs.example.com/reference']},
            'research_questions':['Describe the API.'],'research_requirements':['1: Include its limitations.']})
        self.wait(id_)
        before=seen[-1]['task']['context']['research_contract']
        self.dashboard.resume(id_,{'request_id':'research-parts-resume'})
        self.wait(id_)
        self.assertEqual(len(seen),2)
        self.assertEqual(seen[-1]['task']['context']['research_contract'],before)
        self.assertEqual(seen[-1]['research_workflow']['required_parts']['items'][0]['id'],'research_1_part_1')

    def test_resume_preserves_host_acceptance_profile(self):
        from aawf import Decision
        from aawf.acceptance_profiles import contract
        seen=[]
        class Blocker(WaitingProvider):
            async def next(self,context,max_output_tokens):
                seen.append(context)
                return Decision('report_blocker',{'reason':'Fixture stop'},Usage(1,1,.002))
        self.dashboard.live_factory=lambda **kw: Blocker()
        self.dashboard.sandbox_probe=lambda **kw: {'ready':True,'message':'Fixture','image_id':'sha256:'+'a'*64}
        id_=self.dashboard.start({'request_id':'host-check-start','objective':'Build log report',
            'python_sandbox':True,'acceptance_profile':'log_report_v1'})
        self.wait(id_)
        self.dashboard.resume(id_,{'request_id':'host-check-resume'})
        self.wait(id_)
        self.assertEqual(len(seen),2)
        for context in seen:
            self.assertEqual(context['task']['context']['host_acceptance'],contract('log_report_v1'))
            self.assertEqual(context['host_workflow']['host_acceptance']['status'],'pending')

    def test_explicit_test_execution_requires_build_mode_before_spending(self):
        from aawf.gui import RunSettingsError
        with self.assertRaisesRegex(RunSettingsError, 'file-only'):
            self.dashboard.start({'request_id':'file-mode-test', 'objective':'Build Python. Execute those tests in the sandbox.'})
        self.assertEqual(self.dashboard.history(), [])

    def test_repeated_start_and_immediate_stop(self):
        self.dashboard.demo_delay = 2
        request = dict(request_id="deduplicated-request", kind="demo")
        id_ = self.dashboard.start(request)
        self.assertEqual(self.dashboard.start(request), id_)
        with self.assertRaises(BusyError):
            self.dashboard.start(dict(request_id="another-request", kind="demo"))
        with self.assertRaises(BusyError):
            self.dashboard.export(id_)
        self.dashboard.stop(id_)
        result = self.wait(id_)
        self.assertEqual(result["state"], "paused")
        self.assertTrue(result["integrity"])
        self.assertEqual(len([p for p in self.root.iterdir() if p.is_dir()]), 1)
        self.assertEqual(self.dashboard.start(request), id_)  # No rerun even after completion.

    def test_configuration_omits_secret_and_demo_needs_no_key(self):
        self.assertNotIn(SETTINGS["api_key"], json.dumps(self.dashboard.configuration()))
        def missing():
            raise ValueError("Bad configuration with sensitive data")
        self.dashboard.load_settings = missing
        self.assertFalse(self.dashboard.configuration()["live"]["ready"])
        self.assertNotIn("sensitive", json.dumps(self.dashboard.configuration()))
        id_ = self.dashboard.start(dict(request_id="offline-demo", kind="demo"))
        self.assertEqual(self.wait(id_)["state"], "completed")

    def test_sandbox_is_opt_in_and_unavailable_engine_prevents_paid_run(self):
        self.dashboard.sandbox_probe = lambda **kwargs: {"ready": False, "message": "Docker unavailable"}
        base = dict(request_id="sandbox-request", objective="Create a program")
        self.assertFalse(validate_request(base)[2].context["python_sandbox"])
        with self.assertRaises(ValueError):
            validate_request({**base, "python_sandbox": "yes"})
        with self.assertRaisesRegex(ValueError, "Docker unavailable"):
            self.dashboard.start({**base, "python_sandbox": True})
        self.assertEqual(self.dashboard.runs, {})
        self.assertFalse(self.dashboard.configuration()["sandbox"]["ready"])

    def test_project_download_excludes_trace_and_environment(self):
        id_ = self.dashboard.start(dict(request_id="download-demo", kind="demo"))
        self.wait(id_)
        folder = self.root / id_ / "files"
        folder.mkdir()
        (folder / "app.py").write_text("print('program')")
        (folder / ".env").write_text("PRIVATE_KEY=do-not-export")
        manifest = self.dashboard.project_files(id_)
        self.assertEqual([f["path"] for f in manifest["files"]], ["app.py"])
        with zipfile.ZipFile(io.BytesIO(self.dashboard.project_files(id_, archive=True))) as archive:
            self.assertEqual(archive.namelist(), ["app.py"])
            self.assertEqual(archive.read("app.py"), b"print('program')")

    def test_validation_keeps_host_limits_and_verifier_slots(self):
        base = dict(request_id="valid-request", objective="A useful goal")
        for extra in ({"budget": {"max_tokens": True}}, {"budget": {"max_external_cost": float("nan")}},
                      {"budget": {"max_agents": 1}}, {"budget": {"max_action_retries": 6}},
                      {"budget": {"max_tokens": 2_000_001}}, {"acceptance": [42]},
                      {"objective": " "}, {"api_key": "browser-cannot-change-key"},
                      {"tools": ["shell"]}, {"mode": "unsafe"}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_request({**base, **extra})
        task = validate_request({**base, "mode": "single", "budget": {"max_agents": 1}})[2]
        self.assertFalse(task.require_verification)
        self.assertTrue(validate_request(base)[2].require_verification)

    def test_fixed_team_validation_reserves_lead_and_verifier(self):
        base = dict(request_id='fixed-validation', objective='Independent modules', mode='fixed', fixed_subtasks=['CSV', 'JSON', 'Logs'])
        task = validate_request(base)[2]
        self.assertEqual(task.fixed_subtasks, ('CSV', 'JSON', 'Logs'))
        self.assertTrue(task.require_verification)
        for extra in ({'fixed_subtasks': []}, {'fixed_subtasks': ['one'] * 4},
                      {'fixed_subtasks': [42]}, {'mode': 'adaptive'},
                      {'budget': {'max_agent_depth': 0}}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_request({**base, **extra})

    def test_explicit_file_assignments_validate_before_launch(self):
        base = dict(request_id='files-validation', objective='Build modules', mode='fixed',
                    python_sandbox=True, fixed_subtasks=['First module', 'Inspect interfaces'])
        task = validate_request({**base, 'fixed_file_assignments': [['first.py', 'test_first.py'], []]})[2]
        self.assertEqual(task.context['fixed_file_assignments'], [['first.py', 'test_first.py'], []])
        self.assertNotIn('fixed_file_assignments', validate_request(base)[2].context)
        for groups in ([['same.py'], ['SAME.py']], [['dir'], ['dir/file.py']],
                       [['../escape.py'], []], [['.env'], []], [['ok.py']],
                       ['ok.py', []], [[42], []], 'bad'):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                validate_request({**base, 'fixed_file_assignments': groups})
        with self.assertRaises(ValueError):
            validate_request({**base, 'python_sandbox': False, 'fixed_file_assignments': [[], []]})
        with self.assertRaises(ValueError):
            validate_request({**base, 'mode': 'adaptive', 'fixed_subtasks': [], 'fixed_file_assignments': []})

    def test_snapshot_includes_durable_ownership_and_handoffs(self):
        from aawf.store import Store
        id_ = self.dashboard.start(dict(request_id='ownership-view', kind='demo'))
        before = self.wait(id_)
        self.assertEqual(before['file_ownership'], {'owners': {}, 'scopes': {}})
        ownership = {'id': 'workspace', 'owners': {'app.py': 'agent_lead'}, 'scopes': {'agent_worker': ['app.py']}}
        handoff = {'id': 'handoff_test', 'from': 'agent_worker', 'to': 'agent_lead',
                   'files': {'app.py': 'test-hash'}, 'summary': 'Module ready'}
        store = Store(self.root / id_ / 'trace.sqlite')
        try:
            store.put(before['task_id'], 'file_ownership', ownership, 'FILES_ASSIGNED')
            store.put(before['task_id'], 'file_handoff', handoff, 'FILES_HANDED_OFF')
        finally: store.close()
        self.dashboard.close()
        self.dashboard = Dashboard(self.root, settings_loader=lambda: dict(SETTINGS))
        after = self.dashboard.snapshot(self.dashboard.history()[0]['id'])
        self.assertEqual(after['file_ownership'], ownership)
        self.assertEqual(after['file_handoffs'], [handoff])

    def test_fixed_team_five_agents_continue_without_recreating_workers(self):
        from aawf import Decision
        class FiveProvider:
            def estimate(self, context, max_output_tokens):
                return Usage(10, 10, .02)

            async def next(self, c, max_output_tokens):
                step, role = c['agent']['step'], c['agent']['role']
                own = [a['id'] for a in c['artifact_index'] if a['author'] == c['agent']['id']]
                if role == 'worker':
                    action, args = ('publish_artifact', {'type':'module', 'title':'Handoff', 'content':'done'}) if step == 0 else ('complete_agent', {'summary':'Subtask done', 'artifacts':own})
                elif role == 'verifier':
                    action, args = ('publish_artifact', {'type':'review', 'title':'Checks', 'content':'checked'}) if step == 0 else ('verification_report', {'verdict':'passed', 'findings':['Checked'], 'evidence':own})
                elif step in (0, 3):
                    action, args = 'wait', {}
                elif step == 1:
                    action, args = 'publish_artifact', {'type':'summary', 'title':'Integrated', 'content':'result'}
                elif step == 2:
                    action, args = 'request_verification', {'artifact_id':own[0]}
                else:
                    action, args = 'complete_agent', {'summary':'Done', 'artifacts':own}
                if action == 'verification_report':
                    args['criterion_checks'] = inspection_checks(c.get('validation_requirements', []), args['evidence'])
                return Decision(action, args, Usage(1, 1, .002))
        self.dashboard.live_factory = lambda **kw: FiveProvider()
        id_ = self.dashboard.start({'request_id':'fixed-five-start', 'objective':'Three independent modules', 'mode':'fixed',
                                    'fixed_subtasks':['CSV','JSON','Logs'], 'budget':{'max_steps_per_agent':2}})
        paused = self.wait(id_)
        self.assertEqual(paused['state'], 'paused')
        self.assertEqual(len(paused['agents']), 4)
        old_ids = {a['id'] for a in paused['agents']}
        self.dashboard.resume(id_, {'request_id':'fixed-five-resume', 'budget':{'max_steps_per_agent':6}})
        completed = self.wait(id_)
        self.assertEqual(completed['state'], 'completed', completed.get('result'))
        self.assertTrue(completed['result']['verified'])
        self.assertEqual(completed['execution_mode'], 'fixed')
        self.assertEqual(len(completed['agents']), 5)
        self.assertTrue(old_ids.issubset({a['id'] for a in completed['agents']}))

    def test_history_skips_linked_and_malformed_databases(self):
        folder = self.root / "bad"
        folder.mkdir()
        (folder / "trace.sqlite").write_text("not a database")
        self.assertEqual(self.dashboard.history(), [])
        with patch("aawf.gui.FileWorkspace._reject_link", side_effect=PolicyDenied("link")):
            self.assertEqual(self.dashboard.history(), [])
        with self.assertRaises(ValueError):
            self.dashboard._database(self.root.parent)

    def test_history_and_export_select_correct_task_in_shared_cli_database(self):
        from aawf.benchmarks import ScriptedProvider, builtin_cases
        from aawf.evaluation import make_task
        from aawf.runtime import Controller
        from aawf.store import Store
        from aawf.tools import Registry
        folder = self.root / "cli-demo"
        folder.mkdir()
        store = Store(folder / "trace.sqlite")
        try:
            case = builtin_cases()[0]
            for _ in range(2):
                asyncio.run(Controller(make_task(case), ScriptedProvider(), store, Registry(case.tools())).run())
        finally:
            store.close()
        saved = self.dashboard.history()
        self.assertEqual(len(saved), 2)
        snapshots = [self.dashboard.snapshot(item["id"]) for item in saved]
        self.assertNotEqual(snapshots[0]["task_id"], snapshots[1]["task_id"])
        for snapshot in snapshots:
            self.assertTrue(snapshot["integrity"])
            self.assertTrue(all(e["task_id"] == snapshot["task_id"] for e in snapshot["events"]))
            other = next(s for s in snapshots if s != snapshot)
            self.assertNotIn(other["task_id"], self.dashboard.export(snapshot["id"]))


class DashboardHTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dashboard = Dashboard(Path(self.tmp.name), settings_loader=lambda: dict(SETTINGS), demo_delay=.01,
                                   sandbox_probe=lambda **kwargs: {'ready': False, 'message': 'Unit test: Docker probe disabled'})
        self.server = make_server(self.dashboard, 0)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        self.thread.start()
        _, _, body = self.request("GET", "/")
        self.token = re.search(r'name="aawf-session" content="([^"]+)"', body).group(1)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.dashboard.close()
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None, authenticated=False):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        supplied = {"Content-Type": "application/json"}
        if authenticated:
            supplied["X-AAWF-Token"] = self.token
        supplied.update(headers or {})
        try:
            connection.request(method, path, json.dumps(body) if body is not None else None, supplied)
            response = connection.getresponse()
            data = response.read()
            return response.status, dict(response.getheaders()), data if response.getheader("Content-Type") == "application/zip" else data.decode()
        finally:
            connection.close()

    def test_model_settings_require_local_session_and_never_return_keys(self):
        path = self.dashboard.env_file = Path(self.tmp.name) / '.env'
        payload = {'provider':'groq', 'key':'gsk_fixture-token'}
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(self.request('POST', '/api/provider-key', payload)[0], 403)
            status, _, body = self.request('POST', '/api/provider-key', dict(payload, provider='xai'), authenticated=True)
            self.assertEqual(status, 400)
            self.assertNotIn(payload['key'], body)
            self.assertFalse(path.exists())
            status, _, body = self.request('POST', '/api/provider-key', payload, authenticated=True)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {'saved':True})
            self.assertEqual(path.read_text().strip(), 'GROQ_API_KEY=' + payload['key'])
            with patch('aawf.worker_models.request', return_value={'data':[{'id':'sample'}]}) as lookup:
                args = ('POST', '/api/models', {'provider':'groq'})
                self.assertEqual(self.request(*args)[0], 403)
                result = self.request(*args, authenticated=True)
                self.assertEqual(json.loads(result[2]), {'models':['sample']})
                lookup.assert_called_once_with('groq', '/v1/models', payload['key'])
            self.assertNotIn(payload['key'], self.request('GET','/api/config',authenticated=True)[2])

    def test_rejected_posts_return_complete_json_without_starting_runs(self):
        for headers in ({}, {"Origin": "https://elsewhere.example", "X-AAWF-Token": self.token}):
            for _ in range(12):
                status, _, body = self.request("POST", "/api/runs",
                    {"objective": "x" * 131072}, headers=headers)
                self.assertEqual(status, 403)
                self.assertTrue(json.loads(body)["error"])
        self.assertEqual(self.dashboard.history(), [])

    def test_dashboard_offers_each_registered_behavior_check(self):
        from aawf.acceptance_profiles import PROFILES, contract
        status, _, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        select = page.split('id="acceptance-profile">')[1].split('</select>')[0]
        self.assertEqual(set(re.findall(r'value="([^"]+)"', select)), {'none', *PROFILES})
        for profile in ('csv_totals_v1', 'text_toolkit_v1'):
            task = validate_request({'request_id': 'profile-from-dashboard', 'objective': 'Build CLI',
                'python_sandbox': True, 'acceptance_profile': profile})[2]
            self.assertEqual(task.context['host_acceptance'], contract(profile))

    def test_origin_host_session_and_no_arbitrary_file_access(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        for path in ("/api/config", "/api/runs"):
            self.assertEqual(self.request("GET", path)[0], 403)
        self.assertEqual(self.request("POST", "/api/runs", {"kind": "demo", "request_id": "not-authorized"})[0], 403)
        for headers in ({"Host": "evil.example"}, {"Origin": "https://evil.example"}, {"X-AAWF-Token": "incorrect"}):
            self.assertEqual(self.request("GET", "/api/config", headers=headers, authenticated=True)[0], 403)
        for path in ("/.env", "/../.env", "/api/runs/../../.env"):
            self.assertEqual(self.request("GET", path, authenticated=True)[0], 404)
        code, headers, body = self.request("GET", "/api/config", authenticated=True)
        self.assertEqual(code, 200)
        self.assertNotIn(SETTINGS["api_key"], body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.dashboard.history(), [])

    def test_second_server_cannot_share_listening_port(self):
        with self.assertRaises(OSError):
            duplicate = make_server(self.dashboard, self.port)
            duplicate.server_close()

    def test_saved_sources_export_requires_session_and_contains_recorded_lines(self):
        from aawf.store import Store
        code, _, body = self.request('POST', '/api/runs', {'kind':'demo', 'request_id':'source-export-test'}, authenticated=True)
        self.assertEqual(code, 202)
        id_ = json.loads(body)['id']
        self.dashboard.runs[id_].future.result(timeout=8)
        run = self.dashboard.runs[id_]
        store = Store(run.directory / 'trace.sqlite')
        try:
            store.put(run.task_id, 'web_source', {'id':'source_export', 'url':'https://docs.example.com/',
                      'retrieved_at':'2026-10-23', 'content_sha256':'abc', 'lines':['<script>bad()</script>', 'Evidence']}, 'WEB_SOURCE_SAVED')
        finally: store.close()
        for extension in ('html', 'md'):
            path = '/api/runs/' + id_ + '/sources.' + extension
            self.assertEqual(self.request('GET', path)[0], 403)
            status, headers, content = self.request('GET', path, authenticated=True)
            self.assertEqual(status, 200)
            self.assertIn('aawf-sources.' + extension, headers['Content-Disposition'])
            self.assertIn('2: Evidence', content)
            if extension == 'html': self.assertNotIn('<script>', content)

    def test_resume_requires_session_and_exposes_actionable_preflight(self):
        self.assertEqual(self.request('POST', '/api/runs/example/resume', {})[0], 403)
        code, _, body = self.request('POST', '/api/runs', {'request_id':'missing-sandbox', 'objective':'Execute tests in the sandbox'}, authenticated=True)
        self.assertEqual(code, 400)
        self.assertIn('Enable', body)

    def test_versioned_task_and_audited_result_contract(self):
        endpoint = '/api/v1/runs'
        envelope = {'version': 1, 'task': {'kind': 'demo', 'request_id': 'integration-demo'}}
        self.assertEqual(self.request('POST', endpoint, envelope)[0], 403)
        for invalid in ({**envelope, 'version': True}, {**envelope, 'version': 2},
                        {**envelope, 'permission': 'all'}, {**envelope, 'task': {'api_key': 'invalid'}}):
            self.assertEqual(self.request('POST', endpoint, invalid, authenticated=True)[0], 400)
        code, _, body = self.request('POST', endpoint, envelope, authenticated=True)
        self.assertEqual(code, 202)
        run_id = json.loads(body)['run_id']
        source = self.dashboard.runs[run_id]
        source.future.result(timeout=8)
        code, _, body = self.request('GET', endpoint + '/' + run_id + '/result', authenticated=True)
        self.assertEqual(code, 200)
        result = json.loads(body)
        original = json.loads((source.directory / 'result.json').read_text())
        self.assertEqual(result['version'], 1)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['usage'], original['cost'])
        self.assertEqual(result['reviews'], original['verification_summary'])
        self.assertEqual(result['output'], original['answer_or_artifact'])
        self.assertEqual(result['host_acceptance'], [])
        from aawf.integration_contract import settled_result
        snapshot = self.dashboard.snapshot(run_id, full_events=True)
        with self.assertRaises(ValueError):
            settled_result({**snapshot, 'integrity': False})
        with self.assertRaises(ValueError):
            settled_result({**snapshot, 'events': snapshot['events'] + [{'event_type': 'TASK_RESUMED'}]})

    def test_http_start_snapshot_export_and_safe_validation(self):
        code, _, body = self.request("POST", "/api/runs", {"kind": "demo", "request_id": "http-demo-request"}, authenticated=True)
        self.assertEqual(code, 202)
        id_ = json.loads(body)["id"]
        self.dashboard.runs[id_].future.result(timeout=8)
        code, _, body = self.request("GET", "/api/runs/" + id_, authenticated=True)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["state"], "completed")
        timeline = json.loads(body)['events']
        endpoint = '/api/runs/' + id_ + '/events'
        get_page = lambda query: self.request('GET', endpoint + query, authenticated=True)
        self.assertEqual(self.request('GET', endpoint)[0], 403)
        for query in ('?limit=0', '?limit=201', '?before=bad', '?limit=1&limit=2'):
            self.assertEqual(get_page(query)[0], 400)
        collected = []
        query = '?limit=7'
        while True:
            code, _, data = get_page(query)
            self.assertEqual(code, 200)
            page = json.loads(data)
            collected = page['events'] + collected
            if page['older_before'] is None:
                break
            query = '?limit=7&before=' + str(page['older_before'])
        self.assertEqual(collected, self.dashboard.snapshot(id_, full_events=True)['events'])
        self.assertEqual(collected[-200:], timeline)
        code, headers, body = self.request("GET", "/api/runs/" + id_ + "/export", authenticated=True)
        self.assertEqual(code, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertIn("<html", body)
        path = "/api/runs/" + id_ + "/manifest.json"
        self.assertEqual(self.request("GET", path)[0], 403)
        code, headers, body = self.request("GET", path, authenticated=True)
        self.assertEqual(code, 200)
        self.assertIn("aawf-manifest.json", headers["Content-Disposition"])
        manifest = json.loads(body)
        saved = self.dashboard.runs[id_].directory / "trace-manifest.json"
        self.assertEqual(manifest, json.loads(saved.read_text(encoding="utf-8")))
        self.assertEqual(manifest["sessions"][0]["runtime"]["routes"]["all agents"]["kind"], "scripted")
        self.assertNotIn(SETTINGS["api_key"], body)
        for extension in ("html", "md"):
            path = "/api/runs/" + id_ + "/report." + extension
            self.assertEqual(self.request("GET", path)[0], 403)
            code, headers, body = self.request("GET", path, authenticated=True)
            self.assertEqual(code, 200)
            self.assertIn("aawf-report." + extension, headers["Content-Disposition"])
            self.assertIn("Agent contributions", body)
            self.assertIn("Independent verification findings", body)
            self.assertNotIn(SETTINGS["api_key"], body)
        folder = self.dashboard.runs[id_].directory / "files"
        folder.mkdir()
        (folder / "app.py").write_text("print('downloaded program')")
        self.assertEqual(self.request("GET", "/api/runs/" + id_ + "/project.zip")[0], 403)
        code, _, body = self.request("GET", "/api/runs/" + id_ + "/files", authenticated=True)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["files"][0]["path"], "app.py")
        code, headers, body = self.request("GET", "/api/runs/" + id_ + "/project.zip", authenticated=True)
        self.assertEqual(code, 200)
        self.assertIn("aawf-project.zip", headers["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            self.assertEqual(archive.namelist(), ["app.py"])
        code, _, body = self.request("POST", "/api/runs", {"unexpected": "sensitive input"}, authenticated=True)
        self.assertEqual(code, 400)
        self.assertNotIn("sensitive input", body)
        for path in ("/app.js", "/app.css"):
            self.assertEqual(self.request("GET", path)[0], 200)
