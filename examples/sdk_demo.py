"""Free, self-contained SDK exercise. No provider credentials or Docker needed."""
from pathlib import Path
import secrets
import tempfile
import threading

from aawf import AAWF
from aawf.gui import Dashboard, make_server


def main():
    with tempfile.TemporaryDirectory() as tmp:
        dashboard = Dashboard(Path(tmp), demo_delay=0)
        token = secrets.token_urlsafe(32)
        server = make_server(dashboard, 0, caller_token=token)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .02})
        thread.start()
        try:
            client = AAWF(token, port=server.server_port)
            run = client.demo(request_id='sdk-demo-001')
            print('Run', run.run_id)
            result = run.wait(timeout=30)
            print(result.status, 'verified', result.verified, 'cost', result.cost)
            print(result.summary)
            if result.status != 'completed' or not result.verified:
                raise RuntimeError('Demo did not deliver a verified result')
            output = Path('runs') / run.run_id
            result.export_artifacts(output)
            print('Report saved to', run.export_report(output / 'report.md').resolve())
        finally:
            server.shutdown()
            thread.join()
            server.server_close()
            dashboard.close()


if __name__ == '__main__':
    main()
