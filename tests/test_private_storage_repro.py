import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from aawf.acceptance_profiles import PROFILES
from aawf.dependencies import environment
from aawf.gui import validate_request
from aawf.project_inputs import seed_project
from aawf.providers import OpenAIProvider
from aawf.runtime import Controller
from aawf.sandbox import DockerPython, enable_program_workflow
from aawf.store import Store, canonical
from aawf.tools import FileWorkspace, Registry
from examples import private_storage_repro as trial
from examples import counter_capture, counter_relay, customer_csv_team, duplicate_import
from examples import todo_debug_team as base
from tests.test_runtime import IdleProvider


class PrivateStorageTests(unittest.IsolatedAsyncioTestCase):
    async def test_initial_provider_inputs(self):
        self.assertEqual(PROFILES["storage_incident_v1"]["code"], PROFILES["todo_storage_v2"]["code"])
        await self.check_inputs(trial, trial.configure(base.request(1)),
                                {"todo_store.py": base.STALE_RESTORE, "test_roundtrip.py": base.SMOKE},
                                ["TD-417", "collect parcel"])

    async def test_import_policy_is_private_in_initial_provider_inputs(self):
        await self.check_inputs(duplicate_import, duplicate_import.request(1),
                                {"task_import.py": duplicate_import.SEED, "test_disjoint.py": duplicate_import.SMOKE},
                                ["IM-218", "the incoming title wins", "approved label"])

    async def test_customer_sheet_reaches_only_investigator_and_verifier(self):
        trial = customer_csv_team
        await self.check_inputs(trial, trial.request(1), {"task_csv.py": trial.SEED, "test_smoke.py": trial.SMOKE},
                                [label for label, _ in trial.CUSTOMER_CSV_COLUMNS], verifier_has_copy=True)

    async def test_counter_capture_is_the_only_changed_input_and_only_reaches_investigator(self):
        configs = []
        files = {'counter.py': counter_capture.SEED, 'test_smoke.py': counter_capture.SMOKE}
        capture_pairs = []
        for installation, capture in counter_capture.CAPTURES.items():
            config = counter_capture.request(installation)
            pairs = {pair for pair, _ in capture}
            unseen = {pair for pair, _ in counter_capture.HOLDOUTS[installation]}
            self.assertEqual((len(pairs), len(unseen)), (2, 3))
            self.assertTrue(pairs.isdisjoint(unseen))
            capture_pairs.append(pairs)
            await self.check_inputs(counter_capture, config, files, [f'{pair} => {value}' for pair, value in capture],
                                    withheld=[f'{pair} => {value}' for pair, value in counter_capture.HOLDOUTS[installation]])
            config.pop('worker_briefs')
            configs.append(config)
        self.assertEqual(configs[0], configs[1])
        self.assertEqual(capture_pairs[0], capture_pairs[1])

    def test_counter_probe_counts_only_the_intended_assertion(self):
        result = dict(success=False, exit_code=1, stopped_reason=None, stdout='', stderr='AssertionError: counter reading mismatch')
        self.assertFalse(counter_capture.probe_passed(result))
        for changes in ({'stopped_reason': 'timeout'}, {'stderr': 'ValueError: bad input'},
                        {'success': True, 'exit_code': 0, 'stderr': ''}):
            with self.assertRaises(RuntimeError):
                counter_capture.probe_passed({**result, **changes})

    def test_counter_relay_derives_order_from_both_delivered_readings(self):
        for installation, order in [('A', 'big'), ('B', 'little')]:
            rows, inferred = counter_relay.readings(counter_capture.brief(installation))
            self.assertEqual(tuple(rows), counter_capture.CAPTURES[installation])
            self.assertEqual(inferred, order)
        for body in ['', '0205 => 1282', '0205 => 1282\n0205 => 1282',
                     '0205 => 1282\n0803 => 2051', '0205 => 1282\n0101 => 257',
                     '0205 => 1282\n0803 => 776\nbroken row']:
            with self.subTest(body=body), self.assertRaises(ValueError):
                counter_relay.readings(counter_relay.PREFIX + body)

    def test_counter_followup_combines_two_observations_once(self):
        for first, second, order in [('0205 => 1282', '0803 => 776', 'little'),
                                      ('0803 => 2051', '0205 => 517', 'big')]:
            self.assertEqual(counter_relay.followup_order(counter_relay.PREFIX + first,
                                                         counter_relay.SUPPLEMENT + second), order)
        partial = counter_relay.PREFIX + '0205 => 1282'
        for extra in ('', '0205 => 1282', '0803 => 2051', '0803 => 776\n1234 => 13330', 'broken row'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                counter_relay.followup_order(partial, counter_relay.SUPPLEMENT + extra)
        with self.assertRaisesRegex(ValueError, 'decimal display for wire bytes 0803'):
            counter_relay.followup_order(partial, counter_relay.SUPPLEMENT + '0803 => unavailable')

    async def test_choice_probe_withholds_exposed_input_before_calling_backend(self):
        from examples.counter_clarification_probe import ChoiceProbe, PARTIAL
        wire = OpenAIProvider('gpt-5.4', 2.5, 15, api_key='unused-offline', reasoning_effort='medium')
        probe = ChoiceProbe(None, wire)
        message = {'from': 'lead', 'message': PARTIAL}
        ctx = {'agent': {'role': 'worker', 'objective': counter_capture.IMPLEMENT, 'parent_id': 'lead'},
               'messages': [message], 'recent_messages': [message], 'tools': []}
        self.assertTrue(probe.measured(ctx))
        self.assertIsNone(probe.input_issue(ctx, 2048))
        ctx['recent_history'] = [{'action': 'call_tool', 'arguments': {'name': 'read_file',
                                  'arguments': {'path': 'counter.py'}}, 'result': '0803 => 776'}]
        self.assertEqual(probe.estimate(ctx, 2048).cost, 0)
        decision = await probe.next(ctx, 2048)
        self.assertEqual(decision.action, 'report_blocker')
        self.assertIn('Withheld', decision.arguments['reason'])
        self.assertEqual(probe.calls, 0)

    async def test_ambiguous_choice_changes_only_the_first_private_reading(self):
        from examples.counter_clarification_probe import AMBIGUOUS_PARTIAL, PARTIAL, ChoiceProbe, probe_request
        config = probe_request(0, AMBIGUOUS_PARTIAL)
        baseline = probe_request(0, PARTIAL)
        brief = config['worker_briefs'][0]['text']
        self.assertEqual(brief.replace('0101 => 257', '0205 => 1282'), baseline['worker_briefs'][0]['text'])
        self.assertEqual({**config, 'worker_briefs': baseline['worker_briefs']}, baseline)
        rows = counter_relay.capture_rows(brief, allow_symmetric=True)
        fits = lambda pair: [order for order in ('big', 'little')
                             if int.from_bytes(bytes.fromhex(pair), order) == rows[pair]]
        self.assertEqual(fits('0101'), ['big', 'little'])
        self.assertEqual(fits('0803'), ['little'])
        await self.check_inputs(counter_capture, config, counter_capture.seed_files(), ['0803 => 776'],
                                withheld=['0205 => 1282'])
        wire = OpenAIProvider('gpt-5.4', 2.5, 15, api_key='unused-offline')
        probe = ChoiceProbe(None, wire, AMBIGUOUS_PARTIAL)
        ctx = {'agent': {'role': 'worker', 'objective': counter_capture.IMPLEMENT, 'parent_id': 'lead'},
               'recent_messages': [{'from': 'lead', 'message': AMBIGUOUS_PARTIAL}], 'tools': []}
        self.assertTrue(probe.measured(ctx))
        self.assertIsNone(probe.input_issue(ctx, 2048))
        for exposed in ('0803 => 776', '0205 => 1282'):
            ctx['last_result'] = exposed
            self.assertIsNotNone(probe.input_issue(ctx, 2048))

    async def test_paired_implementer_receives_selected_regression_only_after_its_file_read(self):
        import hashlib
        from examples.counter_clarification_probe import AMBIGUOUS_PARTIAL, PostReadProbe, probe_request
        configs = []
        wire = OpenAIProvider('gpt-5.4', 2.5, 15, api_key='unused-offline')
        for installation in ('A', 'B'):
            config = probe_request(0, AMBIGUOUS_PARTIAL, installation)
            pair, display = counter_capture.CAPTURES[installation][1]
            marker = f'{pair} => {display}'
            await self.check_inputs(counter_capture, config, counter_capture.seed_files(), [marker],
                                    withheld=[repr(row) for rows in counter_capture.HOLDOUTS.values() for row in rows])
            self.assertTrue(config.pop('worker_briefs')[0]['text'].endswith('0101 => 257\n' + marker))
            configs.append(config)
            probe = PostReadProbe(None, wire, installation)
            msg = {'from': 'lead', 'message': AMBIGUOUS_PARTIAL}
            ctx = {'agent': {'role': 'worker', 'objective': counter_capture.IMPLEMENT, 'parent_id': 'lead'},
                   'recent_messages': [msg], 'tools': [], 'task': {}, 'last_result': None}
            self.assertFalse(probe.measured(ctx))
            content = repr((pair, display))
            probe.read_digest = hashlib.sha256(content.encode()).hexdigest()
            self.assertTrue(probe.measured(ctx))
            self.assertIsNotNone(probe.input_issue(ctx, 2048))
            ctx['last_result'] = content
            self.assertIsNone(probe.input_issue(ctx, 2048))
            ctx['task']['extra'] = repr(counter_capture.HOLDOUTS['A'][0])
            self.assertIsNotNone(probe.input_issue(ctx, 2048))
        self.assertEqual(configs[0], configs[1])

    async def test_counter_live_profile_keeps_holdouts_out_of_provider_inputs(self):
        from aawf.acceptance_profiles import COUNTER_HOLDOUTS_V1
        config = counter_capture.live_request(1)
        self.assertEqual(config['acceptance_profile'], 'counter_capture_v1')
        self.assertEqual(COUNTER_HOLDOUTS_V1, (('1234', 13330), ('0080', 32768), ('9001', 400)))
        self.assertEqual(config['budget']['max_external_cost'], 1)
        await self.check_inputs(counter_capture, config, {'counter.py': counter_capture.SEED,
                                'test_smoke.py': counter_capture.SMOKE},
                                ['0205 => 1282', '0803 => 776'],
                                withheld=['readings = ', 'counter reading mismatch',
                                          *(repr(pair) for pair in COUNTER_HOLDOUTS_V1)])

    async def check_inputs(self, experiment, request, files, private_strings, verifier_has_copy=False, withheld=()):
        _, _, task, _ = validate_request(request)
        with tempfile.TemporaryDirectory() as directory:
            workspace = FileWorkspace(Path(directory) / "files")
            store = Store(Path(directory) / "trace.sqlite")
            env = environment("stdlib", "sha256:" + "a" * 64)
            task.context["execution_environment"] = env
            sandbox = DockerPython(workspace, env["image_id"], env)
            c = Controller(task, IdleProvider(), store, Registry(workspace.tools() + sandbox.tools()))
            try:
                seed_project(c, workspace, files)
                enable_program_workflow(c, workspace)
                if hasattr(experiment, 'enable'):
                    experiment.enable(c)
                c.started = time.monotonic()
                lead = c._new_agent(task.objective, role="lead")
                c.root_id = lead.id
                impl_files, test_files = request["fixed_file_assignments"]
                implementer = c._new_agent(experiment.IMPLEMENT, lead, files=impl_files, fixed_worker_number=1)
                investigator = c._new_agent(experiment.INVESTIGATE, lead, files=test_files, fixed_worker_number=2)
                verifier = c._new_agent("Review program", lead, role="verifier")
                for agent in (investigator, lead, implementer, verifier):
                    for focused in (False, True):
                        ctx = c._context(agent, deliver_messages=False, focused=focused)
                        wire = canonical(OpenAIProvider._input(ctx))
                        for marker in private_strings:
                            self.assertEqual(marker in wire, agent == investigator or (verifier_has_copy and agent == verifier))
                        for marker in withheld:
                            self.assertNotIn(marker, wire)
                        if agent != investigator:
                            self.assertNotIn("checks refusal leaves external repairs", wire)
                for marker in private_strings:
                    self.assertNotIn(marker, canonical(store.events()))
            finally:
                for runner in c.runners.values():
                    runner.cancel()
                await asyncio.gather(*c.runners.values(), return_exceptions=True)
                store.close()

    async def test_timing_uses_delivery_before_model_call_and_actual_edits(self):
        def event(kind, actor, **payload):
            return dict(event_type=kind, agent_id=actor, payload=payload)

        def write(changed, digest):
            return event("TOOL_COMPLETED", "impl", tool="edit_file",
                         result=dict(path="todo_store.py", changed=changed, sha256=digest))

        agents = [dict(objective=trial.INVESTIGATE, id="test", role="worker"),
                  dict(objective=trial.IMPLEMENT, id="impl", role="worker")]
        record = {"from": "test", "to": "impl", "id": "m", "message": "Reproduction"}
        events = [event("MESSAGE_SENT", "test", record=record), event("MESSAGES_DELIVERED", "other", ids=["m"]),
                  event("MODEL_REQUESTED", "impl"), write(False, "old"), event("MESSAGES_DELIVERED", "impl", ids=["m"]),
                  write(True, "partial"), event("MODEL_REQUESTED", "impl"), write(True, "final"),
                  event("TOOL_COMPLETED", "test", tool="write_file",
                        result=dict(path="test_damage.py", changed=True))]
        result = trial.timing(events, agents, "final")
        first, last = result["implementation_writes"]
        self.assertFalse(first["matches_final"])
        self.assertTrue(last["matches_final"])
        self.assertEqual(first["direct_messages_delivered_before_request"], [])
        self.assertEqual(last["direct_messages_delivered_before_request"], ["m"])
        self.assertEqual(result["direct_messages"]["m"]["delivered"], 5)
        self.assertEqual(result["regression_test_writes"], [9])
        rendered = trial.report(dict(peer_timing=result, status="completed", verified=True, host_passed=True))
        self.assertIn("delivered at 5", rendered)
        self.assertIn("first saved the regression test at event 9", rendered)
