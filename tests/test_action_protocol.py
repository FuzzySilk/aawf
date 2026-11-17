import copy
import io
import json
import tempfile
import unittest
import urllib.error
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aawf.models import Budget, Features, Task
from aawf.providers import OpenAIProvider, ProviderError
from aawf.runtime import Controller
from aawf.store import Store
from aawf.tools import Registry, Tool


def input_context(data):
    value = json.loads(data)["input"]
    return json.loads(value[0]["content"] if isinstance(value, list) else value)


def wire(action="wait", arguments=None):
    return json.dumps({"action": action, "arguments_json": json.dumps(arguments or {})})


def response(text=None, **overrides):
    return {"status": "completed", "usage": {"input_tokens": 100, "output_tokens": 20,
            "output_tokens_details": {"reasoning_tokens": 10}}, "output": [
            {"type": "reasoning", "summary": [{"text": "private-reasoning"}]},
            {"type": "message", "phase": "final_answer", "content": [
                {"type": "output_text", "text": wire() if text is None else text}]}], **overrides}


class ProtocolTests(unittest.TestCase):
    def test_native_code_operations_preserve_backslashes_quotes_and_newlines(self):
        source = 'text = "a\\nb"\npattern = r"\\b\\w+\\b"\n# Unicode: Straße\n'
        for name, parameters in [('write_file', dict(path='app.py', content=source)),
                                 ('read_file', dict(path='app.py')), ('list_files', {}),
                                 ('edit_file', dict(path='app.py', old_text=source, new_text=source + '# fixed\n'))]:
            data = response()
            data['output'] = [dict(type='function_call', name='aawf_' + name, arguments=json.dumps(parameters), status='completed', call_id='call_1')]
            decision = self.provider._parse_response(data)
            self.assertEqual(decision.arguments, {'name': name, 'arguments': parameters})
            self.assertEqual(decision.usage.tokens, 120)
            self.assertEqual(decision.diagnostics['native_function_call_count'], 1)

    def test_native_operations_reject_mixed_duplicate_invalid_and_incomplete(self):
        call = dict(type='function_call', name='aawf_write_file', arguments=json.dumps(dict(path='app.py', content='private-code')))
        for output, category in [([call, call], 'multiple_action_candidates'),
                                 ([call, response()['output'][1]], 'multiple_action_candidates'),
                                 ([{**call, 'name':'shell'}], 'invalid_file_function'),
                                 ([{**call, 'arguments':'{}'}], 'file_function_keys'),
                                 ([{**call, 'arguments':json.dumps(dict(path='app.py',content=3))}], 'file_function_argument_type')]:
            with self.subTest(category=category):
                self.rejected(response(output=output), category)
        self.rejected(response(output=[call], status='incomplete', incomplete_details={'reason':'max_output_tokens'}), 'response_not_completed')
        self.rejected(response(output=[{**call, 'arguments':'{"path":'}]), 'json_decoding')

    def test_only_advertised_file_functions_are_in_request_and_cost_estimate(self):
        payload = self.provider._payload({'tools':[{'name':'read_file'}]}, 100)
        self.assertEqual([f['name'] for f in payload['tools']], ['aawf_read_file', 'aawf_publish_artifact', 'aawf_read_artifacts', 'aawf_action'])
        payload = self.provider._payload({'tools':[]}, 100)
        self.assertEqual([f['name'] for f in payload['tools']], ['aawf_publish_artifact', 'aawf_read_artifacts', 'aawf_action'])
        payload = self.provider._payload({'tools':[{'name':'write_file'}]}, 100)
        self.assertEqual([f['name'] for f in payload['tools']], ['aawf_write_file', 'aawf_publish_artifact', 'aawf_read_artifacts', 'aawf_action'])
        self.assertFalse(payload['parallel_tool_calls'])
        self.assertTrue(payload['tools'][0]['strict'])
        self.assertFalse(payload['tools'][0]['parameters']['additionalProperties'])
    def test_native_general_actions_remain_strict_and_accounted(self):
        data = response(output=[dict(type='function_call', name='aawf_action', arguments=wire('wait'))])
        self.assertEqual(self.provider._parse_response(data).action, 'wait')
        data['output'][0]['arguments'] = wire('call_tool', {'name':'write_file','arguments':{}})
        self.rejected(data, 'file_function_keys')
        data['output'][0]['arguments'] = json.dumps({'action':'wait','arguments_json':'invalid private data'})
        self.rejected(data, 'json_decoding')

    def test_general_wrapper_uses_identical_native_validation_without_executing(self):
        source = 'text = "a\\nb"\n# Unicode: Straße\n'
        args = {'name': 'write_file', 'arguments': {'path': 'app.py', 'content': source}}
        data = response(output=[dict(type='function_call', name='aawf_action', arguments=wire('call_tool', args))])
        normalized = self.provider._parse_response(data)
        native = self.provider._parse_response(response(output=[dict(type='function_call', name='aawf_write_file', arguments=json.dumps(args['arguments']))]))
        self.assertEqual(normalized.arguments, native.arguments)
        self.assertEqual(normalized.usage, native.usage)
        self.assertEqual(normalized.diagnostics['normalized_native_tool_call'], 'write_file')
        for parameters, category in [({}, 'file_function_keys'), ({'path': 'app.py', 'content': 3}, 'file_function_argument_type'),
                ({'path': 'app.py', 'content': source, 'extra': True}, 'file_function_keys')]:
            data['output'][0]['arguments'] = wire('call_tool', {'name': 'write_file', 'arguments': parameters})
            self.rejected(data, category)
        data['output'][0]['arguments'] = wire('call_tool', {**args, 'extra': True})
        self.rejected(data, 'file_function_keys')

    def setUp(self):
        self.provider = OpenAIProvider("test-model", 2, 8, api_key="private-key")

    def rejected(self, data, category):
        with self.assertRaises(ProviderError) as caught:
            self.provider._parse_response(data)
        error = caught.exception
        self.assertEqual(error.diagnostics["envelope_failure_category"], category)
        self.assertNotIn("private", json.dumps(error.diagnostics))
        self.assertNotIn("private", error.safe_message)
        if category != "missing_or_invalid_usage":
            self.assertEqual(error.usage.tokens, 120)
        return error

    def test_valid_envelope_and_structured_arguments(self):
        args = {"type": "report", "title": "result", "content": {"rows": [1, None, True, "text"], "arbitrary_key": {"value": 2}}}
        decision = self.provider._parse_response(response(wire("publish_artifact", args)))
        self.assertEqual(decision.arguments, args)
        self.assertEqual(decision.usage.tokens, 120)
        self.assertEqual(decision.usage.reasoning_tokens, 10)
        self.assertAlmostEqual(decision.usage.cost, .00036)  # No double charge for reasoning.

    def test_empty_completed_responses(self):
        for data in (response(""), response("  "), response(output=[]), response(output=[{"type": "reasoning"}])):
            error = self.rejected(data, "empty_output_text")
            self.assertEqual(error.diagnostics["response_status"], "completed")
            self.assertTrue(error.retryable)

    def test_envelope_schema_and_argument_types(self):
        cases = [([], "envelope_not_object"), ({"action": "wait"}, "envelope_keys"),
                 ({"action": "wait", "arguments": {}}, "envelope_keys"),
                 ({"action": "wait", "arguments_json": "{}", "private-extra": 1}, "envelope_keys"),
                 ({"action": 1, "arguments_json": "{}"}, "action_type"),
                 ({"action": "private-unknown", "arguments_json": "{}"}, "unknown_action"),
                 ({"action": "wait", "arguments_json": {}}, "arguments_json_type"),
                 ({"action": "wait", "arguments_json": "[]"}, "arguments_not_object"),
                 ({"action": "wait", "arguments_json": "null"}, "arguments_not_object")]
        for value, category in cases:
            with self.subTest(category=category, value=value):
                self.rejected(response(json.dumps(value)), category)

    def test_json_failure_categories_and_secret_sanitization(self):
        for value, category in [('private-content', 'envelope:syntax'),
                ('{"action":"wait","action":"private-value","arguments_json":"{}"}', 'envelope:duplicate_keys'),
                (json.dumps({"action": "wait", "arguments_json": '{"a":NaN}'}), 'arguments:nonfinite_number'),
                (json.dumps({"action": "wait", "arguments_json": '{"a":1e999}'}), 'arguments:nonfinite_number'),
                (json.dumps({"action": "wait", "arguments_json": '{"a":1,"a":2}'}), 'arguments:duplicate_keys'),
                (json.dumps({"action": "wait", "arguments_json": 'private-content'}), 'arguments:syntax'),
                (json.dumps({"action": "wait", "arguments_json": '{"a":"\\ud800"}'}), 'arguments:invalid_encoding')]:
            with self.subTest(category=category):
                error = self.rejected(response(value), "json_decoding")
                self.assertEqual(error.diagnostics["json_failure_category"], category)

    def test_unexpected_content_is_rejected_without_losing_usage(self):
        for item in (None, [], "private-text", {"type": "private-type"},
                {"type": "message", "content": None},
                {"type": "message", "content": [None]},
                {"type": "message", "content": [{"type": "output_text", "text": 3}]},
                {"type": "message", "phase": "private-phase", "content": []},
                {"type": "message", "content": [{"type": "private-part"}]}):
            with self.subTest(item=item):
                data = response()
                data["output"].append(item)
                self.rejected(data, "unexpected_content")

    def test_commentary_is_not_an_action_or_concatenated_with_final(self):
        data = response(wire("read_workspace"))
        data["output"].insert(0, {"type": "message", "phase": "commentary", "content": [
            {"type": "output_text", "text": wire("call_tool", {"name": "private-side-effect"})}]})
        result = self.provider._parse_response(data)
        self.assertEqual(result.action, "read_workspace")
        self.assertEqual(result.diagnostics["output_text_part_count"], 2)
        self.assertEqual(result.diagnostics["commentary_text_part_count"], 1)
        self.assertEqual(result.diagnostics["candidate_text_part_count"], 1)
        data["output"] = data["output"][:1]
        self.rejected(data, "empty_output_text")

    def test_legacy_phase_and_ambiguous_multiple_actions(self):
        data = response()
        del data["output"][1]["phase"]
        self.assertEqual(self.provider._parse_response(data).action, "wait")
        data["output"].append(copy.deepcopy(data["output"][1]))
        self.assertEqual(self.provider._parse_response(data).diagnostics["duplicate_action_message_count"], 1)
        data["output"][2]["content"][0]["text"] = wire("read_workspace")
        self.rejected(data, "multiple_action_messages")
        data = response()
        data["output"][1]["content"] *= 2
        self.rejected(data, "json_decoding")
        data = response()
        text = wire("read_workspace")
        data["output"][1]["content"] = [{"type": "output_text", "text": text[:15]},
                                          {"type": "output_text", "text": text[15:]}]
        self.assertEqual(self.provider._parse_response(data).action, "read_workspace")

    def test_incomplete_and_refusal_are_not_executed(self):
        error = self.rejected(response(status="incomplete", incomplete_details={"reason": "max_output_tokens"}), "response_not_completed")
        self.assertTrue(error.retryable)
        self.assertEqual(error.diagnostics["incomplete_reason"], "max_output_tokens")
        self.assertEqual(error.diagnostics["usage"]["reasoning_tokens"], 10)
        for reason in ("content_filter", "private-reason"):
            error = self.rejected(response(status="incomplete", incomplete_details={"reason": reason}), "response_not_completed")
            self.assertFalse(error.retryable)
        data = response()
        data["output"][1]["content"] = [{"type": "refusal", "refusal": "private-text"}]
        self.assertFalse(self.rejected(data, "refusal").retryable)
        self.assertFalse(self.rejected(response(status="failed"), "response_not_completed").retryable)

    def test_invalid_usage_is_conservative_and_bad_reasoning_metadata_does_not_lose_billing(self):
        for usage in (None, {}, {"input_tokens": True, "output_tokens": 20},
                      {"input_tokens": -1, "output_tokens": 20}, {"input_tokens": 100, "output_tokens": "private"}):
            error = self.rejected(response(usage=usage), "missing_or_invalid_usage")
            self.assertIsNone(error.usage)
            self.assertFalse(error.retryable)
        data = response()
        data["usage"]["output_tokens_details"]["reasoning_tokens"] = "private-invalid"
        result = self.provider._parse_response(data)
        self.assertEqual(result.usage.tokens, 120)
        self.assertIsNone(result.usage.reasoning_tokens)

    def test_reasoning_is_opt_in_without_model_assumptions(self):
        self.assertNotIn("reasoning", self.provider._payload({}, 100))
        other = OpenAIProvider("another-model", 2, 8, api_key="private-key", reasoning_effort="low")
        self.assertEqual(other._payload({}, 100)["reasoning"], {"effort": "low"})
        with self.assertRaises(ValueError):
            OpenAIProvider("another-model", 2, 8, api_key="private-key", reasoning_effort="private-invalid")


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "trace.sqlite")
        self.provider = OpenAIProvider("test-model", 2, 8, api_key="private-key")
        self.budget = Budget(max_steps_per_agent=8, max_action_retries=1)

    async def asyncTearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def controller(self, budget=None, tools=None):
        task = Task("test", budget=budget or self.budget, features=Features(mode="single", verification=False), require_verification=False)
        return Controller(task, self.provider, self.store, tools=tools)

    async def run_responses(self, controller, replies):
        def transport(request, timeout):
            reply = next(replies)
            return io.BytesIO(json.dumps(reply).encode())
        with patch("urllib.request.OpenerDirector.open", side_effect=transport) as request:
            result = await controller.run()
        self.assertTrue(self.store.verify_integrity())
        return result, request

    async def test_recovery_never_reexecutes_prior_side_effect_and_accounts_every_attempt(self):
        calls = []
        tools = Registry([Tool("append", "test side effect", lambda: calls.append("written"))])
        controller = self.controller(tools=tools)
        def replies():
            yield response("private-malformed")
            duplicate = response(wire("call_tool", {"name": "append", "arguments": {}}))
            duplicate["output"].append(copy.deepcopy(duplicate["output"][1]))
            yield duplicate
            yield response("private-malformed")
            yield response(wire("publish_artifact", {"type": "summary", "title": "result", "content": "done"}))
            artifact = controller.agents[controller.root_id].last_result["id"]
            yield response(wire("complete_agent", {"summary": "done", "artifacts": [artifact]}))
        result, request = await self.run_responses(controller, replies())
        self.assertEqual(result.status, "completed")
        self.assertEqual(request.call_count, 5)
        self.assertEqual(calls, ["written"])
        self.assertEqual(result.cost["total_tokens"], 600)
        self.assertAlmostEqual(result.cost["external_cost"], .0018)
        self.assertEqual(result.cost["model_cost"], result.cost["external_cost"])
        self.assertEqual(result.cost["uncertain_calls"], 0)
        contexts = [input_context(c.args[0].data) for c in request.call_args_list]
        self.assertIn("protocol_recovery", contexts[1])
        self.assertNotIn("protocol_recovery", contexts[2])
        self.assertEqual(contexts[3]["recent_history"][0]["action"], "call_tool")
        self.assertLess(contexts[1]["budget"]["remaining_tokens"], contexts[0]["budget"]["remaining_tokens"])
        self.assertNotIn("private", json.dumps(self.store.events(controller.id)))

    async def test_failed_recovery_is_bounded_and_charged(self):
        result, request = await self.run_responses(self.controller(), iter([response("")] * 5))
        self.assertEqual(result.status, "failed")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(result.cost["total_tokens"], 240)
        self.assertAlmostEqual(result.cost["external_cost"], .00072)
        self.assertFalse(any(e["event_type"] == "ACTION_REQUESTED" for e in self.store.events(result.task_id)))

    async def test_normalized_write_is_not_reexecuted_during_later_recovery(self):
        writes = []
        controller = self.controller(tools=Registry([Tool('write_file', 'Fixture writer',
            lambda path, content: writes.append((path, content)))]))
        def replies():
            yield response(output=[dict(type='function_call', name='aawf_action', arguments=wire('call_tool',
                {'name': 'write_file', 'arguments': {'path': 'app.py', 'content': 'value=1\n'}}))])
            yield response('malformed')
            yield response(wire('publish_artifact', {'type': 'summary', 'title': 'Done', 'content': 'Saved'}))
            artifact = controller.agents[controller.root_id].last_result['id']
            yield response(wire('complete_agent', {'summary': 'Done', 'artifacts': [artifact]}))
        result, request = await self.run_responses(controller, replies())
        self.assertEqual(result.status, 'completed')
        self.assertEqual(request.call_count, 4)
        self.assertEqual(writes, [('app.py', 'value=1\n')])
        self.assertEqual(result.cost['tool_calls'], 1)
        self.assertEqual(result.cost['total_tokens'], 480)
        self.assertEqual(result.cost['uncertain_calls'], 0)

    async def test_recovery_preserves_consumed_inbox_messages(self):
        controller = self.controller()
        original = controller._new_agent

        def create(*args, **kwargs):
            agent = original(*args, **kwargs)
            controller.mailboxes[agent.id].append({"id": "message_test", "message": "retain this evidence"})
            return agent

        with patch.object(controller, "_new_agent", side_effect=create):
            result, request = await self.run_responses(controller, iter([
                response(""), response(wire("report_blocker", {"reason": "stopped"}))]))
        contexts = [input_context(c.args[0].data) for c in request.call_args_list]
        self.assertEqual(contexts[0]["messages"], contexts[1]["messages"])
        self.assertEqual(len(contexts[1]["messages"]), 1)
        self.assertEqual(result.cost["total_tokens"], 240)

    async def test_disabled_recovery_and_step_limit(self):
        for budget in (replace(self.budget, max_action_retries=0), replace(self.budget, max_steps_per_agent=1)):
            result, request = await self.run_responses(self.controller(budget), iter([response("")] * 3))
            self.assertEqual(request.call_count, 1)
            self.assertEqual(result.cost["total_tokens"], 120)

    async def test_recovery_respects_shared_token_and_cost_reservations(self):
        # Keep the actual transport/parser; a small deterministic reservation lets
        # us exhaust each budget independently on attempt two.
        from aawf.providers import Usage
        for budget in (replace(self.budget, max_tokens=300), replace(self.budget, max_external_cost=.001)):
            with patch.object(self.provider, "estimate", return_value=Usage(100, 100, .0008)):
                result, request = await self.run_responses(self.controller(budget), iter([response("")] * 3))
            self.assertEqual(request.call_count, 1)
            self.assertEqual(result.status, "paused")
            self.assertEqual(result.cost["total_tokens"], 120)
            self.assertAlmostEqual(result.cost["external_cost"], .00036)
            self.assertFalse(result.cost["budget_overrun"])

    async def test_incomplete_can_recover_but_never_executes_partial_action(self):
        calls = []
        controller = self.controller(tools=Registry([Tool("append", "test", lambda: calls.append(1))]))
        replies = [response(wire("call_tool", {"name": "append"}), status="incomplete", incomplete_details={"reason": "max_output_tokens"}),
                   response(wire("report_blocker", {"reason": "stopped"}))]
        result, request = await self.run_responses(controller, iter(replies))
        self.assertEqual(result.status, "blocked")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(calls, [])
        self.assertEqual(result.cost["total_tokens"], 240)

    async def test_unknown_usage_charges_reservation_without_retry(self):
        controller = self.controller()
        result, request = await self.run_responses(controller, iter([response(usage=None)]))
        requested = next(e for e in self.store.events(controller.id) if e["event_type"] == "MODEL_REQUESTED")
        self.assertEqual(request.call_count, 1)
        self.assertEqual(result.cost["total_tokens"], requested["payload"]["reserved_tokens"])
        self.assertEqual(result.cost["uncertain_calls"], 1)

    async def test_usage_overrun_stops_recovery_and_preserves_diagnostics(self):
        from aawf.providers import Usage
        with patch.object(self.provider, "estimate", return_value=Usage(1, 1, .00001)):
            result, request = await self.run_responses(self.controller(), iter([response("")] * 3))
        self.assertEqual(request.call_count, 1)
        self.assertEqual(result.cost["total_tokens"], 120)
        self.assertAlmostEqual(result.cost["model_cost"], .00036)
        self.assertTrue(result.cost["budget_overrun"])
        self.assertTrue(any(e["event_type"] == "MODEL_FAILED" for e in self.store.events(result.task_id)))

    async def test_valid_envelope_does_not_bypass_host_argument_validation(self):
        controller = self.controller(replace(self.budget, max_steps_per_agent=2))
        result, request = await self.run_responses(controller, iter([
            response(wire("publish_artifact", {"type": "report", "title": 99, "content": "private-contents"})),
            response(wire("report_blocker", {"reason": "stopped"}))]))
        self.assertEqual(result.status, "blocked")
        self.assertEqual(self.store.records(controller.id, "artifact"), [])
        self.assertTrue(any(e["event_type"] == "ACTION_REJECTED" for e in self.store.events(controller.id)))
        self.assertFalse(any(e["event_type"] == "MODEL_RECOVERY_SCHEDULED" for e in self.store.events(controller.id)))

    async def test_unsupported_reasoning_error_is_not_retried(self):
        error = urllib.error.HTTPError("https://api.openai.com/v1/responses", 400, "private", {},
            io.BytesIO(json.dumps({"error": {"param": "reasoning.effort", "code": "unsupported_value", "message": "private"}}).encode()))
        with patch("urllib.request.OpenerDirector.open", side_effect=error) as request:
            result = await self.controller().run()
        self.assertEqual(request.call_count, 1)
        self.assertIn("reasoning.effort", result.answer_or_artifact["summary"])
        self.assertNotIn("private", json.dumps(result.to_dict()))

    async def test_broadcast_alone_gives_feedback_without_spawning(self):
        controller = self.controller()
        result, request = await self.run_responses(controller, iter([
            response(wire("broadcast", {"message": "starting"})),
            response(wire("report_blocker", {"reason": "stopped"}))]))
        context = input_context(request.call_args_list[1].args[0].data)
        self.assertEqual(context["last_result"]["recipient_count"], 0)
        self.assertEqual(result.agents_used, 1)
        self.assertTrue(any(e["event_type"] == "BROADCAST_NO_RECIPIENTS" for e in self.store.events(controller.id)))

    def test_retry_limit_validation(self):
        for retries in (-1, 6, True, 1.5):
            with self.assertRaises(ValueError):
                replace(self.budget, max_action_retries=retries)
