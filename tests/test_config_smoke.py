import contextlib
import io
import json
import os
import tempfile
import unittest
import urllib.error
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from aawf.cli import main, provider_factory
from aawf.config import openai_settings, read_env


def encode_decision(decision):
    return json.dumps({"action": decision["action"], "arguments_json": json.dumps(decision["arguments"])})


def decode_decision(value):
    wire = json.loads(value)
    return {"action": wire["action"], "arguments": json.loads(wire["arguments_json"])}


class ConfigAndSmokeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)
        self.config = self.path / ".env"
        self.secret = "sk-test-only-secret-never-use"
        self.config.write_text(f"OPENAI_API_KEY={self.secret}\nAAWF_MODEL=test-model\nAAWF_INPUT_PRICE=0.75\nAAWF_OUTPUT_PRICE=4.5\n", encoding="utf-8")
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def args(self, **values):
        return Namespace(**{"env_file": self.config, "model": None, "input_price": None,
                            "output_price": None, "provider": "openai", **values})

    def command(self, *extra):
        output = io.StringIO()
        error = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            code = main(["smoke", "--env-file", str(self.config), "--output", str(self.path / "run"), *extra])
        rendered = output.getvalue() + error.getvalue()
        self.assertNotIn(self.secret, rendered)
        return code, rendered

    def test_literal_quotes_comments_bom_and_no_environment_mutation(self):
        self.config.write_text('\ufeffexport OPENAI_API_KEY="literal-$HOME-$(echo)" # comment\nAAWF_MODEL=sample # comment\nAAWF_INPUT_PRICE=1\nAAWF_OUTPUT_PRICE=2\nUNRELATED=ignore\n', encoding="utf-8")
        result = read_env(self.config)
        self.assertEqual(result["OPENAI_API_KEY"], "literal-$HOME-$(echo)")
        self.assertEqual(result["AAWF_MODEL"], "sample")
        self.assertNotIn("UNRELATED", result)
        self.assertNotIn("OPENAI_API_KEY", os.environ)

    def test_shell_over_file_cli_over_shell(self):
        os.environ.update(OPENAI_API_KEY="env-key", AAWF_MODEL="env-model", AAWF_INPUT_PRICE="1", AAWF_OUTPUT_PRICE="2")
        result = openai_settings(self.args(model="cli-model", input_price=3, output_price=4))
        self.assertEqual(result, {"api_key": "env-key", "model": "cli-model", "input_price": 3, "output_price": 4})
        self.assertEqual(openai_settings(self.args())["model"], "env-model")

    def test_model_override_needs_matching_price_overrides(self):
        with self.assertRaisesRegex(ValueError, "Changing the configured model"):
            openai_settings(self.args(model="other-model"))

    def test_reasoning_setting_precedence_and_omission(self):
        self.assertNotIn("reasoning_effort", openai_settings(self.args()))
        with self.config.open("a") as config:
            config.write("AAWF_REASONING_EFFORT=low\n")
        self.assertEqual(openai_settings(self.args())["reasoning_effort"], "low")
        os.environ["AAWF_REASONING_EFFORT"] = "medium"
        self.assertEqual(openai_settings(self.args())["reasoning_effort"], "medium")
        self.assertEqual(openai_settings(self.args(reasoning_effort="none"))["reasoning_effort"], "none")
        os.environ["AAWF_REASONING_EFFORT"] = self.secret
        self.assertEqual(self.command("--check-only")[0], 2)

    def test_invalid_file_and_prices_do_not_expose_values(self):
        for content in (self.secret, f'OPENAI_API_KEY="{self.secret}', "AAWF_MODEL=a\nAAWF_MODEL=b"):
            self.config.write_text(content)
            code, rendered = self.command("--check-only")
            self.assertEqual(code, 2)
            self.assertNotIn(self.secret, rendered)
        for price in ("nan", "inf", "-1", "0", self.secret):
            self.config.write_text(f"OPENAI_API_KEY={self.secret}\nAAWF_MODEL=model\nAAWF_INPUT_PRICE={price}\nAAWF_OUTPUT_PRICE=1")
            self.assertEqual(self.command("--check-only")[0], 2)

    def test_missing_explicit_env_is_error(self):
        with self.assertRaisesRegex(ValueError, "Environment file not found"):
            openai_settings(self.args(env_file=self.path / "missing.env"))

    def test_check_only_makes_no_network_calls_or_output_files(self):
        with patch("urllib.request.OpenerDirector.open") as transport:
            code, output = self.command("--check-only")
            transport.assert_not_called()
        self.assertEqual(code, 0)
        self.assertIn("No API request sent", output)
        self.assertFalse((self.path / "run").exists())

    def test_run_and_eval_share_dotenv_configuration(self):
        provider = provider_factory(self.args())()
        self.assertEqual(provider.model, "test-model")
        self.assertEqual(provider.input_price, .75)
        self.assertEqual(provider._key, self.secret)

    def transport(self, request, timeout):
        body = json.loads(request.data)
        self.assertNotIn(self.secret, request.data.decode())
        self.assertFalse(body["store"])
        # Reproduce the live service's JSON-mode input requirement.
        if "json" not in json.dumps(body["input"]).lower():
            raise urllib.error.HTTPError("https://api.openai.com/v1/responses", 400, "missing JSON in input", {}, io.BytesIO(b"{}"))
        value = body["input"]
        context = json.loads(value[0]["content"] if isinstance(value, list) else value)
        last = context["last_result"]
        if last is None:
            decision = {"action": "call_tool", "arguments": {"name": "read_probe", "arguments": {}}}
        elif "values" in last:
            decision = {"action": "publish_artifact", "arguments": {"type": "summary", "title": "Smoke result",
                        "content": {"sum": sum(last["values"]), "marker": last["marker"]}}}
        else:
            decision = {"action": "complete_agent", "arguments": {"summary": "Probe passed", "artifacts": [last["id"]]}}
        return io.BytesIO(json.dumps({"status": "completed", "usage": {"input_tokens": 200, "output_tokens": 100},
                                     "output": [{"type": "message", "content": [{"type": "output_text", "text": encode_decision(decision)}]}]}).encode())

    def test_smoke_exercises_real_adapter_and_controller_with_mock_http(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=self.transport) as transport:
            code, output = self.command()
        self.assertEqual(code, 0, output)
        self.assertEqual(transport.call_count, 3)
        self.assertIn("PASSED", output)
        result = json.loads((self.path / "run/result.json").read_text())
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["agents_used"], 1)
        self.assertFalse(result["verified"])
        self.assertEqual(result["cost"]["total_tokens"], 900)
        for path in (self.path / "run").glob("*"):
            self.assertNotIn(self.secret.encode(), path.read_bytes())

    def test_auth_failure_is_actionable_and_secret_free(self):
        error = urllib.error.HTTPError("https://api.openai.com/v1/responses", 401, self.secret, {}, io.BytesIO(self.secret.encode()))
        with patch("urllib.request.OpenerDirector.open", side_effect=error):
            code, output = self.command()
        self.assertEqual(code, 1)
        self.assertIn("authentication failed (401)", output)
        result = (self.path / "run/result.json").read_text()
        self.assertNotIn(self.secret, result)
        self.assertEqual(json.loads(result)["cost"]["uncertain_calls"], 1)

    def test_zero_budget_stops_before_network(self):
        with patch("urllib.request.OpenerDirector.open") as transport:
            code, output = self.command("--max-cost", "0")
            transport.assert_not_called()
        self.assertEqual(code, 1)
        self.assertIn("FAILED", output)

    def test_wrong_answer_cannot_pass_host_acceptance(self):
        def wrong(request, timeout):
            response = json.load(self.transport(request, timeout))
            decision = decode_decision(response["output"][0]["content"][0]["text"])
            if decision["action"] == "publish_artifact":
                decision["arguments"]["content"]["sum"] = 999
                response["output"][0]["content"][0]["text"] = encode_decision(decision)
            return io.BytesIO(json.dumps(response).encode())
        # Three turns reach the acceptance gate, then stop without further retries.
        with patch("urllib.request.OpenerDirector.open", side_effect=wrong):
            code, _ = self.command("--max-steps", "3")
        self.assertEqual(code, 1)
        result = json.loads((self.path / "run/result.json").read_text())
        self.assertNotEqual(result["status"], "completed")

    def test_encoded_json_gets_actionable_feedback_and_can_be_corrected(self):
        state = {"calls": 0, "candidate": None}

        def recover(request, timeout):
            state["calls"] += 1
            value = json.loads(request.data)["input"]
            context = json.loads(value[0]["content"] if isinstance(value, list) else value)
            if state["calls"] == 4:
                self.assertIn("JSON object, not a quoted JSON string", context["last_result"]["error"])
                decision = state["candidate"]
                return io.BytesIO(json.dumps({"status": "completed", "usage": {"input_tokens": 200, "output_tokens": 100},
                    "output": [{"type": "message", "content": [{"type": "output_text", "text": encode_decision(decision)}]}]}).encode())
            response = json.load(self.transport(request, timeout))
            decision = decode_decision(response["output"][0]["content"][0]["text"])
            if state["calls"] == 2:
                state["candidate"] = json.loads(json.dumps(decision))
                decision["arguments"]["content"] = json.dumps(decision["arguments"]["content"])
                response["output"][0]["content"][0]["text"] = encode_decision(decision)
            return io.BytesIO(json.dumps(response).encode())

        with patch("urllib.request.OpenerDirector.open", side_effect=recover):
            code, output = self.command()
        self.assertEqual(code, 0, output)
        self.assertEqual(state["calls"], 5)
