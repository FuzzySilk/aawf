import asyncio
import json
import os
import socket
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aawf import Budget, Controller, Decision, Features, Task, Usage
from aawf.brave_search import configure_search
from aawf.config import brave_settings
from aawf.continuation import load_checkpoint, restore_controller
from aawf.gui import Dashboard
from aawf.research_report import sources_html, sources_markdown
from aawf.store import Store
from aawf.tools import PolicyDenied, Registry
from aawf.web_research import MAX_RESPONSE, enable_web_research, research_policy

KEY = 'fake-brave-key-never-log'
SETTINGS = {'api_key': KEY, 'cost_per_search': .005}
POLICY = research_policy({'search': True, 'allowed_hosts': ['docs.example.com'], 'max_searches': 2})


class SearchProvider:
    def estimate(self, context, limit): return Usage()
    async def next(self, context, limit):
        return Decision('call_tool', {'name': 'web_search', 'arguments': {'query': 'json tutorial', 'host': 'docs.example.com'}})


class SearchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'trace.sqlite')
        self.task = Task('Research', context={'web_research': POLICY},
                         budget=Budget(max_steps_per_agent=1, max_external_cost=.02),
                         features=Features(mode='single', verification=False), require_verification=False)
        self.c = Controller(self.task, SearchProvider(), self.store, Registry())
        self.reader = enable_web_research(self.c, SETTINGS)
        self.calls = []
        self.status, self.body = 200, json.dumps({'web': {'results': [
            {'url': 'https://docs.example.com/json', 'title': '<b>JSON</b>', 'description': 'Use json. ' + KEY},
            {'url': 'https://other.example.com/x', 'title': 'Out of scope'},
            {'url': 'http://docs.example.com/x'}, {'url': 'https://127.0.0.1/'},
            {'url': 'https://docs.example.com/' + KEY}]}}).encode()
        def receive(connection, url, limit, headers=None):
            self.calls.append((url, headers))
            return self.status, {'location': 'https://evil.example.com/'}, self.body
        self.transport = patch('aawf.web_research.receive', side_effect=receive)
        self.resolver = patch('aawf.web_research.resolve_public', return_value=(socket.AF_INET, ('93.184.216.34', 443)))
        self.transport.start(); self.resolver.start()

    async def asyncTearDown(self):
        self.transport.stop(); self.resolver.stop()
        self.store.close(); self.temp.cleanup()

    async def search(self, **overrides):
        return await self.c.tools.invoke('web_search', {'query': 'json', 'host': 'docs.example.com', **overrides})

    async def test_single_search_smoke_runs_without_a_model(self):
        from examples.brave_smoke import HOST, check
        self.body = json.dumps({'web':{'results':[{'url':f'https://{HOST}/3/library/json.html'}]}}).encode()
        self.assertEqual(await check(SETTINGS),(True,1,.005))
        self.assertEqual(len(self.calls),1)
        self.status = 401
        self.assertEqual(await check(SETTINGS),(False,0,.005))
        self.assertEqual(len(self.calls),2)

    async def test_scoped_results_and_private_header_only(self):
        result = await self.search()
        self.assertEqual(len(result['results']), 1)
        self.assertEqual(result['results'][0]['title'], 'JSON')
        url, headers = self.calls[0]
        self.assertTrue(url.startswith('https://api.search.brave.com/res/v1/web/search?'))
        self.assertIn('site%3Adocs.example.com', url)
        self.assertEqual(headers['X-Subscription-Token'], KEY)
        self.assertNotIn(KEY, json.dumps([self.store.events(), self.task.context, result]))
        self.assertEqual(self.reader.sources()['sources'], [], 'Search snippets are not page sources')
        with self.assertRaises(PolicyDenied): await self.search(host='other.example.com')
        self.assertEqual(len(self.calls), 1)

    async def test_redirect_error_body_and_malformed_json_never_expose_key(self):
        self.status, self.body = 302, KEY.encode()
        with self.assertRaisesRegex(ValueError, 'HTTP 302'): await self.search()
        self.status = 200
        with self.assertRaisesRegex(ValueError, 'invalid result envelope'): await self.search()
        self.assertEqual(len(self.calls), 2, 'No redirects or automatic retries')
        self.assertNotIn(KEY, json.dumps(self.store.events()))

    async def test_shared_search_limit_serializes_concurrent_agents(self):
        results = await asyncio.gather(self.search(), self.search(), self.search(), return_exceptions=True)
        self.assertEqual(sum(isinstance(r, PolicyDenied) for r in results), 1)
        self.assertEqual(self.reader.usage()['requests'], 2)

    async def test_budget_and_search_count_survive_failed_call_and_resume(self):
        self.status = 429
        first = await self.c.run()
        self.assertAlmostEqual(first.cost['external_cost'], .005)
        self.assertAlmostEqual(first.cost['tool_cost'], .005)
        state = load_checkpoint(self.store, self.c.id)
        controller = Controller(self.task, SearchProvider(), self.store, Registry())
        reader = enable_web_research(controller, SETTINGS)
        restore_controller(controller, state, replace(self.task.budget, max_steps_per_agent=3))
        self.status = 200
        result = await controller.run()
        self.assertAlmostEqual(result.cost['external_cost'], .015)  # Third tool rejection is charged too.
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(reader.usage()['requests'], 2)
        self.assertTrue(self.store.verify_integrity())

    async def test_dollar_budget_denies_before_network(self):
        task = replace(self.task, budget=replace(self.task.budget, max_external_cost=.004))
        controller = Controller(task, SearchProvider(), self.store, Registry())
        enable_web_research(controller, SETTINGS)
        result = await controller.run()
        self.assertEqual(result.status, 'paused')
        self.assertEqual(result.cost['external_cost'], 0)
        self.assertFalse(self.calls)

    async def test_cancelled_search_cost_and_bytes_survive_clean_checkpoint(self):
        started = asyncio.Event()
        async def pending(*args, **kwargs):
            started.set()
            await asyncio.Event().wait()
        with patch('aawf.web_research.asyncio.to_thread', new=pending):
            run = asyncio.create_task(self.c.run())
            await asyncio.wait_for(started.wait(), 2)
            self.c.request_pause()
            result = await run
        self.assertAlmostEqual(result.cost['external_cost'], .005)
        self.assertEqual(self.reader.usage()['bytes_accounted'], MAX_RESPONSE)
        state = load_checkpoint(self.store, self.c.id)
        self.assertEqual(state['status'], 'paused')
        self.assertNotIn(KEY, json.dumps(self.store.events()))


