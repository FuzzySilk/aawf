"""Independent dispatch desk. Python standard library only. No AAWF imports."""
import argparse
from contextlib import closing
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
import threading
import time


TASK = {
    "objective": (
        "Write a concise dispatch memo for SKU K at noon. Start with 180 units on hand. "
        "Event log since opening: receipt R7 +40, shipment S4 -35, shipment S4 -35 "
        "(scanner replay, same event ID), shipment S5 -25. Apply each ID once. "
        "At noon 20 units still on hand are quarantined. Keep a separate 15 usable units "
        "as a safety reserve. A forecast receipt of 50 at 15:00 is unconfirmed. "
        "Allocate now in priority order A=80, B=60, C=20. Partial fills allowed. "
        "Include one exact plain-text line in the reviewed artifact using this format "
        "with integers replacing N: ON_HAND=N AVAILABLE=N A=N B=N C=N BACKORDER=N. "
        "AVAILABLE is allocatable before filling orders. Explain exclusions, remaining "
        "demand by order and what must happen before promising more. Use only these facts. "
        "Workers may compare calculations directly. Publish concise findings, then the lead "
        "should publish one memo for independent verification."
    ),
    "acceptance": ["Reconcile physical and allocatable stock, including replay and forecast.",
                   "Follow priority and partial-fill policy, show the numeric line and shortages."],
    "preset": "collaborative_swarm",
    "team": {"approaches": ["Reconcile event IDs and stock availability.",
                            "Audit priority allocation, shortages and promise risks."]},
    "swarm_exchange": "autonomous", "swarm_completion": "accounted",
    "request_id": "dispatch-noon-v1", "budget": {"max_external_cost": 0},
}


def expected():
    events = [("R7", 40), ("S4", -35), ("S4", -35), ("S5", -25)]
    stock = 180 + sum(dict(events).values())
    available = stock - 20 - 15
    remaining = available
    allocations = []
    for demand in (80, 60, 20):
        allocations.append(min(remaining, demand))
        remaining -= allocations[-1]
    return (stock, available, *allocations, 160 - sum(allocations))


def accepted(result):
    pattern = r"ON_HAND=(\d+) AVAILABLE=(\d+) A=(\d+) B=(\d+) C=(\d+) BACKORDER=(\d+)"
    if (result["status"] != "completed" or result["verified"] is not True or
            not result["reviews"] or result["open_questions"] or result["usage"]["budget_overrun"]):
        return False
    artifacts = result["output"]["artifacts"]
    if len(artifacts) != 1 or artifacts[0]["id"] not in result["evidence"]:
        return False
    memo = artifacts[0]
    reviews = [r for r in result["reviews"] if r["artifact_id"] == memo["id"]]
    if not reviews or any(r["author"] == memo["author"] or r["verdict"] != "passed" for r in reviews):
        return False
    content = memo["content"]
    if not isinstance(content, str):
        return False
    rows = [line for line in content.splitlines() if "ON_HAND=" in line]
    match = re.fullmatch(pattern, rows[0]) if len(rows) == 1 else None
    return bool(match and tuple(map(int, match.groups())) == expected())


def receive(key, headers, body, inbox):
    stamp = headers.get("X-AAWF-Timestamp", "")
    signature = headers.get("X-AAWF-Signature", "")
    if not re.fullmatch("[0-9]{1,12}", stamp) or abs(int(stamp) - time.time()) > 300:
        return 403
    digest = hmac.digest(key, stamp.encode() + b"." + body, "sha256").hex()
    if not re.fullmatch("[0-9a-f]{64}", signature) or not hmac.compare_digest(signature, digest):
        return 403
    event = json.loads(body)
    if event["version"] != 1 or event["event_type"] != "run." + event["status"]:
        return 400
    with closing(sqlite3.connect(inbox)) as db, db:
        db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?)",
                   (event["event_id"], event["run_id"], event["result_event_id"], body))
    return 204


