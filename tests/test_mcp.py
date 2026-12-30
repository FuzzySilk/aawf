"""Exercise the optional MCP adapter through a real client-launched process."""
import asyncio
import json
import sys
import unittest

from tests.test_service import ServiceFixture

try:
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters
except ImportError:
    Client = None


@unittest.skipIf(Client is None, 'Install the mcp extra for MCP integration tests')
class MCPTests(ServiceFixture):
    def client(self, *flags):
        return Client(StdioServerParameters(command=sys.executable,
                      args=['-m', 'aawf', 'mcp', '--service-dir', str(self.root), *flags]))

    async def call(self, client, name, **params):
        response = await client.call_tool('aawf_' + name, params)
        self.assertFalse(response.is_error, str(response.content)[:300])
        self.assertNotIn((self.root / 'caller.key').read_text().strip(), str(response))
        return response.structured_content

    async def wait(self, client, run_id, status):
        for _ in range(100):
            state = await self.call(client, 'status', run_id=run_id)
            if state['status'] == status:
                return state
            await asyncio.sleep(.05)
        self.fail(str(state))

    def test_demo(self):
        self.command('--init', '--port', str(self.port))
        self.start()
        asyncio.run(self.demo())
        self.stop()

    async def demo(self):
        async with self.client() as client:
            names = {t.name for t in (await client.list_tools()).tools}
            self.assertIn('aawf_demo', names)
            self.assertNotIn('aawf_submit', names)
            self.assertNotIn('aawf_source', names)
            self.assertEqual((await self.call(client, 'health'))['mode'], 'demo')
            request = dict(request_id='mcp-demo-run')
            run = await self.call(client, 'demo', **request)
            self.assertEqual(await self.call(client, 'demo', **request), run)
            await self.wait(client, run['run_id'], 'completed')
        async with self.client('--read-only') as client:
            tools = (await client.list_tools()).tools
            self.assertTrue(all(t.annotations.read_only_hint for t in tools))
            result = await self.call(client, 'result', **run)
            self.assertTrue(result['verified'])
            artifact = await self.call(client, 'artifact', artifact_id=result['artifact_ids'][0], **run)
            self.assertEqual(json.loads(artifact['text'])['id'], result['artifact_ids'][0])
            report = await self.call(client, 'report', **run)
            self.assertIn('Agent contributions', report['text'])
            self.assertTrue((await client.call_tool('aawf_report', dict(run, offset=999999))).is_error)

    def test_live_fixture(self):
        self.command('--init', '--live', '--port', str(self.port))
        config = self.root / 'service.json'
        data = json.loads(config.read_text())
        data['grant']['max_runs'] = 2
        config.write_text(json.dumps(data))
        from aawf.team_templates import STARTER
        (self.root / 'teams.json').write_text(json.dumps(STARTER))
        self.start(live=True)
        asyncio.run(self.live_fixture())
        self.stop()

    async def live_fixture(self):
        async with self.client() as client:
            tools = (await client.list_tools()).tools
            self.assertNotIn('aawf_submit', {t.name for t in tools})
            self.assertTrue((await self.call(client, 'health'))['read_only'])
            templates = (await self.call(client, 'teams'))['teams']
            self.assertEqual(templates[0]['name'], 'investigation')
        async with self.client('--allow-live') as client:
            tools = (await client.list_tools()).tools
            self.assertIn('aawf_submit', {t.name for t in tools})
            task = dict(request_id='sdk-live-mcp', objective='Review the release', max_cost=0.8,
                        approaches=['Propose rollback', 'Check risks'], completion='accounted')
            for patch in [dict(max_cost=2), dict(provider='outside'), dict(python_sandbox=True),
                          dict(worker_models={'1':'unknown'}), dict(exchange='scheduled')]:
                rejected = await client.call_tool('aawf_submit', {'task':dict(task, **patch)})
                self.assertTrue(rejected.is_error)
            run = await self.call(client, 'submit', task=task)
            self.assertEqual(await self.call(client, 'submit', task=task), run)
            await self.wait(client, run['run_id'], 'running')
            await self.call(client, 'pause', request_id='mcp-pause', **run)
            paused = await self.wait(client, run['run_id'], 'paused')
            for invalid in [dict(max_external_cost=1.01), dict(max_tokens=200001),
                            dict(max_wall_time=121), dict(max_tokens=0), dict(max_tokens=True),
                            dict(max_external_cost=0.5), dict(max_tokens=None), dict(max_cost=1)]:
                reply = await client.call_tool('aawf_resume', dict(run, request_id='mcp-resume', budget=invalid))
                self.assertTrue(reply.is_error, invalid)
            self.assertEqual((await self.call(client, 'status', **run))['status'], 'paused')
            self.stop()
            config = self.root / 'service.json'
            data = json.loads(config.read_text())
            limits = dict(max_tokens=500000, max_wall_time=300, max_external_cost=2.0)
            data['grant']['budget'].update(limits)
            config.write_text(json.dumps(data))
            self.start(live=True)
        async with self.client('--allow-live') as client:
            await client.list_tools()
            health = await self.call(client, 'health')
            self.assertEqual((health['max_tokens'], health['max_wall_time'], health['max_cost']), (500000, 300, 2))
            params = dict(run, request_id='mcp-resume', budget=limits)
            self.assertEqual((await self.call(client, 'resume', **params))['run_id'], run['run_id'])
            self.assertEqual((await self.call(client, 'resume', **params))['run_id'], run['run_id'])
            conflict = await client.call_tool('aawf_resume', dict(params, budget=dict(max_external_cost=.95)))
            self.assertTrue(conflict.is_error)
            resumed = await self.wait(client, run['run_id'], 'blocked')
            self.assertEqual(resumed['task_id'], paused['task_id'])
            self.assertGreaterEqual(resumed['usage']['tokens'], paused['usage']['tokens'])
            template = dict(request_id='second-mcp', objective='Wait', max_cost=0.5, template='investigation')
            invalid = await client.call_tool('aawf_submit', {'task':dict(template, approaches=['a','b'])})
            self.assertTrue(invalid.is_error)
            other = await self.call(client, 'submit', task=template)
            await self.wait(client, other['run_id'], 'running')
            await self.call(client, 'cancel', request_id='cancel-mcp', **other)
            await self.wait(client, other['run_id'], 'cancelled')

    def test_legacy_handshake(self):
        self.command('--init', '--port', str(self.port))
        frames = [dict(id=1, method='initialize', params=dict(protocolVersion='2025-11-25',
                  capabilities={}, clientInfo=dict(name='test', version='1'))),
                  dict(method='notifications/initialized'), dict(id=2, method='tools/list')]
        asyncio.run(self.legacy(frames))

    async def legacy(self, frames):
        proc = await asyncio.create_subprocess_exec(
            sys.executable, '-m', 'aawf', 'mcp', '--service-dir', str(self.root),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        try:
            replies = {}
            for frame in frames:
                proc.stdin.write((json.dumps(dict(frame, jsonrpc='2.0')) + '\n').encode())
                await proc.stdin.drain()
                if 'id' in frame:
                    reply = json.loads(await asyncio.wait_for(proc.stdout.readline(), 15))
                    self.assertEqual(reply['id'], frame['id'])
                    replies[frame['id']] = reply['result']
            self.assertEqual(replies[1]['protocolVersion'], '2025-11-25')
            self.assertIn('aawf_demo', {t['name'] for t in replies[2]['tools']})
        finally:
            proc.stdin.close()
            await asyncio.wait_for(proc.wait(), 10)
