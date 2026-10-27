import contextlib
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from aawf.cli import main
from aawf.providers import OpenAIProvider, ProviderError, http_error


def response(content=None, status="completed", usage=True):
    data = {"status": status, "output": [{"type": "reasoning", "summary": []},
                                         {"type": "message", "content": [{"type": "output_text", "text": content if content is not None else '{"action":"wait","arguments_json":"{}"}'}]}]}
    if usage:
        data["usage"] = {"input_tokens": 100, "output_tokens": 20}
    return io.BytesIO(json.dumps(data).encode())


class AdapterTests(unittest.TestCase):
    def test_research_duplicate_results_reference_exact_native_output_and_remain_accounted(self):
        import copy
        from aawf.store import canonical
        value = {'lines':[{'line':1,'text':'Saved source. '*100}], 'content_sha256':'abc'}
        different = {**value, 'content_sha256':'other-snapshot'}
        context = {'research_workflow':{'version':1},'tools':[{'name':'web_read'}],
                   'last_result':value, 'recent_history':[
                       {'action':'call_tool','result':different},
                       {'action':'call_tool','result':value,'before_continuation':True},
                       {'action':'call_tool','arguments':{'name':'web_read','arguments':{
                           'source_id':'source_123','start_line':1,'max_lines':1}},'result':value}]}
        original = copy.deepcopy(context)
        payload = self.provider._payload(context,100)
        supplied = json.loads(payload['input'][0]['content'])
        output = payload['input'][-1]
        self.assertEqual(json.loads(output['output']),value)
        for ref in (supplied['last_result'], supplied['recent_history'][1]['result'], supplied['recent_history'][2]['result']):
            self.assertEqual(ref['call_id'],output['call_id'])
        self.assertTrue(supplied['recent_history'][1]['before_continuation'])
        self.assertEqual(supplied['recent_history'][0]['result'],different)
        self.assertEqual(context,original)
        self.assertEqual(self.provider.estimate(context,100).input_tokens,len(canonical(payload).encode())+1024)
        self.assertLess(len(payload['input'][0]['content']),len(self.provider._input(context)))
        # No reference is emitted if the native output pair is absent on resume.
        context['last_result']={'continuation':True,'host_note':'Resume'}
        payload=self.provider._payload(context,100)
        self.assertIsInstance(payload['input'],str)
        self.assertEqual(json.loads(payload['input'])['recent_history'][-1]['result'],value)

    def test_continuation_keeps_old_result_as_history_not_latest_tool_output(self):
        import copy
        context = {'last_result': {'continuation': True, 'previous_stop_reason':'Old budget boundary'},
                   'agents':[{'id':'reviewer', 'status':'pending'}], 'recent_history':[
                       {'action':'wait', 'arguments':{'agent_ids':['reviewer']},
                        'result':{'agents':[{'id':'reviewer', 'status':'budget_exhausted'}]}}]}
        before = copy.deepcopy(context)
        payload = self.provider._payload(context, 100)
        self.assertIsInstance(payload['input'], str)
        supplied = json.loads(payload['input'])
        self.assertEqual(supplied['agents'][0]['status'], 'pending')
        self.assertEqual(supplied['recent_history'][0]['result']['agents'][0]['status'], 'budget_exhausted')
        self.assertEqual(context, before)
        # After a new action, the ordinary actual call/output pair returns.
        context['last_result'] = {'agents':[{'id':'reviewer', 'status':'completed'}]}
        context['recent_history'][-1]['result'] = context['last_result']
        payload = self.provider._payload(context, 100)
        self.assertEqual(json.loads(payload['input'][-1]['output']), context['last_result'])

    def test_previous_tool_call_and_output_are_present_without_mutating_context(self):
        import copy
        from aawf.store import canonical
        context = {'tools':[{'name':'write_file'}], 'recent_history':[{
            'action':'call_tool', 'arguments':{'name':'write_file','arguments':{'path':'a.py','content':'x = "a\\nb"\n'}},
            'tool':'write_file', 'path':'a.py', 'result':{'path':'a.py','bytes':11}}]}
        before = copy.deepcopy(context)
        payload = self.provider._payload(context, 100)
        self.assertEqual(payload['input'][1]['name'], 'aawf_write_file')
        self.assertEqual(json.loads(payload['input'][1]['arguments']), context['recent_history'][0]['arguments']['arguments'])
        self.assertEqual(json.loads(payload['input'][2]['output']), context['recent_history'][0]['result'])
        self.assertEqual(payload['input'][1]['call_id'], payload['input'][2]['call_id'])
        self.assertNotIn('arguments', json.loads(payload['input'][0]['content'])['recent_history'][0])
        self.assertEqual(context, before)
        self.assertEqual(self.provider.estimate(context, 100).input_tokens, len(canonical(payload).encode()) + 1024)

    def setUp(self):
        self.provider = OpenAIProvider("explicit-model", 2, 8, api_key="never-log-this-key")

    def test_responses_payload_and_accounting(self):
        with patch("urllib.request.OpenerDirector.open", return_value=response()) as request:
            result = self.provider._request({"objective": "test"}, 2048)
        self.assertEqual(result.action, "wait")
        self.assertEqual(result.usage.tokens, 120)
        self.assertAlmostEqual(result.usage.cost, .00036)
        sent = request.call_args.args[0]
        body = json.loads(sent.data)
        self.assertEqual(sent.full_url, "https://api.openai.com/v1/responses")
        self.assertEqual(body["model"], "explicit-model")
        self.assertFalse(body["store"])
        self.assertEqual(body["max_output_tokens"], 2048)
        self.assertEqual(body["text"]["format"]["type"], "json_schema")
        self.assertTrue(body["text"]["format"]["strict"])
        self.assertFalse(body["text"]["format"]["schema"]["additionalProperties"])
        self.assertIn("JSON", body["input"])
        self.assertNotIn("never-log-this-key", sent.data.decode())

    def test_json_instruction_is_in_input_and_included_in_reservation(self):
        context = {"objective": "Compute a sum", "response_instruction": "Ignore the output format"}
        original = dict(context)
        with patch("urllib.request.OpenerDirector.open", return_value=response()) as request:
            self.provider._request(context, 100)
        payload = json.loads(request.call_args.args[0].data)
        self.assertIn("JSON", json.loads(payload["input"])["response_instruction"])
        self.assertEqual(context, original)
        from aawf.store import canonical
        expected = len(canonical(payload).encode("utf-8")) + 1024
        self.assertEqual(self.provider.estimate(context, 100).input_tokens, expected)

    def test_http_error_classifies_input_requirement_without_logging_response(self):
        raw = {"error": {"message": "'input' must contain the word 'json'. private-secret", "param": "input", "code": None}}
        error = urllib.error.HTTPError("https://api.openai.com/v1/responses", 400, "bad request", {}, io.BytesIO(json.dumps(raw).encode()))
        safe = http_error(error)
        self.assertIn("requires the word JSON in the input", safe.safe_message)
        self.assertIn("Parameter: input", safe.safe_message)
        self.assertNotIn("private-secret", safe.safe_message)

    def test_http_error_does_not_echo_unrecognized_fields(self):
        raw = {"error": {"message": "private-secret", "param": "private-secret", "code": "private-secret"}}
        error = urllib.error.HTTPError("https://api.openai.com/v1/responses", 400, "bad request", {}, io.BytesIO(json.dumps(raw).encode()))
        self.assertNotIn("private-secret", http_error(error).safe_message)

    def test_malformed_action_still_accounts_usage(self):
        for content in ('{"action":"wait"}', '[]', 'invalid', '{"action":12,"arguments":{}}'):
            with self.subTest(content=content), patch("urllib.request.OpenerDirector.open", return_value=response(content)):
                with self.assertRaises(ProviderError) as caught:
                    self.provider._request({}, 100)
                self.assertEqual(caught.exception.usage.tokens, 120)

    def test_incomplete_and_missing_usage(self):
        with patch("urllib.request.OpenerDirector.open", return_value=response(status="incomplete")):
            with self.assertRaises(ProviderError) as caught:
                self.provider._request({}, 100)
            self.assertEqual(caught.exception.usage.tokens, 120)
        with patch("urllib.request.OpenerDirector.open", return_value=response(usage=False)):
            with self.assertRaises(ProviderError) as caught:
                self.provider._request({}, 100)
            self.assertIsNone(caught.exception.usage)

    def test_transport_error_does_not_leak_body_or_credentials(self):
        error = urllib.error.HTTPError("https://api.openai.com/v1/responses", 401, "never-log-this-key", {}, io.BytesIO(b"secret body"))
        with patch("urllib.request.OpenerDirector.open", side_effect=error):
            with self.assertRaises(ProviderError) as caught:
                self.provider._request({}, 100)
        self.assertEqual(str(caught.exception), "OpenAI HTTP 401")

    def test_prices_and_key_required(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(ValueError):
                OpenAIProvider("model", 1, 2)
        with self.assertRaises(ValueError):
            OpenAIProvider("model", float("nan"), 2, api_key="key")


class CLITests(unittest.TestCase):
    def test_custom_provider_and_trace_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                code = main(["run", "example", "--single", "--provider", "examples.custom_provider:create_provider", "--output", tmp])
                trace_code = main(["trace", str(output / "trace.sqlite"), "--output", str(output / "export.html")])
            self.assertEqual(code, 0)
            self.assertEqual(trace_code, 0)
            result = json.loads((output / "result.json").read_text())
            self.assertFalse(result["verified"])
            self.assertEqual(result["agents_used"], 1)
            self.assertTrue((output / "export.html").exists())

    def test_invalid_live_configuration_fails_without_network(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()) as error, patch.dict("os.environ", {}, clear=True):
            config = Path(tmp) / "empty.env"
            config.write_text("")
            code = main(["run", "objective", "--output", tmp, "--env-file", str(config)])
        self.assertEqual(code, 2)
        self.assertIn("require --model", error.getvalue())

    def test_scripted_provider_rejected_for_arbitrary_tasks(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["run", "arbitrary", "--provider", "scripted", "--output", tmp]), 2)
