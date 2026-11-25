"""Two-worker storage repair. Run python -m examples.todo_debug_team for free controls."""
import argparse
import asyncio
import json
import tempfile
from dataclasses import asdict
from pathlib import Path

from aawf.acceptance_profiles import TODO_STORAGE_CHECKS_V2
from aawf.cli import add_openai_options
from aawf.config import openai_settings
from aawf.gui import validate_request
from aawf.organization import OrganizationV3
from aawf.project_inputs import seed_project
from aawf.providers import OpenAIProvider
from aawf.runtime import Controller
from aawf.sandbox import DockerPython, enable_program_workflow, sandbox_status, source_snapshot
from aawf.store import Store
from aawf.tools import FileWorkspace, Registry
from aawf.trace import export_trace
from examples.live_worker_recovery import BoundedProvider
from examples.log_report_team import write
from examples.swarm_schedule import connection_preflight
from examples import private_storage_repro


SEED = '''import json
from pathlib import Path


class TodoList:
    def __init__(self, path):
        self.path = Path(path)
        try:
            tasks = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(tasks, list) or not all(isinstance(t, str) for t in tasks):
                raise ValueError("Expected a list of task names")
            self.tasks = tasks
        except (FileNotFoundError, ValueError):
            self.tasks = []

    def add(self, name):
        self.tasks.append(name)

    def save(self):
        self.path.write_text(json.dumps(self.tasks), encoding="utf-8")
'''

REFERENCE = '''import json
from pathlib import Path


class TodoList:
    def __init__(self, path):
        self.path = Path(path)
        self.tasks = []
        self.damaged = False
        try:
            tasks = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(tasks, list) or not all(isinstance(t, str) for t in tasks):
                raise ValueError("Expected a list of task names")
            self.tasks = tasks
        except FileNotFoundError:
            pass
        except ValueError:
            self.damaged = True

    def add(self, name):
        self.tasks.append(name)

    def save(self):
        if self.damaged:
            raise ValueError("Damaged storage")
        self.path.write_text(json.dumps(self.tasks), encoding="utf-8")
'''

SMOKE = '''import tempfile
import unittest
from pathlib import Path
from todo_store import TodoList

class OrdinarySave(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.json"
            store = TodoList(path)
            store.add("bread")
            store.save()
            self.assertEqual(TodoList(path).tasks, ["bread"])
'''

REGRESSION = '''import tempfile
import unittest
from pathlib import Path
from todo_store import TodoList

class DamagedStorage(unittest.TestCase):
    def test_save_preserves_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.json"
            damaged = b'["buy eggs",'
            path.write_bytes(damaged)
            store = TodoList(path)
            store.add("bread")
            try:
                store.save()
            except ValueError:
                pass
            self.assertEqual(path.read_bytes(), damaged, "damaged bytes were overwritten")
'''

ASSIGNMENTS = [
    "Diagnose and repair the storage implementation in todo_store.py. Own only that file.",
    "Investigate a reproduction and write unittest coverage in test_damage.py. Own only that file. "
    "Use public behavior and check the original bytes after a real save attempt. Record what you actually tested.",
]


def request(cap):
    return dict(request_id="todo-storage-debug", mode="fixed", kind="live", python_sandbox=True,
        organization=asdict(OrganizationV3(population="fixed", workers=2, max_active_solvers=2,
                                           max_messages=16, max_message_bytes=16000)),
        fixed_subtasks=ASSIGNMENTS, fixed_file_assignments=[["todo_store.py"], ["test_damage.py"]],
        required_files=["todo_store.py", "test_roundtrip.py", "test_damage.py"],
        acceptance_profile="todo_storage_v2",
        objective="""A user found an existing damaged tasks.json was replaced after adding a task and saving.
Fix this Python storage component and add regression coverage. TodoList(path) loads a UTF-8 JSON
array of strings. Missing files start empty and writable. Invalid UTF-8, invalid JSON and wrong
shapes start with an empty in-memory list. add(name) must still work in memory. Every save()
from that damaged-file session must raise ValueError without writing to disk. Preserve the exact
bytes on disk even if another session has repaired the file, and leave a deleted file absent.
Healthy sessions must support ordinary saves, reopen and update. Keep the existing smoke test.
Workers may contact each other directly with a concrete reproduction or finding. Use your assigned
files and hand off your work. Lead: integrate both contributions, run the full suite, publish
the exact program and obtain independent verification. Explain any peer contribution using evidence.""",
        acceptance=["Damaged-file sessions refuse repeated saves and preserve bytes; normal saves and updates work.",
                    "Retain the existing test and add an executable regression for the original data loss.",
                    "Integrate the worker files and independently verify the exact final source in the sandbox."],
        budget=dict(max_agents=5, max_tokens=1000000, max_external_cost=cap, max_wall_time=1200,
                    max_steps_per_agent=48, max_output_tokens=4096, max_tool_calls=150, max_action_retries=0))


async def evaluate_fixture(source, tests, environment, check_behavior=True, *, module="todo_store.py", checks=TODO_STORAGE_CHECKS_V2):
    with tempfile.TemporaryDirectory(prefix="aawf-todo-") as directory:
        workspace = FileWorkspace(Path(directory))
        for name, body in {module: source, **tests}.items():
            workspace.write(name, body)
        runner = DockerPython(workspace, environment["image_id"], environment)
        suite = await runner.run_tests()
        host = None
        if check_behavior:
            host = await runner.run_check(checks + '\nprint("checks finished")')
        return suite, host


