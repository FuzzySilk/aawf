"""Submit over HTTP, repeat through the SDK and optionally check the same job via MCP."""
import argparse
import asyncio
from http.client import HTTPConnection
import json
from pathlib import Path

from aawf import AAWF


def submit_http(port, token, request_id):
    """Send the v1 JSON envelope directly, without an SDK."""
    body = {"version": 1, "task": {"kind": "demo", "request_id": request_id}}
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", "/api/v1/runs", json.dumps(body),
                     {"X-AAWF-Token": token, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 202:
            raise RuntimeError(f"Submission returned HTTP {response.status}")
        return json.loads(response.read())["run_id"]
    finally:
        conn.close()


def exercise(directory, request_id, use_mcp=False):
    config = json.loads((directory / "service.json").read_text(encoding="utf-8-sig"))
    token = (directory / "caller.key").read_text().strip()
    client = AAWF(token, port=config["port"])
    if config["mode"] != "demo" or client.health()["mode"] != "demo":
        raise RuntimeError("Choose a running demo service")
    if use_mcp:
        from examples.mcp_demo import main as mcp_demo

    run_id = submit_http(config["port"], token, request_id)
    print("HTTP accepted", run_id)
    # Simulate losing the HTTP reply. Retry the identical task with its original key.
    handle = client.demo(request_id=request_id)
    if handle.run_id != run_id:
        raise RuntimeError("Retry created another job")
    print("SDK recovered", handle.run_id)
    result = client.attach(run_id).wait(timeout=30)
    print(result.status, "verified", result.verified, "cost", result.cost)
    if result.status != "completed" or not result.verified or result.cost != 0:
        raise RuntimeError("Expected a free verified demo")
    if use_mcp:
        other = asyncio.run(mcp_demo(directory, request_id))
        if other != (run_id, result.result_event_id):
            raise RuntimeError("MCP returned a different run or outcome")
        print("MCP confirmed the same run and result")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service-dir", type=Path, default=Path("data/integration-demo"))
    parser.add_argument("--request-id", default="integration-demo-01")
    parser.add_argument("--mcp", action="store_true")
    args = parser.parse_args()
    exercise(args.service_dir, args.request_id, args.mcp)