class ConfigurationAndExportTests(unittest.TestCase):
    def test_optional_config_and_invalid_price_are_safe(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            env = Path(tmp) / '.env'
            env.write_text('BRAVE_SEARCH_API_KEY=\n')
            self.assertIsNone(brave_settings(env))
            env.write_text('BRAVE_SEARCH_API_KEY=' + KEY + '\nAAWF_BRAVE_COST_PER_SEARCH=nan\n')
            with self.assertRaisesRegex(ValueError, 'positive finite'): brave_settings(env)
            env.write_text('BRAVE_SEARCH_API_KEY=' + KEY)
            self.assertEqual(brave_settings(env), SETTINGS)
        task = Task('Research', context={'web_research': POLICY})
        with self.assertRaisesRegex(ValueError, 'not configured'): configure_search(task, None)
        configure_search(task, SETTINGS)
        with self.assertRaisesRegex(ValueError, 'same configured'): configure_search(task, {**SETTINGS, 'cost_per_search': .01})
        configure_search(Task('No web', context={'web_research': None}), None)

    def test_dashboard_preflights_key_and_never_exports_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            dashboard = Dashboard(tmp, search_settings_loader=lambda: None,
                                  settings_loader=lambda: {'api_key': 'fake', 'model':'fake', 'input_price':1, 'output_price':2})
            try:
                with self.assertRaisesRegex(ValueError, 'not configured'):
                    dashboard.start({'request_id':'no-brave-key', 'objective':'Research', 'web_research':POLICY})
                self.assertFalse(dashboard.runs)
                dashboard.load_search_settings = lambda: SETTINGS
                public = dashboard.configuration()
                self.assertEqual(public['brave'], {'ready':True, 'cost_per_search':.005})
                self.assertNotIn(KEY, json.dumps(public))
            finally: dashboard.close()

    def test_source_exports_are_inert_and_preserve_line_numbers(self):
        source = {'id':'source_1', 'url':'https://docs.example.com/', 'retrieved_at':'2026-10-23',
                  'content_sha256':'abc', 'lines':['```', '</pre><script>alert(1)</script>', 'fact']}
        data = {'events':[{'event_type':'WEB_SOURCE_SAVED', 'payload':{'record':source}}]}
        markdown, html = sources_markdown(data), sources_html(data)
        self.assertIn('````text', markdown)
        self.assertIn('3: fact', markdown)
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertIn("default-src 'none'", html)
