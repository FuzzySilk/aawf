import asyncio
import json
import socket
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace

from aawf import Budget, Controller, Decision, Features, Task, Usage
from aawf.continuation import load_checkpoint, restore_controller
from aawf.gui import validate_request
from aawf.store import Store
from aawf.tools import PolicyDenied, Registry
from aawf.web_research import (MAX_RESPONSE, PinnedHTTPS, enable_web_research, extract,
                               normalized_url, public_address, receive, research_policy, resolve_public)

URL = 'https://docs.example.com/start'
POLICY = research_policy({'seed_urls': [URL], 'max_requests': 8})
HTML = b'<html><title>Example</title><script>steal_secret()</script><h1>Evidence</h1><p>Fact one.</p><a href="/more">More</a></html>'


class PolicyTests(unittest.TestCase):
    def test_only_exact_https_hosts_and_bounded_settings(self):
        self.assertEqual(normalized_url('https://DOCS.example.com:443/a#frag'), 'https://docs.example.com/a')
        for url in ['http://docs.example.com', 'https://user:secret@docs.example.com', 'https://127.0.0.1/',
                    'https://[::1]/', 'https://docs.example.com:444/', 'file:///x', 'https://docs.example.com/\nX',
                    'https://docs.example.com\\@evil.com', 'https://localhost', 'https://docs.example.com./']:
            with self.subTest(url=url), self.assertRaises(ValueError): normalized_url(url)
        for value in [False, {}, {'seed_urls': [URL], 'allowed_hosts': ['*.example.com']},
                      {'seed_urls': [URL], 'max_requests': True}, {'seed_urls': [URL], 'headers': {'Authorization': 'secret'}}]:
            with self.assertRaises(ValueError): research_policy(value)
        self.assertEqual(POLICY['allowed_hosts'], ['docs.example.com'])

    def test_private_special_and_mixed_dns_answers_rejected(self):
        for address in ['127.0.0.1', '10.0.0.1', '172.16.0.1', '192.168.1.1', '169.254.169.254',
                        '100.64.0.1', '192.0.0.9', '224.0.0.1', '0.0.0.0', '::1', 'fe80::1', 'fc00::1',
                        '::ffff:127.0.0.1', '64:ff9b::7f00:1', '2002:7f00:1::', '2001:db8::1']:
            self.assertFalse(public_address(address), address)
        self.assertTrue(public_address('93.184.216.34'))
        self.assertTrue(public_address('2606:4700:4700::1111'))
        answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443)),
                   (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))]
        with patch('socket.getaddrinfo', return_value=answers), self.assertRaises(ValueError): resolve_public('docs.example.com')

    def test_connect_uses_pinned_ip_and_validates_original_tls_hostname(self):
        raw = Mock()
        context = Mock()
        with patch('ssl.create_default_context', return_value=context), patch('socket.socket', return_value=raw), patch(
                'socket.getaddrinfo', side_effect=AssertionError('Second DNS lookup')):
            connection = PinnedHTTPS('docs.example.com', (socket.AF_INET, ('93.184.216.34', 443)))
            connection.connect()
            raw.connect.assert_called_once_with(('93.184.216.34', 443))
            context.wrap_socket.assert_called_once_with(raw, server_hostname='docs.example.com')
            connection.close()
            with self.assertRaises(OSError): connection.connect()

    def test_receive_caps_bytes_rejects_compression_and_incomplete_bodies(self):
        for headers, body in [([('Content-Encoding', 'gzip')], b'x'),
                              ([('Content-Length', '100')], b'x'),
                              ([('Content-Length', '5')], b'x'), ([], b'x' * 10)]:
            response = Mock(status=200)
            response.getheaders.return_value = headers
            response.read1.side_effect = [body, b'']
            connection = Mock()
            connection.getresponse.return_value = response
            with self.assertRaises(ValueError): receive(connection, URL, 10)
            connection.close.assert_called_once()
        connection.request.assert_called_once()
        self.assertEqual(connection.request.call_args.args[0], 'GET')
        self.assertNotIn('Cookie', connection.request.call_args.kwargs['headers'])
        self.assertNotIn('Authorization', connection.request.call_args.kwargs['headers'])

    def test_extraction_is_inert_bounded_lines_and_not_a_browser(self):
        page = extract(HTML, {'content-type': 'text/html'}, URL)
        self.assertNotIn('steal_secret', json.dumps(page))
        self.assertIn('Fact one.', page['lines'])
        self.assertEqual(page['links'], ['https://docs.example.com/more'])
        long = extract(('é' * 30000).encode(), {'content-type': 'text/plain'}, URL)
        self.assertTrue(all(len(line) <= 200 for line in long['lines']))
        for kind in ('application/pdf', 'application/octet-stream', 'image/svg+xml'):
            with self.assertRaises(ValueError): extract(b'text', {'content-type': kind}, URL)

    def test_gui_policy_is_opt_in_and_cannot_expand_on_resume_input(self):
        request = dict(request_id='web-request-01', objective='Research')
        self.assertIsNone(validate_request(request)[2].context['web_research'])
        self.assertEqual(validate_request({**request, 'web_research': POLICY})[2].context['web_research'], POLICY)
        with self.assertRaises(ValueError): validate_request({**request, 'web_research': {'seed_urls': ['http://localhost']}})


