"""Run a free local caller through success, pause/continue, cancellation and failure."""
import asyncio
from pathlib import Path
import secrets
import tempfile
import threading
import time

from aawf import Decision, Usage
from aawf.gui import Dashboard, make_server
from aawf.local_client import LocalClient


class FixtureProvider:
    def estimate(self, context, limit):
        return Usage(4, 4, 0)

    async def next(self, context, limit):
        if context['task']['objective'] == 'Simulate provider failure':
            raise RuntimeError('Fixture failure')
        if context['agent']['step'] == 0:
            await asyncio.sleep(60)
        return Decision('report_blocker', {'reason': 'Additional input required'}, Usage(2, 2, 0))


def wait(client, run, predicate):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        status = client.status(run)
        if predicate(status):
            return status
        time.sleep(.025)
    raise TimeoutError('Local fixture did not reach expected state')


def exercise():
    with tempfile.TemporaryDirectory() as tmp:
        dashboard = Dashboard(Path(tmp), settings_loader=lambda: {}, live_factory=lambda **_: FixtureProvider(), demo_delay=0)
        token = secrets.token_urlsafe(32)
        server = make_server(dashboard, 0, caller_token=token)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .02})
        thread.start()
        try:
            client = LocalClient(server.server_port, token)
            demo = client.submit(dict(kind='demo', request_id='successful-demo'))
            wait(client, demo, lambda s: s['status'] == 'completed')
            result = client.result(demo)
            artifact = result['output']['artifacts'][0]
            assert client.artifact(demo, artifact['id']) == artifact
            assert 'Agent contributions' in client.report(demo)
            for action, state in [('pause', 'paused'), ('cancel', 'cancelled')]:
                run = client.submit(dict(objective='Wait for a decision', request_id='start-' + action))
                wait(client, run, lambda s: s['usage']['requests_in_flight'] == 1)
                client.control(run, action, 'control-' + action)
                wait(client, run, lambda s: s['status'] == state)
                assert client.result(run)['usage']['uncertain_calls'] == 1
                if action == 'pause':
                    client.control(run, 'resume', 'resume-saved-run', budget={'max_steps_per_agent': 65})
                    wait(client, run, lambda s: s['status'] == 'blocked')
                    assert client.result(run)['usage']['total_tokens'] == 12
            failed = client.submit(dict(objective='Simulate provider failure', request_id='failed-run'))
            wait(client, failed, lambda s: s['status'] == 'failed')
            assert client.result(failed)['open_questions']
            print('Verified success, artifact/report retrieval, pause/continue, cancellation and provider failure.')
        finally:
            server.shutdown()
            thread.join()
            server.server_close()
            dashboard.close()


if __name__ == '__main__':
    exercise()
