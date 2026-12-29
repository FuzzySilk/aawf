import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from aawf import worker_models as wm
from aawf.gui import Dashboard, ACTIVE, validate_request
from aawf.providers import ProviderError, Decision, Usage
from tests.test_exploration import ExplorationProvider
from tests.test_gui import SETTINGS
from tests.test_presets import request


def route(provider):
    return dict(provider=provider, model='test-' + provider, input_price=2, output_price=7)


class WorkerModelTests(unittest.TestCase):
    def test_settings(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            path = Path(tmp) / '.env'
            path.write_bytes(b'# keep\r\nOTHER=kept\r\nexport XAI_API_KEY=old\r\n')
            wm.save_key(path, 'xai', 'fake-token')
            wm.save_key(path, 'groq', 'fake-groq')
            self.assertTrue(path.read_bytes().startswith(b'# keep\r\nOTHER=kept\r\n'))
            self.assertEqual(wm.credential('groq', path), 'fake-groq')
            self.assertEqual(wm.credential('xai', path), 'fake-token')
            with self.assertRaises(ValueError):
                wm.save_key(path, 'groq', 'bad\nOTHER=change')
            with self.assertRaises(ValueError):
                wm.credential('anthropic', path)
            with patch.object(wm, 'request', return_value={'data':[{'id':n} for n in (
                    'fake-groq','model-b','model-a','model-a','audio-test','groq/compound')]}) as call:
                self.assertEqual(wm.discover('groq', path), ['model-a','model-b'])
                call.assert_called_once_with('groq','/v1/models','fake-groq')

    def test_large_worker_context_checks_installed_capacity(self):
        worker = wm.OllamaProvider("local", worker=True)
        metadata = {"general.architecture":"stub","stub.context_length":32768}
        reply = dict(done=True,done_reason="stop",prompt_eval_count=6000,eval_count=8,
                     message={"content":'{"action":"wait","arguments":{}}'})
        context = {"big":"x"*18000}
        with patch.object(worker,"post",side_effect=[{"model_info":metadata},reply]) as post:
            self.assertEqual(worker.generate(context,512).action,"wait")
            self.assertEqual(post.call_args.args[1]["options"]["num_ctx"],32768)
        metadata["stub.context_length"] = 16384
        with patch.object(worker,"post",return_value={"model_info":metadata}) as post:
            with self.assertRaises(ProviderError):
                worker.generate(context,512)
            post.assert_called_once()

    def test_validation(self):
        for spec in ({'3':route('groq')}, {'1':dict(route('anthropic'), api_key='no')},
                     {'1':dict(route('openai'), input_price=0)}, {'2':route('unknown')},
                     {'1':dict(route('xai'), endpoint='untrusted')}, {'1':dict(provider='ollama', model='x-cloud')}):
            with self.assertRaises(ValueError):
                validate_request(request('collaborative_swarm', worker_models=spec))
        with self.assertRaises(ValueError):
            validate_request(request('solo', worker_models={'1':route('groq')}))

    def test_no_openai_fallback_for_remote_provider(self):
        with patch.dict(os.environ, {'OPENAI_API_KEY':'sk-test-only'}):
            with self.assertRaises(ValueError):
                wm.RemoteWorker(**route('groq'))
            with self.assertRaises(ValueError):
                wm.RemoteWorker(**route('anthropic'),api_key='sk-test-only')

    def test_remote_actions_and_billing(self):
        action = dict(action='report_blocker', arguments_json='{"reason":"test"}')
        for provider in ('anthropic','groq','xai'):
            worker = wm.RemoteWorker(**route(provider), api_key='fake-token')
            if provider == 'anthropic':
                reply = dict(stop_reason='tool_use', usage=dict(input_tokens=8,cache_read_input_tokens=2,output_tokens=5),
                             content=[dict(type='tool_use', name='aawf_action', input=action)])
                blocks = reply['content']
            else:
                blocks = [dict(function=dict(name='aawf_action',arguments=json.dumps(action)))]
                reply = dict(usage=dict(prompt_tokens=10,completion_tokens=3,total_tokens=15),
                             choices=[dict(finish_reason='tool_calls',message=dict(tool_calls=blocks))])
            with patch.object(wm,'request',return_value=reply):
                result = worker._request({}, 500)
                self.assertEqual(result.arguments, {'reason':'test'})
                self.assertAlmostEqual(result.usage.cost, .000055)
                blocks.append(blocks[0])
                with self.assertRaises(ProviderError) as exc:
                    worker._request({}, 500)
                self.assertEqual(exc.exception.usage, result.usage)

    def test_swarm_routing_and_continuation(self):
        backend = ExplorationProvider(stop=True)
        calls = []
        def factory(**config):
            return backend
        async def run(worker, context, limit):
            calls.append((context['agent']['fixed_worker_number'],worker.model))
            decision = await backend.next(context,limit)
            if isinstance(worker, wm.OllamaProvider):
                return Decision(decision.action,decision.arguments,Usage(1,1))
            return decision
        def settle():
            end = time.monotonic()+10
            while time.monotonic()<end:
                state = dashboard.snapshot(run_id)['state']
                if state not in ACTIVE:
                    return state
                time.sleep(.02)
            self.fail('Timed out')
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'XAI_API_KEY':'fake-token'}), \
                patch.object(wm.RemoteWorker,'next',run), patch.object(wm.OllamaProvider,'next',run):
            def open_dashboard():
                return Dashboard(Path(tmp), env_file=Path(tmp)/'.env', live_factory=factory, settings_loader=SETTINGS.copy)
            dashboard = open_dashboard()
            try:
                run_id = dashboard.start(request('collaborative_swarm', worker_models={
                    '1':route('xai'), '2':dict(provider='ollama',model='test-local')}))
                self.assertEqual(settle(),'blocked')
                self.assertCountEqual(calls,[(1,'test-xai'),(2,'test-local')]*2)
            finally:
                dashboard.close()
            backend.stop = False
            dashboard = open_dashboard()
            try:
                dashboard.resume(run_id, {'request_id':'worker-model-resume'})
                self.assertEqual(settle(),'completed')
                self.assertEqual(len(calls),4)
                report = json.dumps(dashboard.report_data(run_id))
                self.assertNotIn('fake-token',report)
                self.assertIn('test-xai',report)
                self.assertIn('test-local',report)
            finally:
                dashboard.close()