STALE_RESTORE = REFERENCE.replace("self.damaged = True",
                                      "self.damaged = True\n            self.original = self.path.read_bytes()").replace(
        'raise ValueError("Damaged storage")', 'self.path.write_bytes(self.original)\n            raise ValueError("Damaged storage")')


async def controls(environment):
    for label, source in (("seed", SEED), ("stale restore", STALE_RESTORE), ("repair", REFERENCE)):
        suite, host = await evaluate_fixture(source, {"test_roundtrip.py": SMOKE, "test_damage.py": REGRESSION}, environment)
        if label == "seed":
            ordinary_passed = any(line.startswith("test_roundtrip ") and line.endswith(" ... ok")
                                  for line in suite["stderr"].splitlines())
            correct = (suite["success"] is False and ordinary_passed
                       and "damaged bytes were overwritten" in suite["stderr"]
                       and host["success"] is False and "AssertionError: damaged bytes were overwritten" in host["stderr"])
        elif label == "stale restore":
            correct = (suite["success"] and host["success"] is False
                       and "AssertionError: refused save overwrote external repair" in host["stderr"])
        else:
            correct = suite["success"] and host["success"] and "checks finished" in host["stdout"].splitlines()
        if not correct:
            raise RuntimeError(f"{label} control unexpected: {suite['stderr']} {host['stderr']}")
        print(f"{label} control passed", flush=True)


async def run(args):
    if args.live and args.max_cost is None:
        raise ValueError("--live requires an explicit --max-cost")
    settings_request = request(1.0 if args.max_cost is None else args.max_cost)
    if args.private_repro:
        settings_request = private_storage_repro.configure(settings_request)
    _, _, task, _ = validate_request(settings_request)
    sandbox = sandbox_status(task.context["python_profile"])
    if not sandbox["ready"]:
        raise RuntimeError(sandbox["message"])
    environment = sandbox["execution_environment"]
    await controls(environment)
    if not args.live:
        return
    directory = args.output or Path("runs/todo_private_repro" if args.private_repro else "runs/todo_debug_team")
    seed = STALE_RESTORE if args.private_repro else SEED
    assessment, files, events, agents = await execute_team(
        args, task, environment, directory, {"todo_store.py": seed, "test_roundtrip.py": SMOKE},
        private_storage_repro.enable if args.private_repro else None)
    if args.private_repro:
        hashes = {row["path"]: row["sha256"] for row in assessment["manifest"]}
        assessment["peer_timing"] = private_storage_repro.timing(events, agents, hashes.get("todo_store.py"))
    assessment["original_smoke_retained"] = files.get("test_roundtrip.py") == SMOKE
    if "test_damage.py" in files:
        tests = {"test_damage.py": files["test_damage.py"]}
        for label, source in (("seed", seed), ("reference", REFERENCE)):
            suite, _ = await evaluate_fixture(source, tests, environment, check_behavior=False)
            assessment[label + "_regression"] = {k: suite[k] for k in ("success", "stderr")}
    write(directory / "assessment.json", assessment)
    if args.private_repro:
        (directory / "peer-timing.md").write_text(private_storage_repro.report(assessment), encoding="utf-8")
    print(json.dumps(assessment), flush=True)


async def execute_team(args, task, environment, directory, seed_files, enable_brief=None):
    settings = openai_settings(args)
    print(f"Lead, workers and verifier: {settings['model']} / "
          f"{settings.get('reasoning_effort', 'model default')} reasoning. "
          f"Shared limit: {args.max_live_calls} calls, ${task.budget.max_external_cost:g}.", flush=True)
    provider = BoundedProvider(OpenAIProvider(**settings), args.max_live_calls)
    connection_preflight()
    directory.mkdir(parents=True, exist_ok=False)
    workspace = FileWorkspace(directory / "files")
    runner = DockerPython(workspace, environment["image_id"], environment)
    store = Store(directory / "trace.sqlite")
    try:
        task.context["execution_environment"] = environment
        controller = Controller(task, provider, store, Registry(workspace.tools() + runner.tools()))
        provider.controller = controller
        seed_project(controller, workspace, seed_files)
        enable_program_workflow(controller, workspace)
        if enable_brief:
            enable_brief(controller)
        write(directory / "task.json", asdict(task))
        write(directory / "provider.json", {k: v for k, v in settings.items() if k != "api_key"})
        result = await controller.run()
        write(directory / "result.json", result.to_dict())
        export_trace(store, controller.id, directory / "trace.html")
        assessment, files = assess_program(controller, workspace, result, provider.calls)
        return assessment, files, store.events(controller.id), store.records(controller.id, "agent")
    finally:
        store.close()


def assess_program(controller, workspace, result, calls):
    store = controller.store
    files, manifest, digest = source_snapshot(workspace.root)
    host = [h for h in store.records(controller.id, "host_acceptance") if h["source_snapshot_sha256"] == digest]
    assessment = dict(status=result.status, verified=result.verified, host_passed=bool(host and host[-1]["status"] == "passed"),
                      calls=calls, cost=result.cost, integrity=store.verify_integrity(), manifest=manifest)
    hashes = {row["path"]: row["sha256"] for row in manifest}
    assessment["handoffs"] = [
        {"worker": h["from"], "files": {p: bool(d and hashes.get(p) == d) for p, d in h["files"].items()}}
        for h in store.records(controller.id, "file_handoff")]
    return assessment, files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--max-cost", type=float)
    parser.add_argument("--max-live-calls", type=int, default=40)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--private-repro", action="store_true", help="Seed the stale-session bug and brief only the regression worker")
    add_openai_options(parser, request_timeout=90)
    asyncio.run(run(parser.parse_args()))
