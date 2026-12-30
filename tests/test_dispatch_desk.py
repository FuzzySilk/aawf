"""Offline checks for the independent dispatch client."""
import hmac
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import patch

from examples.dispatch_desk import Desk, accepted, receive
from tests.test_service import FIXTURE, ServiceFixture


class DispatchTests(ServiceFixture):
    def test_review_and_arithmetic(self):
        line = "ON_HAND=160 AVAILABLE=125 A=80 B=45 C=0 BACKORDER=35"
        memo = dict(author="lead", id="current", content=line)
        review = dict(author="verifier", artifact_id="current", verdict="passed")
        result = dict(status="completed", verified=True, reviews=[review], open_questions=[],
                      usage=dict(budget_overrun=False), output=dict(artifacts=[memo]), evidence=["current"])
        self.assertTrue(accepted(result))
        for change in [dict(author="lead"), dict(artifact_id="old"), dict(verdict="failed")]:
            self.assertFalse(accepted(dict(result, reviews=[dict(review, **change)])))
        for invalid in [line.replace("B=45 C=0", "B=40 C=5"), line.replace("160", "125"),
                        line + ".5", line + "\n" + line, "", {"memo": line}]:
            memo["content"] = invalid
            self.assertFalse(accepted(result))

    def test_callback_replay_and_tampering(self):
        key = b"fixture"
        path = self.root / "fixture.key"
        path.write_bytes(key)
        desk = Desk(SimpleNamespace(port=0, caller_key=path, output=self.root))
        event = dict(version=1, run_id="job", event_id="once", status="paused",
                     event_type="run.paused", result_event_id="first")
        body = json.dumps(event).encode()
        stamp = str(int(time.time()))
        headers = {"X-AAWF-Timestamp": stamp, "X-AAWF-Signature":
                   hmac.digest(key, stamp.encode() + b"." + body, "sha256").hex()}
        for _ in range(2):
            self.assertEqual(receive(key, headers, body, desk.inbox), 204)
        self.assertEqual(receive(key, headers, body + b" ", desk.inbox), 403)
        with closing(sqlite3.connect(desk.inbox)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 1)

    def test_isolated_caller_replays_unfunded_job(self):
        self.command("--init", "--live", "--port", str(self.port))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            listener = str(sock.getsockname()[1])
        self.args[0] = "callbacks"
        self.command("--init", "--port", listener)
        self.args[0] = "serve"
        desk = Path(__file__).resolve().parents[1] / "examples" / "dispatch_desk.py"
        command = [sys.executable, "-I", "-S", str(desk), "--port", str(self.port),
                   "--listen", listener, "--output", "desk", "--caller-key", "caller.key",
                   "--callback-key", "callback.key"]
        receipts = []
        for _ in range(2):
            # A zero-price fixture would pass the zero-dollar reservation.
            fixture = FIXTURE.replace("OpenAIProvider.estimate = FixtureProvider.estimate",
                                      "from aawf import Usage\nOpenAIProvider.estimate = lambda *a: Usage(4, 4, .01)")
            with patch("tests.test_service.FIXTURE", fixture):
                self.start(live=True)
            reply = subprocess.run(command, cwd=self.root, capture_output=True, text=True, timeout=45)
            self.assertEqual(reply.returncode, 2, reply.stdout + reply.stderr)
            self.assertIn("Authenticated run.paused", reply.stdout)
            result = json.loads((self.root / "desk/paused.json").read_text(encoding="utf8"))
            self.assertEqual(result["usage"]["total_tokens"], 0)
            receipts.append((result["run_id"], result["result_event_id"]))
            self.stop()
        self.assertEqual(receipts[0], receipts[1])
