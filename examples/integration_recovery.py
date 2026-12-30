"""Exercise a real caller grant with a scripted provider and no paid requests."""
from pathlib import Path
import secrets
import tempfile
import threading

from aawf import AAWF, Budget, Decision, LocalAPIError, Usage
from aawf.caller_host import CallerGrant, caller_server


class Script:
    calls = 0

    def estimate(self, context, limit):
        return Usage(80, 20, 0)

    async def next(self, context, limit):
        self.calls += 1
        return Decision("report_blocker", {"reason": "Missing a release date"}, Usage(20, 10, 0))


def exercise():
    provider = Script()
    token = secrets.token_urlsafe(32)
    grant = CallerGrant(Budget(max_tokens=500, max_external_cost=0))
    with tempfile.TemporaryDirectory() as tmp, caller_server(
        Path(tmp), "guide", token, grant, settings_loader=lambda: {},
        live_factory=lambda **kwargs: provider,
    ) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            client = AAWF(token, port=server.server_port)
            run = client.submit("Check the release date", request_id="guide-submit-01",
                                budget={"max_tokens": 50})
            paused = run.wait(timeout=15)
            if paused.status != "paused" or provider.calls or not run.status()["can_resume"]:
                raise RuntimeError("Expected a budget pause before the first provider call")
            print("Paused before spending any tokens")
            try:
                run.resume(request_id="guide-too-large", budget={"max_tokens": 501})
            except LocalAPIError as error:
                if error.status != 400:
                    raise
                print("Host rejected 501 tokens above the 500-token grant")
            else:
                raise RuntimeError("Host accepted excess budget")

            # Both calls represent one authorized continuation, even if the reply was lost.
            for _ in range(2):
                run.resume(request_id="guide-resume-01", budget={"max_tokens": 300})
            result = run.wait(timeout=15)
            if (result.status != "blocked" or result.usage["total_tokens"] != 30
                    or result.result_event_id == paused.result_event_id or provider.calls != 1):
                raise RuntimeError("Expected one provider call and one new blocked outcome")
            print("One provider call, 30 tokens, same run. Needs input:", result.summary)
            return result
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    exercise()
