"""Example stdio client. Requires the mcp extra and a running demo service."""
import argparse
import asyncio
from pathlib import Path
import sys

from mcp import Client
from mcp.client.stdio import StdioServerParameters


async def main(directory, request_id):
    server = StdioServerParameters(command=sys.executable,
        args=['-m', 'aawf', 'mcp', '--service-dir', str(directory.resolve())])
    async with Client(server) as client:
        async def call(name, **arguments):
            response = await client.call_tool(name, arguments)
            if response.is_error:
                raise RuntimeError(response.content[0].text)
            return response.structured_content

        tools = [tool.name for tool in (await client.list_tools()).tools]
        print('Tools', ', '.join(tools))
        if 'aawf_demo' not in tools or (await call('aawf_health'))['mode'] != 'demo':
            raise RuntimeError('Choose a running demo service')
        run = await call('aawf_demo', request_id=request_id)
        print('Run', run['run_id'])
        for _ in range(60):
            state = await call('aawf_status', **run)
            if state['status'] not in ('starting', 'running', 'stopping'):
                break
            await asyncio.sleep(.5)
        else:
            raise TimeoutError('Use the printed run ID to check again later')
        result = await call('aawf_result', **run)
        print(result['status'], 'verified', result['verified'], 'cost', result['usage']['external_cost'])
        print(result['summary']['text'])
        if not result['verified'] or result['status'] != 'completed':
            raise RuntimeError('The demo did not finish with a verified result')
        report = await call('aawf_report', **run)
        print(report['text'][:400])
        return run['run_id'], result['result_event_id']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--service-dir', type=Path, default=Path('data/service'))
    parser.add_argument('--request-id', default='mcp-example-001')
    args = parser.parse_args()
    asyncio.run(main(args.service_dir, args.request_id))