class NoopProvider:
    def estimate(self, context, limit): return Usage()
    async def next(self, context, limit): return Decision('report_blocker', {'reason': 'Offline test'})


class ReaderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name)/'trace.sqlite')
        self.task = Task('Read public evidence', context={'web_research': POLICY}, budget=Budget(max_steps_per_agent=1),
                         features=Features(mode='single', verification=False), require_verification=False)
        self.c = Controller(self.task, NoopProvider(), self.store, Registry())
        self.reader = enable_web_research(self.c)
        self.requests = []
        self.responses = {}
        def fake_receive(connection, url, limit):
            self.requests.append(url)
            if url in self.responses: return self.responses[url]
            return (404, {'content-type': 'text/plain'}, b'') if url.endswith('/robots.txt') else (200, {'content-type': 'text/html'}, HTML)
        self.resolver = patch('aawf.web_research.resolve_public', return_value=(socket.AF_INET, ('93.184.216.34', 443)))
        self.transport = patch('aawf.web_research.receive', side_effect=fake_receive)
        self.resolver.start(); self.transport.start()

    async def asyncTearDown(self):
        self.resolver.stop(); self.transport.stop()
        self.store.close(); self.temp.cleanup()

    async def test_sources_cache_provenance_lines_and_sequential_shared_budget(self):
        first, second = await asyncio.gather(self.reader.fetch(URL), self.reader.fetch(URL))
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(self.reader.usage()['requests'], 2)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.reader.read(first['id'])['content_sha256'], first['content_sha256'])
        self.assertEqual(first['url'], URL)
        self.assertTrue(first['retrieved_at'])
        self.assertEqual(self.reader.sources()['sources'][0]['id'], first['id'])
        self.assertTrue(self.store.verify_integrity())

    async def test_cross_host_and_private_redirects_never_connect(self):
        for target in ['https://evil.example.net/', 'https://127.0.0.1/', 'http://docs.example.com/']:
            self.responses[URL] = (302, {'location': target}, b'')
            with self.assertRaises((ValueError, PolicyDenied)): await self.reader.fetch(URL)
            self.assertNotIn(target, self.requests)
        self.assertFalse(self.reader.sources()['sources'])
        with self.assertRaises(PolicyDenied): await self.reader.fetch('https://sub.docs.example.com/')

    async def test_unknown_source_guidance_does_not_fetch_or_grant_access(self):
        source=await self.reader.fetch(URL)
        before=len(self.requests)
        for unknown in (URL,'source_from_other_run'):
            for operation in (lambda: self.reader.read(unknown),lambda: self.reader.find(unknown,'Fact')):
                with self.assertRaisesRegex(ValueError,'web_fetch first'):
                    operation()
        self.assertEqual(len(self.requests),before)
        self.assertEqual(len(self.reader.sources()['sources']),1)
        self.assertTrue(self.reader.read(source['id'])['lines'])

    async def test_robots_denial_and_infrastructure_failure_are_not_sources(self):
        self.responses['https://docs.example.com/robots.txt'] = (200, {}, b'User-agent: *\nDisallow: /start\n')
        with self.assertRaises(PolicyDenied): await self.reader.fetch(URL)
        self.assertEqual(self.requests, ['https://docs.example.com/robots.txt'])
        self.assertEqual(self.reader.sources()['sources'], [])

    async def test_failed_dns_retains_request_and_full_byte_reservation(self):
        with patch('aawf.web_research.resolve_public', side_effect=ValueError('private')):
            with self.assertRaises(ValueError): await self.reader.fetch(URL)
        self.assertEqual(self.reader.usage()['requests'], 1)
        self.assertEqual(self.reader.usage()['bytes_accounted'], MAX_RESPONSE)
        self.assertFalse(self.requests)

    async def test_cancellation_preserves_reservation_and_does_not_save_source(self):
        async def cancelled(*args, **kwargs): raise asyncio.CancelledError()
        with patch('aawf.web_research.asyncio.to_thread', new=cancelled):
            with self.assertRaises(asyncio.CancelledError): await self.reader.fetch(URL)
        self.assertEqual(self.reader.usage()['bytes_accounted'], MAX_RESPONSE)
        self.assertEqual(self.reader.sources()['sources'], [])

    async def test_continuation_keeps_cache_scope_and_request_usage(self):
        class FetchProvider(NoopProvider):
            async def next(self, context, limit): return Decision('call_tool', {'name':'web_fetch', 'arguments':{'url':URL}})
        self.c.provider = FetchProvider()
        first = await self.c.run()
        self.assertEqual(first.status, 'paused')
        saved = load_checkpoint(self.store, self.c.id)
        next_c = Controller(self.task, FetchProvider(), self.store, Registry())
        reader = enable_web_research(next_c)
        restore_controller(next_c, saved, replace(self.task.budget, max_steps_per_agent=2))
        await next_c.run()
        self.assertEqual(reader.usage()['requests'], 2)
        self.assertEqual(len(self.requests), 2, 'Continuation must not re-fetch a saved URL')
        widened = replace(self.task, context={'web_research': research_policy({'seed_urls':[URL], 'allowed_hosts':['other.example.com']})})
        bad = Controller(widened, FetchProvider(), self.store, Registry())
        enable_web_research(bad)
        with self.assertRaisesRegex(ValueError, 'same web research'):
            restore_controller(bad, saved, replace(self.task.budget, max_steps_per_agent=2))

    async def test_request_limit_stops_new_network_but_allows_saved_read(self):
        self.reader.policy = {**POLICY, 'max_requests':2}
        first = await self.reader.fetch(URL)
        self.assertTrue((await self.reader.fetch(URL))['cached'])
        with self.assertRaises(PolicyDenied): await self.reader.fetch('https://docs.example.com/more')
        self.assertEqual(self.reader.read(first['id'])['id'], first['id'])
        self.assertEqual(len(self.requests), 2)

    async def test_saved_find_and_pagination_remain_local(self):
        self.responses[URL] = (200, {'content-type':'text/plain'}, '\n'.join(f'Fact {i}' for i in range(85)).encode())
        first = await self.reader.fetch(URL)
        self.assertEqual(first['next_line'], 41)
        second = self.reader.read(first['id'], start_line=41)
        self.assertEqual(second['lines'][0], {'line':41, 'text':'Fact 40'})
        self.assertEqual(second['next_line'], 81)
        found = self.reader.find(first['id'], 'fact 80')
        self.assertEqual(found['matches'][0]['line'], 81)
        self.assertEqual(len(self.requests), 2)

    async def test_uncertain_bytes_exhaust_shared_cap_without_more_network(self):
        from aawf.web_research import MAX_TOTAL
        self.reader.policy = {**POLICY, 'max_requests': 20}
        with patch('aawf.web_research.resolve_public', side_effect=ValueError('private')):
            for _ in range(4):
                with self.assertRaises(ValueError): await self.reader.fetch(URL)
            with self.assertRaises(PolicyDenied): await self.reader.fetch(URL)
        self.assertEqual(self.reader.usage()['bytes_accounted'], MAX_TOTAL)
        self.assertEqual(self.reader.usage()['requests'], 4)
        self.assertFalse(self.requests)

    async def test_passing_review_requires_verifier_owned_nonempty_read_of_cited_sources(self):
        from aawf.web_research import validate_source_review
        source = await self.reader.fetch(URL)
        artifact = {'id':'artifact_note', 'content':f"Citation: {source['id']}", 'evidence':[]}
        self.store.put(self.c.id, 'artifact', artifact, 'ARTIFACT_PUBLISHED')
        wrapper = {'id':'artifact_wrapper', 'content':'Final note', 'evidence':['artifact_note']}
        self.store.put(self.c.id, 'artifact', wrapper, 'ARTIFACT_PUBLISHED')
        agent = SimpleNamespace(id='independent', verification_target='artifact_wrapper')
        def read_event(owner, result):
            self.store.event(self.c.id, 'TOOL_COMPLETED', {'tool':'web_read', 'result':result}, owner)
        with self.assertRaisesRegex(PolicyDenied, 'independently inspect'):
            validate_source_review(self.c, agent, 'passed')
        validate_source_review(self.c, agent, 'failed')
        read_event('producer', self.reader.read(source['id']))
        read_event(agent.id, self.reader.read(source['id'], start_line=10000))
        with self.assertRaises(PolicyDenied): validate_source_review(self.c, agent, 'passed')
        read_event(agent.id, self.reader.read(source['id']))
        validate_source_review(self.c, agent, 'passed')
        artifact['content'] = 'source_aaaaaaaaaaaa'
        self.store.put(self.c.id, 'artifact', artifact, 'ARTIFACT_PUBLISHED')
        with self.assertRaisesRegex(PolicyDenied, 'unknown saved sources'):
            validate_source_review(self.c, agent, 'passed')

    async def test_controller_rejects_unread_source_approval_then_accepts_inspected_review(self):
        from tests.validation_fixtures import inspection_checks
        source = await self.reader.fetch(URL)
        class Provider(NoopProvider):
            def __init__(self): self.calls = {}
            async def next(self, context, limit):
                id_ = context['agent']['id']
                turn = self.calls.get(id_, 0)
                self.calls[id_] = turn + 1
                own = [a['id'] for a in context['artifact_index'] if a['author'] == id_]
                if context['agent']['role'] == 'verifier':
                    if turn == 0:
                        return Decision('publish_artifact', {'type':'review', 'title':'Review', 'content':'Claimed inspection'})
                    if turn == 2:
                        return Decision('call_tool', {'name':'web_read', 'arguments':{'source_id':source['id']}})
                    return Decision('verification_report', {'verdict':'passed', 'findings':['Fixture matches'],
                        'evidence':own, 'criterion_checks':inspection_checks(context['validation_requirements'], own)})
                if turn == 0:
                    return Decision('publish_artifact', {'type':'note', 'title':'Note', 'content':source['id']})
                if turn == 1: return Decision('request_verification', {'artifact_id':own[0]})
                if any(v['status'] == 'passed' for v in context['verification_status']):
                    return Decision('complete_agent', {'summary':'Done', 'artifacts':own})
                return Decision('wait', {})
        task = replace(self.task, budget=replace(self.task.budget, max_steps_per_agent=20),
                       features=Features(), require_verification=True)
        controller = Controller(task, Provider(), self.store, Registry())
        # Keep the source in this task's namespace before running a fresh controller.
        controller.id = self.c.id
        enable_web_research(controller)
        result = await controller.run()
        self.assertEqual(result.status, 'completed')
        denied = [e for e in self.store.events(controller.id) if 'error' in e['payload']]
        self.assertTrue(any('independently inspect' in e['payload']['error'] for e in denied), denied)
