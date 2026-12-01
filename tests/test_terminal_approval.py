from contextlib import redirect_stderr
import io
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from aawf.operator_approval import TerminalApproval
from aawf.tools import FileWorkspace


class TerminalTests(unittest.IsolatedAsyncioTestCase):
    async def test_operator_approved_but_target_changed(self):
        with tempfile.TemporaryDirectory() as directory:
            ws = FileWorkspace(directory)
            ws.write('sample.txt','before')
            class Console:
                returncode = 0
                async def wait(self):
                    ws.write('sample.txt','concurrent change')
                    return 0
            with patch('sys.stdin.isatty',return_value=True), redirect_stderr(io.StringIO()), patch(
                    'asyncio.create_subprocess_exec',new=AsyncMock(return_value=Console())):
                self.assertFalse(await TerminalApproval(ws)('write_file',{'path':'sample.txt','content':'new'},'worker'))
            self.assertEqual(ws.read('sample.txt'),'concurrent change')