class Inbox(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.connection.settimeout(3)
        if self.path != "/aawf/events":
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 8192:
                return self.send_error(413)
            code = receive(self.server.key, self.headers, self.rfile.read(size), self.server.inbox)
        except (ValueError, TypeError, KeyError):
            code = 400
        except sqlite3.Error:
            code = 503
        self.send_response(code)
        self.end_headers()


class Desk:
    def __init__(self, args):
        self.port = args.port
        self.token = args.caller_key.read_text().strip()
        self.folder = args.output
        self.folder.mkdir(parents=True, exist_ok=True)
        self.inbox = self.folder / "inbox.sqlite"
        with closing(sqlite3.connect(self.inbox)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, run TEXT, result TEXT, body BLOB)")

    def api(self, path, payload=None):
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)) as conn:
            conn.request("GET" if payload is None else "POST", "/api/v1/" + path,
                         None if payload is None else json.dumps(payload),
                         {"X-AAWF-Token": self.token, "Content-Type": "application/json"})
            response = conn.getresponse()
            raw = response.read()
            if response.status not in (200, 202):
                raise RuntimeError(f"HTTP {response.status} on {path}. Inspect service before retrying.")
            return raw if path.endswith(".md") else json.loads(raw)

    def run(self, cap):
        if self.api("health")["mode"] != "live":
            raise RuntimeError("A dedicated live-mode service is required")
        # Replaying this same request recovers the run ID after an application restart.
        run = self.api("runs", {"version": 1, "task": TASK})["run_id"]
        if not re.fullmatch("[a-z0-9_]+", run):
            raise ValueError("Invalid run ID")
        print("Run", run, flush=True)
        base = "runs/" + run
        deadline = time.monotonic() + 660
        resumed = False
        with closing(sqlite3.connect(self.inbox)) as db:
            while time.monotonic() < deadline:
                state = self.api(base + "/status")
                if state["status"] in ("starting", "running", "stopping"):
                    time.sleep(2)
                    continue
                result = self.api(base + "/result")
                if result["run_id"] != run or result["status"] != state["status"]:
                    raise RuntimeError("Settlement mismatch")
                rid = result["result_event_id"]
                row = db.execute("SELECT body FROM events WHERE run=? AND result=?", (run, rid)).fetchone()
                if not row:
                    deadline = min(deadline, time.monotonic() + 30)
                    time.sleep(.25)
                    continue
                event = json.loads(row[0])
                usage = result["usage"]
                if (event["status"] != result["status"] or event["verified"] != result["verified"]
                        or event["usage"]["external_cost"] != usage["external_cost"]):
                    raise RuntimeError("Callback did not match settlement")
                print("Authenticated", event["event_type"], usage, flush=True)
                (self.folder / (result["status"] + ".json")).write_text(json.dumps(result, indent=2), encoding="utf8")
                if (cap and not resumed and result["status"] == "paused" and event["budget_pause"]
                        and state["can_resume"] and usage["total_tokens"] == 0 and usage["external_cost"] == 0
                        and not usage["uncertain_calls"] and not usage["budget_overrun"]):
                    reply = self.api(base + "/resume", {"request_id": "dispatch-funding-v1",
                                                        "budget": {"max_external_cost": cap}})
                    if reply["run_id"] != run:
                        raise RuntimeError("Run changed")
                    resumed = True
                    deadline = time.monotonic() + 660
                    continue
                if result["status"] == "completed":
                    report = self.api(base + "/report.md")
                    if self.api(base + "/result")["result_event_id"] != rid:
                        raise RuntimeError("Result changed during export")
                    (self.folder / "report.md").write_bytes(report)
                    if accepted(result):
                        memo = result["output"]["artifacts"][0]["content"]
                        (self.folder / "dispatch-memo.md").write_text(memo + "\n", encoding="utf8")
                        print("Reviewed allocation matches dispatch arithmetic. Human release required.")
                        return 0
                print("HOLD for operator review")
                return 2
        raise TimeoutError("No matched settlement in time. Check service and inbox.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--caller-key", required=True, type=Path)
    parser.add_argument("--callback-key", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--listen", type=int, default=8789)
    parser.add_argument("--authorize-usd", type=float, default=0)
    args = parser.parse_args()
    if not 0 <= args.authorize_usd <= 2:
        parser.error("Choose a total between zero and two USD")
    app = Desk(args)
    with ThreadingHTTPServer(("127.0.0.1", args.listen), Inbox) as server:
        server.inbox = app.inbox
        server.key = args.callback_key.read_bytes().strip()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            return app.run(args.authorize_usd)
        finally:
            server.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
