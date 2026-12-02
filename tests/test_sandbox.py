import asyncio
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from aawf.sandbox import DockerPython, capture_command, sandbox_status, source_snapshot, source_zip
from aawf.tools import FileWorkspace, PolicyDenied


IMAGE_ID = "sha256:" + "a" * 64


class SandboxUnitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = FileWorkspace(Path(self.tmp.name) / "files")
        self.runner = DockerPython(self.workspace, IMAGE_ID)

    def tearDown(self):
        self.tmp.cleanup()

    async def test_snapshot_and_zip_only_include_confined_source(self):
        self.workspace.write("app.py", "print('hello')")
        self.workspace.write("tests/test_app.py", "# test source")
        self.workspace.write(".env", "PRIVATE_KEY=must-not-leave")
        (Path(self.tmp.name) / "result.json").write_text("private trace")
        files, manifest, first_hash = source_snapshot(self.workspace.root)
        self.assertEqual(set(files), {"app.py", "tests/test_app.py"})
        self.assertEqual(len(manifest), 2)
        with zipfile.ZipFile(io.BytesIO(source_zip(self.workspace.root))) as archive:
            self.assertEqual(set(archive.namelist()), set(files))
            self.assertEqual(archive.read("app.py").decode(), files["app.py"])
        self.workspace.write("app.py", "print('changed')")
        self.assertNotEqual(first_hash, source_snapshot(self.workspace.root)[2])

    async def test_invalid_paths_args_and_limits_never_launch_docker(self):
        self.workspace.write("app.py", "pass")
        with patch("aawf.sandbox.capture_command") as command:
            for path in ("../host.py", "C:/host.py", "-c", "missing.py"):
                with self.subTest(path=path), self.assertRaises((ValueError, PolicyDenied)):
                    await self.runner.run_python(path)
            for timeout in (0, 61, True, 1.2):
                with self.assertRaises(ValueError):
                    await self.runner.run_python("app.py", timeout_seconds=timeout)
            with self.assertRaises(ValueError):
                await self.runner.run_python("app.py", args="--help")
            with self.assertRaises(ValueError):
                await self.runner.run_tests(pattern="../../*.py")
            command.assert_not_called()

    async def test_snapshot_refuses_oversize_and_hardlinked_files(self):
        for index in range(5):
            self.workspace.write(f"{index}.txt", "x" * 900000)
        with self.assertRaises(ValueError):
            source_snapshot(self.workspace.root)
        for item in self.workspace.root.iterdir():
            item.unlink()  # Exact fixture files, never a recursive shell operation.
        external = Path(self.tmp.name) / "private.txt"
        external.write_text("private")
        os.link(external, self.workspace.root / "linked.txt")
        files, _, _ = source_snapshot(self.workspace.root)
        self.assertEqual(files, {})

    async def test_cli_output_timeout_and_cancellation_are_bounded(self):
        result = await capture_command([sys.executable, "-c", "print('x'*50000)"], limit=1000)
        self.assertEqual(result["stopped_reason"], "output_limit")
        self.assertLessEqual(len(result["stdout"]) + len(result["stderr"]), 1000)
        result = await capture_command([sys.executable, "-c", "import time; time.sleep(10)"], timeout=.1)
        self.assertEqual(result["stopped_reason"], "timeout")
        job = asyncio.create_task(capture_command([sys.executable, "-c", "import time; time.sleep(10)"], timeout=20))
        await asyncio.sleep(.1)
        job.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(job, 3)

    async def test_runner_uses_fixed_isolation_and_always_removes_own_container(self):
        self.workspace.write("app.py", "pass")
        calls = []
        async def command(args, **kwargs):
            calls.append((args, kwargs))
            if args[1] == "start":
                raise asyncio.CancelledError()
            return {"exit_code": 0, "stdout": "", "stderr": "", "stopped_reason": None}
        with patch("aawf.sandbox.capture_command", side_effect=command):
            with self.assertRaises(asyncio.CancelledError):
                await self.runner.run_python("app.py")
        create = calls[0][0]
        for value in ("--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                      "--user=65534:65534", "--memory=256m", "--pids-limit=64", "--cpus=1"):
            self.assertIn(value, create)
        self.assertNotIn("--mount", create)
        self.assertNotIn("--privileged", create)
        self.assertNotIn("--env-file", create)
        self.assertEqual(calls[-1][0], ["docker", "rm", "-f", create[create.index("--name") + 1]])
        payload = json.loads(calls[1][1]["data"])
        self.assertEqual(payload["files"], {"app.py": "pass"})

    async def test_unavailable_engine_and_remote_endpoint_fail_closed(self):
        with patch("aawf.sandbox.shutil.which", return_value=None):
            self.assertFalse(sandbox_status()["ready"])
        with patch("aawf.sandbox.shutil.which", return_value="docker"), patch.dict(os.environ, {"DOCKER_HOST": "tcp://remote:2375"}):
            self.assertIn("remote", sandbox_status()["message"])
        with patch("aawf.sandbox.shutil.which", return_value="docker"), patch.dict(os.environ, {"DOCKER_HOST": "unix:///socket"}), patch("aawf.sandbox._probe", side_effect=OSError()):
            self.assertFalse(sandbox_status()["ready"])
        remote = subprocess.CompletedProcess([], 0, stdout='tcp://remote:2375', stderr='')
        with patch("aawf.sandbox.shutil.which", return_value="docker"), patch.dict(os.environ, {"DOCKER_HOST": "unix:///local", "DOCKER_CONTEXT": "remote"}), patch("aawf.sandbox._probe", return_value=remote):
            self.assertIn('remote', sandbox_status()['message'])

    async def test_cleanup_failure_disables_further_execution(self):
        self.workspace.write("app.py", "pass")
        async def command(args, **kwargs):
            return {"exit_code": 1 if args[1] == "rm" else 0, "stdout": "", "stderr": "", "stopped_reason": None}
        with patch("aawf.sandbox.capture_command", side_effect=command) as calls:
            with self.assertRaisesRegex(RuntimeError, "cleanup failed"):
                await self.runner.run_python("app.py")
            count = calls.call_count
            with self.assertRaisesRegex(ValueError, "disabled"):
                await self.runner.run_python("app.py")
            self.assertEqual(count, calls.call_count)

    async def test_create_completing_after_startup_deadline_is_removed_without_start(self):
        self.workspace.write("app.py", "pass")
        calls = []
        async def command(args, **kwargs):
            calls.append(args)
            await asyncio.sleep(0)
            return {"exit_code": 0, "stdout": "", "stderr": "", "stopped_reason": None}
        with patch("aawf.sandbox.capture_command", side_effect=command), patch(
                "aawf.sandbox.asyncio.wait_for", side_effect=asyncio.TimeoutError):
            with self.assertRaisesRegex(ValueError, "creation timed out"):
                await self.runner.run_python("app.py")
        self.assertEqual([args[1] for args in calls], ["create", "rm"])
        self.assertEqual(calls[-1][-1], calls[0][calls[0].index("--name") + 1])
        self.assertFalse(self.runner.cleanup_failed)


@unittest.skipUnless(os.environ.get("AAWF_DOCKER_TESTS") == "1", "Set AAWF_DOCKER_TESTS=1 for real Docker isolation tests")
class DockerIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_independent_probe_finds_bug_green_producer_suite_missed_and_discards_writes(self):
        self.workspace.write('app.py', 'def absolute(value):\n    return value\n')
        self.workspace.write('test_app.py', 'import unittest\nfrom app import absolute\nclass Tests(unittest.TestCase):\n    def test_positive(self): self.assertEqual(absolute(4), 4)\n')
        before = source_snapshot(self.workspace.root)[2]
        self.assertTrue((await self.runner.run_tests())['success'])
        probe = await self.runner.run_check('from app import absolute\nassert absolute(-4) == 4, "negative input failed"\n')
        self.assertFalse(probe['success'])
        self.assertIn('negative input failed', probe['stderr'])
        self.assertEqual(probe['snapshot_sha256'], before)
        probe = await self.runner.run_check('from pathlib import Path\nPath("app.py").write_text("changed inside container")\nprint("disposable")')
        self.assertTrue(probe['success'])
        self.assertEqual(source_snapshot(self.workspace.root)[2], before)

    @classmethod
    def setUpClass(cls):
        state = sandbox_status()
        if not state["ready"]:
            raise RuntimeError(state["message"])
        cls.image_id = state["image_id"]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = FileWorkspace(Path(self.tmp.name) / "files")
        self.runner = DockerPython(self.workspace, self.image_id)

    def tearDown(self):
        self.tmp.cleanup()

    async def test_awk_program_and_saved_regression_detect_wrong_total(self):
        self.workspace.write('totals.awk', '{ total += $2 } END { print total }')
        self.workspace.write('n=9.txt', 'apples 2\npears 5\n')
        initial = await self.runner.run_awk('totals.awk', 'n=9.txt')
        self.assertTrue(initial['success'], initial)
        self.assertEqual(initial['stdout'].strip(), '7')
        self.assertEqual(initial['snapshot_sha256'], source_snapshot(self.workspace.root)[2])
        self.workspace.write('test_total.py', "import subprocess,unittest\nclass Total(unittest.TestCase):\n"
            " def test_total(self):\n  self.assertEqual(subprocess.check_output(['/usr/bin/awk','-f','totals.awk','./n=9.txt'],text=True).strip(),'7')\n")
        self.assertTrue((await self.runner.run_tests())['success'])
        self.workspace.write('totals.awk', 'END { print 0 }')
        self.assertFalse((await self.runner.run_tests())['success'])

    async def test_sql_fixture_query_and_isolation(self):
        self.workspace.write('seed.sql', 'create table items(n); insert into items values (2),(5);')
        self.workspace.write('total.sql', 'select sum(n) as total from items')
        result = await self.runner.run_sql('total.sql', 'seed.sql')
        self.assertTrue(result['success'], result)
        self.assertEqual(json.loads(result['stdout']), dict(columns=['total'], rows=[[7]], truncated=False))
        self.assertEqual(result['snapshot_sha256'], source_snapshot(self.workspace.root)[2])
        self.assertFalse((await self.runner.run_sql('total.sql'))['success'])
        self.workspace.write('bad.sql', "attach database '/tmp/other.db' as other")
        self.assertFalse((await self.runner.run_sql('bad.sql'))['success'])

    async def test_real_python_tests_and_discarded_runtime_writes(self):
        self.workspace.write("maths.py", "def total(a,b): return a+b\n")
        self.workspace.write("test_maths.py", "import unittest\nfrom maths import total\nclass Tests(unittest.TestCase):\n def test_total(self): self.assertEqual(total(2,3),5)\n")
        result = await self.runner.run_tests()
        self.assertTrue(result["success"], result)
        self.assertIn("Ran 1 test", result["stderr"])
        self.assertEqual(result["snapshot_sha256"], source_snapshot(self.workspace.root)[2])
        self.workspace.write("app.py", "from pathlib import Path\nimport sys\nPath('runtime.txt').write_text('discard')\nprint(sys.argv[1])\n")
        result = await self.runner.run_python("app.py", ["argument with spaces"])
        self.assertTrue(result["success"], result)
        self.assertIn("argument with spaces", result["stdout"])
        self.assertFalse((self.workspace.root / "runtime.txt").exists())

    async def test_failure_and_no_tests_are_not_passes(self):
        self.workspace.write("app.py", "raise RuntimeError('deliberate failure')\n")
        result = await self.runner.run_python("app.py")
        self.assertFalse(result["success"])
        self.assertIn("deliberate failure", result["stderr"])
        result = await self.runner.run_tests()
        self.assertFalse(result["success"])
        self.assertIn("No tests discovered", result["stderr"])

    async def test_worker_suite_needs_a_real_passing_case(self):
        cases = """import unittest
class T(unittest.TestCase):
    @unittest.skip('fixture')
    def test_skip(self): pass
    @unittest.expectedFailure
    def test_known(self): self.assertEqual(1, 2)
"""
        self.workspace.write("test_worker.py",cases)
        result = await self.runner.run_tests()
        self.assertFalse(result["success"])
        self.assertIn("No passing test cases",result["stderr"])
        self.workspace.write("test_worker.py",cases+"    def test_ok(self): self.assertEqual(sum([2,3]),5)\n")
        self.assertTrue((await self.runner.run_tests())["success"])

    async def test_container_has_no_credentials_host_mounts_or_network(self):
        self.workspace.write("isolation.py", """import os,socket
assert os.getuid() == 65534
assert 'OPENAI_API_KEY' not in os.environ
assert not os.path.exists('/var/run/docker.sock')
try:
 open('/outside.txt','w').write('escape')
 raise AssertionError('root filesystem writable')
except OSError: pass
try:
 socket.create_connection(('1.1.1.1',443),timeout=1)
 raise AssertionError('network is available')
except OSError: pass
print('isolation checks passed')
""")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "fake-test-canary"}):
            result = await self.runner.run_python("isolation.py")
        self.assertTrue(result["success"], result)
        self.assertIn("isolation checks passed", result["stdout"])

    async def test_timeout_output_cap_and_stop_remove_container(self):
        self.workspace.write("slow.py", "import time\ntime.sleep(100)\n")
        calls = []
        original = capture_command
        async def record(args, **kwargs):
            if args[1] == "create":
                calls.append(args[args.index("--name") + 1])
            return await original(args, **kwargs)
        with patch("aawf.sandbox.capture_command", side_effect=record):
            result = await self.runner.run_python("slow.py", timeout_seconds=1)
            self.assertFalse(result["success"])
            self.workspace.write("flood.py", "while True: print('x'*4096)\n")
            result = await self.runner.run_python("flood.py")
            self.assertEqual(result["stopped_reason"], "output_limit")
            job = asyncio.create_task(self.runner.run_python("slow.py"))
            await asyncio.sleep(1)
            job.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await job
        for name in calls:
            result = await original(["docker", "container", "inspect", name])
            self.assertNotEqual(result["exit_code"], 0, "Sandbox container was not removed")
