"""Disposable Python execution in a local Linux Docker engine, never on the host.

Only a bounded source snapshot crosses stdin. No bind mounts, Docker socket,
host environment, network, or files produced by executed code cross the boundary.
"""
import asyncio
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from uuid import uuid4

from .tools import FileWorkspace, Tool

IMAGE = "python:3.12-slim"
MAX_FILES = 200
MAX_BYTES = 4_000_000
MAX_OUTPUT = 24_000
CREATE_FLAGS = ["--network=none", "--read-only", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--user=65534:65534",
                "--memory=256m", "--memory-swap=256m", "--cpus=1", "--pids-limit=64",
                "--ulimit=nofile=128:128", "--shm-size=16m", "--log-driver=none",
                "--tmpfs=/work:rw,noexec,nosuid,nodev,size=32m,mode=1777",
                "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=32m,mode=1777",
                "--workdir=/work", "--env=PYTHONDONTWRITEBYTECODE=1",
                "--env=PYTHONUNBUFFERED=1", "--env=HOME=/tmp", "--entrypoint=python"]

# This trusted bootstrap runs INSIDE the container. The interpreter below then
# executes untrusted project code. stdin is deliberately closed (noninteractive).
BOOTSTRAP = """import json,os,sys,subprocess
from pathlib import Path
request=json.load(sys.stdin)
for name,content in request['files'].items():
    target=Path('/work')/name
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(content,encoding='utf-8')
try:
    result=subprocess.run([sys.executable,'-u','-B',*request['argv']],stdin=subprocess.DEVNULL,timeout=request['timeout'])
    sys.exit(result.returncode)
except subprocess.TimeoutExpired:
    print('Sandbox execution timed out.',file=sys.stderr)
    sys.exit(124)
"""
TEST_RUNNER = """import sys,unittest
suite=unittest.defaultTestLoader.discover(sys.argv[1],pattern=sys.argv[2])
count=suite.countTestCases()
if count == 0:
    print('No tests discovered; this is not a passing test run.',file=sys.stderr)
    sys.exit(2)
result=unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


def _probe(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=8,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def sandbox_status():
    """Fixed diagnostics only; never return Docker configuration or environment."""
    if not shutil.which("docker"):
        return {"ready": False, "message": "Install Docker Desktop with Linux containers to enable Python execution."}
    try:
        # Docker's explicit context takes precedence over DOCKER_HOST.
        endpoint = os.environ.get("DOCKER_HOST") if not os.environ.get("DOCKER_CONTEXT") else None
        if not endpoint:
            result = _probe("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
            if result.returncode:
                raise ValueError()
            endpoint = result.stdout.strip()
        if not endpoint.startswith(("npipe://", "unix://")):
            return {"ready": False, "message": "Python execution requires a local Docker engine; remote Docker endpoints are disabled."}
        result = _probe("info", "--format", "{{json .}}")
        if result.returncode:
            raise ValueError()
        info = json.loads(result.stdout)
        if info.get("OSType") != "linux" or not all(info.get(k) for k in ("MemoryLimit", "SwapLimit", "PidsLimit", "CpuCfsQuota")):
            return {"ready": False, "message": "Use a Linux Docker engine with memory, swap, PID and CPU limits enabled."}
        result = _probe("image", "inspect", IMAGE, "--format", "{{.Id}}")
        if result.returncode or not re.fullmatch(r"sha256:[0-9a-f]{64}", result.stdout.strip()):
            return {"ready": False, "message": f"Prepare the Python image once: docker pull {IMAGE}"}
        return {"ready": True, "image_id": result.stdout.strip(), "message": "Python 3.12 sandbox ready · no network · standard library only"}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"ready": False, "message": "Start Docker Desktop (Linux containers), then refresh. No host execution fallback is used."}


def validate_required_files(value):
    """Validate a host-supplied deliverable contract, independent of model claims."""
    if not isinstance(value, list) or len(value) > MAX_FILES:
        raise ValueError("Required files must be a list of at most 200 relative filenames")
    seen = set()
    devices = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
    for name in value:
        if not isinstance(name, str) or not name or len(name) > 240:
            raise ValueError("Each required file must be a nonempty relative filename, at most 240 characters")
        parts = name.split('/')
        if (any(ord(c) < 32 or c in '\\:*?"<>|' for c in name)
                or any(p in {'', '.', '..'} or p.endswith((' ', '.'))
                       or p.lower() in {'.git', '__pycache__', '.venv', 'venv'}
                       or p.lower().startswith('.env') or p.split('.')[0].lower() in devices for p in parts)):
            raise ValueError("Required files must use safe relative paths with forward slashes, outside excluded directories")
        normalized = name.casefold()
        if normalized in seen or any(normalized.startswith(p + '/') or p.startswith(normalized + '/') for p in seen):
            raise ValueError("Required files must be unique and cannot conflict with directory paths")
        seen.add(normalized)
    return list(value)


def source_snapshot(root):
    """Only regular confined UTF-8 project files; bounded for both ZIP and stdin."""
    root = Path(root)
    if not root.exists():
        return {}, [], hashlib.sha256(b"{}").hexdigest()
    workspace = FileWorkspace(root)
    listing = workspace.list_files()
    if listing["truncated"] or len(listing["files"]) > MAX_FILES:
        raise ValueError("Project has too many files (maximum 200)")
    files, manifest, total = {}, [], 0
    for name in listing["files"]:
        parts = Path(name).parts
        # Do not distribute local environment/secrets or repository internals.
        if any(p.lower() in {".git", "__pycache__", ".venv", "venv"} or p.lower().startswith(".env") for p in parts):
            continue
        content = workspace.read(name)
        data = content.encode("utf-8")
        total += len(data)
        if total > MAX_BYTES:
            raise ValueError("Project exceeds the 4 MB source limit")
        files[name] = content
        manifest.append({"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    digest = hashlib.sha256(json.dumps(files, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
    return files, manifest, digest


def source_zip(root):
    files, _, _ = source_snapshot(root)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content.encode("utf-8"))
    return stream.getvalue()


class OutputLimit(Exception):
    pass


async def capture_command(argv, *, data=None, timeout=10, limit=MAX_OUTPUT):
    """Bound the CLI output in memory; a caller must separately remove its container."""
    process = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE if data is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    buffers = [bytearray(), bytearray()]
    total = 0
    async def read(stream, buffer):
        nonlocal total
        while True:
            chunk = await stream.read(4096)
            if not chunk:
                return
            remaining = max(0, limit - total)
            buffer.extend(chunk[:remaining])
            total += len(chunk)
            if total > limit:
                raise OutputLimit()
    async def feed():
        if data is not None:
            try:
                process.stdin.write(data)
                await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                process.stdin.close()
    jobs = [asyncio.create_task(read(process.stdout, buffers[0])), asyncio.create_task(read(process.stderr, buffers[1])),
            asyncio.create_task(feed()), asyncio.create_task(process.wait())]
    reason = None
    group = asyncio.gather(*jobs)
    try:
        await asyncio.wait_for(group, timeout)
    except asyncio.TimeoutError:
        reason = "timeout"
    except OutputLimit:
        reason = "output_limit"
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        for job in jobs:
            if not job.done():
                job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await asyncio.gather(group, return_exceptions=True)
        await process.wait()
        # Python 3.10's Windows proactor can leave a paused stdout pipe open
        # after output-limit cancellation. Process has no public close method.
        process._transport.close()
    return {"exit_code": process.returncode, "stdout": buffers[0].decode("utf-8", "replace"),
            "stderr": buffers[1].decode("utf-8", "replace"), "stopped_reason": reason}


class DockerPython:
    def __init__(self, workspace, image_id):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
            raise ValueError("Sandbox needs a locally inspected immutable image ID")
        self.workspace = workspace
        self.image_id = image_id
        self.lock = asyncio.Semaphore(1)
        self.cleanup_failed = False

    def tools(self):
        return [Tool("run_python", "Run a saved .py file in a disposable offline Python 3.12 container. Standard library only. Source is copied in; runtime file changes are discarded. No interactive input. Returns exit code, stdout/stderr and source hash.", self.run_python,
                     parameters={"path": "existing relative .py path", "args": "optional list of CLI argument strings", "timeout_seconds": "optional integer 1..60 (default 20)"}),
                Tool("run_tests", "Execute unittest discovery in a fresh offline Python container against a source snapshot. Zero discovered tests is a failure. Returns real output and source hash; do not infer a pass from an empty output.", self.run_tests,
                     parameters={"start_directory": "relative directory, default .", "pattern": "test filename glob, default test*.py", "timeout_seconds": "optional integer 1..60 (default 30)"}),
                Tool("run_check", "Execute your own independent Python assertions against the current source in a disposable offline container. Does not edit submitted files. Include real assertions and print what you checked. Nonzero exit is failure. Same isolation and limits as run_tests.", self.run_check,
                     parameters={"code": "Python check source, up to 24000 UTF-8 bytes", "timeout_seconds": "optional integer 1..60 (default 30)"})]

    async def run_check(self, code, timeout_seconds=30):
        if not isinstance(code, str) or not code.strip() or len(code.encode('utf-8')) > 24_000 or '\0' in code:
            raise ValueError('Check code must be nonempty Python text of at most 24000 UTF-8 bytes without NULs')
        result = await self._execute(['-c', code], timeout_seconds)
        result['check_code_sha256'] = hashlib.sha256(code.encode('utf-8')).hexdigest()
        return result

    async def run_python(self, path, args=None, timeout_seconds=20):
        target = self.workspace.path(path)
        if not target.is_file() or target.suffix != ".py":
            raise ValueError("Write an existing .py file before running it")
        args = [] if args is None else args
        if not isinstance(args, list) or len(args) > 30 or any(not isinstance(a, str) or len(a) > 2000 or "\0" in a for a in args):
            raise ValueError("Use up to 30 short string arguments")
        return await self._execute(["./" + path, *args], timeout_seconds)

    async def run_tests(self, start_directory=".", pattern="test*.py", timeout_seconds=30):
        if start_directory != "." and not self.workspace.path(start_directory).is_dir():
            raise ValueError("Test directory does not exist")
        if not isinstance(pattern, str) or not re.fullmatch(r"[A-Za-z0-9_*?.-]{1,100}\.py", pattern):
            raise ValueError("Use a simple .py filename glob, without directory separators")
        result = await self._execute(["-c", TEST_RUNNER, start_directory, pattern], timeout_seconds)
        result["test_selection"] = {"start_directory": start_directory, "pattern": pattern}
        return result

    async def _execute(self, argv, timeout):
        if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 60:
            raise ValueError("Execution timeout must be an integer from 1 to 60 seconds")
        async with self.lock:
            if self.cleanup_failed:
                raise ValueError("Sandbox disabled after a cleanup failure; inspect local Docker containers before restarting")
            files, manifest, digest = source_snapshot(self.workspace.root)
            if not files:
                raise ValueError("Workspace is empty. Use write_file to create the source and tests first")
            name = "aawf-" + uuid4().hex
            created_ok = False
            try:
                created = await capture_command(["docker", "create", "--name", name, "--label", "aawf.sandbox=true", "-i",
                    *CREATE_FLAGS, self.image_id, "-I", "-u", "-c", BOOTSTRAP])
                if created["exit_code"] != 0 or created["stopped_reason"]:
                    raise ValueError("Sandbox could not start. Check Docker Desktop and its resource limits")
                created_ok = True
                payload = json.dumps({"files": files, "argv": argv, "timeout": timeout}).encode()
                result = await capture_command(["docker", "start", "-ai", name], data=payload, timeout=timeout)
                result.update(snapshot_sha256=digest, files=manifest[:50], file_count=len(manifest), files_truncated=len(manifest)>50,
                              runtime="Python 3.12 / Docker", network=False,
                              filesystem_changes="discarded", success=result["exit_code"] == 0 and result["stopped_reason"] is None)
                return result
            finally:
                # Removing this UUID-named container also stops descendants. No
                # other containers, images, volumes or host files are removed.
                cleanup = asyncio.create_task(capture_command(["docker", "rm", "-f", name], timeout=10))
                removed = await asyncio.shield(cleanup)
                if created_ok and (removed["exit_code"] != 0 or removed["stopped_reason"]):
                    self.cleanup_failed = True
                    raise RuntimeError("Sandbox cleanup failed; stop the task and inspect containers labelled aawf.sandbox=true")


class ProgramWorkflow:
    """Trusted build-mode checks bind review and real test execution to source bytes."""
    def __init__(self, controller, workspace):
        self.controller = controller
        self.workspace = workspace
        self.required_files = validate_required_files(controller.task.context.get('required_files', []))

    def state(self, agent=None):
        files, _, digest = source_snapshot(self.workspace.root)
        tests = []
        for event in self.controller.store.events(self.controller.id):
            if event["event_type"] != "TOOL_COMPLETED" or event["payload"].get("tool") != "run_tests":
                continue
            result = event["payload"].get("result", {})
            if (result.get("success") is True and result.get("snapshot_sha256") == digest
                    and result.get("test_selection") == {"start_directory": ".", "pattern": "test*.py"}):
                if agent is None or agent.role != "verifier" or event["agent_id"] == agent.id:
                    tests.append(event["agent_id"])
        return files, digest, tests

    def rejected_snapshot(self, digest):
        artifacts = {a['id']: a for a in self.controller.store.records(self.controller.id, 'artifact')}
        for report in self.controller.store.records(self.controller.id, 'verification'):
            content = artifacts.get(report['artifact_id'], {}).get('content')
            if (report['verdict'] in ('failed', 'unresolved') and isinstance(content, dict)
                    and content.get('source_snapshot_sha256') == digest):
                return True
        return False

    def unread_files(self, agent, files):
        """Evidence of successful reads of the CURRENT bytes, never claimed reads."""
        read, pending = set(), None
        for event in self.controller.store.events(self.controller.id):
            if event['agent_id'] != agent.id:
                continue
            payload = event['payload']
            if event['event_type'] == 'TOOL_CALLED':
                pending = payload.get('arguments', {}).get('path') if payload.get('tool') == 'read_file' else None
            elif event['event_type'] == 'TOOL_COMPLETED':
                if pending in files and payload.get('tool') == 'read_file' and payload.get('result') == files[pending]:
                    read.add(pending)
                pending = None
            elif event['event_type'] == 'TOOL_FAILED':
                pending = None
        required = {p for p in files if p.endswith('.py') or Path(p).name.lower().startswith('readme')}
        return sorted(required - read)

    def context(self, agent):
        files, digest, tests = self.state(agent)
        missing = [p for p in self.required_files if p not in files]
        if not any(p.endswith('.py') and not Path(p).name.startswith('test') for p in files):
            missing.append('Python implementation (.py)')
        if not any(Path(p).name.startswith('test') and p.endswith('.py') for p in files):
            missing.append('unittest test file')
        if not any(Path(p).name.lower().startswith('readme') for p in files):
            missing.append('README with usage instructions')
        own_artifacts = [a for a in self.controller.store.records(self.controller.id, 'artifact') if a['author'] == agent.id]
        review_evidence = []
        if agent.role == "verifier":
            review_evidence = [a['id'] for a in own_artifacts]
            executed = any(e['agent_id'] == agent.id and e['event_type'] == 'TOOL_COMPLETED'
                           and e['payload'].get('tool') == 'run_tests'
                           and e['payload'].get('result', {}).get('snapshot_sha256') == digest
                           and e['payload'].get('result', {}).get('test_selection') == {'start_directory': '.', 'pattern': 'test*.py'}
                           for e in self.controller.store.events(self.controller.id))
            unread = self.unread_files(agent, files)
            if unread:
                next_step = "Inspect the actual current source/tests/README with read_file before passing. Files still unread: " + ', '.join(unread)
            elif not executed:
                next_step = "Independently call run_tests on the saved source with start_directory=. and pattern=test*.py for the full suite. Inspect the candidate and requirements; do not wait for the lead."
            elif self.controller.task.validation_version and not self.independent_checks(agent, digest):
                next_step = "Use run_check with your own assertions for a meaningful edge case or counterexample from the requirements, beyond simply invoking the producer's tests. Fixing source is the lead's job. Then assess EVERY validation_requirements entry, including documentation, with evidence; do not pass missing or unverified requirements."
            elif not review_evidence:
                next_step = "Your independent test execution is already recorded. Inspect source/requirements as needed, then publish_artifact with your independent findings and actual test outcome. Repeating unchanged tests adds no evidence."
            else:
                next_step = "Submit verification_report now, citing your own evidence IDs below. Choose passed, failed or unresolved based on your checks; a failing test or missing requirement must not pass. Do not wait for the lead."
        elif agent.id != self.controller.root_id:
            next_step = "Finish only your assigned subtask and files; coordinate interface questions with your parent. Run focused tests for your module where appropriate. Publish a handoff artifact with filenames, interface details, actual test results and remaining limitations, then complete_agent with that artifact ID. Project-wide missing deliverables below belong to the lead's integration work, not an instruction to overwrite another agent's files. The lead owns the final README, full-suite test, final manifest and independent verification request; do not consume a verifier slot for an intermediate module unless your parent explicitly requests it."
        elif self.rejected_snapshot(digest):
            next_step = "This source snapshot has a failed/unresolved review. Fix the saved files using the review findings, rerun the full suite, then publish a new manifest and request fresh review. Republishing unchanged source cannot clear the rejection."
        elif missing:
            next_step = "Use write_file to create: " + ', '.join(missing) + ". Supply path and actual complete file content. Read/list calls cannot create missing files. A stopped or budget_exhausted worker will never create them; take over its unfinished work."
        elif not tests:
            next_step = "Finish writing source/tests/README, run_tests, inspect failures and fix files. Run again after every source edit. Do not request review of plans or untested code."
        else:
            manifests = [a for a in own_artifacts if isinstance(a['content'], dict)
                         and a['content'].get('source_snapshot_sha256') == digest
                         and isinstance(a['content'].get('filenames'), list)
                         and all(isinstance(p, str) for p in a['content']['filenames'])
                         and sorted(a['content']['filenames']) == sorted(files)]
            reviews = [self.controller._review_status(a['id']) for a in manifests]
            if any(r['status'] == 'passed' for r in reviews):
                next_step = "Current source has passed independent review. Complete with the passed manifest ID from verification_status, if the task requirements are satisfied."
            elif any(r['active_verifier_ids'] for r in reviews):
                next_step = "Independent review is in progress. Use wait for its active_verifier_ids from verification_status. Do not republish the unchanged manifest or start duplicate reviews."
            elif manifests:
                next_step = "Read verification_status. Request verification of an unreviewed current manifest, or fix the source according to failed-review findings and rerun tests."
            else:
                next_step = "Publish a final program manifest whose content contains source_snapshot_sha256 equal to the current hash below, filenames exactly equal to the files list below, and real full-suite test evidence. Then request verification of that manifest ID."
        return {"mode": "python_program", "files": list(files), "required_files": self.required_files, "missing_deliverables": missing, "source_snapshot_sha256": digest,
                "manifest_template": {"source_snapshot_sha256": digest, "filenames": list(files)},
                "own_review_evidence_ids": review_evidence,
                "passing_tests_on_current_source": bool(tests), "next_step": next_step}

    def independent_checks(self, agent, digest):
        return [e for e in self.controller.store.events(self.controller.id)
                if e['agent_id'] == agent.id and e['event_type'] == 'TOOL_COMPLETED'
                and e['payload'].get('tool') == 'run_check'
                and e['payload'].get('result', {}).get('snapshot_sha256') == digest
                and e['payload']['result'].get('success') is True]

    def prerequisites(self, artifacts):
        files, digest, tests = self.state()
        names = list(files)
        missing = [p for p in self.required_files if p not in files]
        if missing:
            return "Create the required output files before review/completion: " + ', '.join(missing)
        if not any(p.endswith(".py") and not Path(p).name.startswith("test") for p in names):
            return "Create actual .py program source with call_tool write_file; a plan or list of intended files is insufficient."
        if not any(Path(p).name.lower().startswith("readme") for p in names):
            return "Save a README with usage instructions using write_file."
        if not tests:
            return "Use run_tests on the current saved files and fix failures before requesting review. No passing execution exists for this source snapshot."
        if any(not isinstance(a["content"], dict) or a["content"].get("source_snapshot_sha256") != digest for a in artifacts):
            return "Publish a NEW program manifest with content.source_snapshot_sha256 set to the current host_workflow.source_snapshot_sha256, filenames and actual test results. Review applies to those exact source bytes."
        for artifact in artifacts:
            claimed = artifact['content'].get('filenames')
            if (not isinstance(claimed, list) or any(not isinstance(p, str) for p in claimed)
                    or len(claimed) != len(set(claimed)) or set(claimed) != set(files)):
                return "Manifest content.filenames must list every actual saved file exactly once. Copy host_workflow.manifest_template into publish_artifact.content; its required keys are source_snapshot_sha256 and filenames. Then request review of the new artifact ID."
        if self.rejected_snapshot(digest):
            return "This source snapshot has a failed/unresolved review. Fix the saved source/tests/README and rerun the full suite before requesting a new review; a new manifest cannot erase the rejection."
        return True

    def review_gate(self, agent, artifact):
        return self.prerequisites([artifact])

    def report_gate(self, agent, verdict):
        if verdict != "passed":
            return True
        _, digest, tested_by = self.state(agent)
        artifact = self.controller._artifact(agent.verification_target)
        if not isinstance(artifact["content"], dict) or artifact["content"].get("source_snapshot_sha256") != digest:
            return "Source changed since the assigned manifest. Submit an unresolved report; the lead must publish and review a new manifest."
        if agent.id not in tested_by:
            return "Run call_tool run_tests yourself on the current source before passing this review. The producer's test run does not count as your independent execution."
        check = self.prerequisites([artifact])
        if check is not True:
            return check
        files = self.state()[0]
        unread = self.unread_files(agent, files)
        if unread:
            return "Read the actual current source/tests/README before passing. Files still unread: " + ', '.join(unread)
        if self.controller.task.validation_version and not self.independent_checks(agent, digest):
            return "Execute your own run_check assertions on the current source before passing; the producer's suite alone is insufficient."
        return True

    def acceptance(self, task, artifacts):
        check = self.prerequisites(artifacts)
        if check is not True:
            return check
        if task.require_verification:
            _, _, tested_by = self.state()
            reports = self.controller.store.records(self.controller.id, "verification")
            for artifact in artifacts:
                if not any(r["artifact_id"] == artifact["id"] and r["verdict"] == "passed" and r["author"] in tested_by for r in reports):
                    return "The independent verifier must run_tests successfully on the current source before completion."
        return True


def enable_program_workflow(controller, workspace):
    workflow = ProgramWorkflow(controller, workspace)
    controller.context_provider = workflow.context
    controller.review_gate = workflow.review_gate
    controller.verification_gate = workflow.report_gate
    controller.acceptance = workflow.acceptance
