"""One human decision per restricted CLI file mutation."""
import asyncio
import json
import secrets
import sys

from .file_recovery import observed


class TerminalApproval:
    def __init__(self, workspace):
        self.workspace = workspace
        self.lock = asyncio.Lock()

    async def __call__(self, tool, arguments, agent):
        if tool not in {'edit_file', 'write_file'} or not sys.stdin.isatty():
            return False
        async with self.lock:
            path = arguments.get('path')
            before = observed(self.workspace, path)
            token = secrets.token_hex(5)
            # Escape terminal control characters in model-supplied text.
            print(json.dumps(dict(agent=agent, tool=tool, arguments=arguments, before_sha256=before),
                             ensure_ascii=True, indent=2), file=sys.stderr)
            print(f'Type {token} to approve this invocation, or press Enter to deny: ', end='', file=sys.stderr, flush=True)
            # A cancellable console reader keeps the controller and its timeout
            # responsive even when the operator leaves a prompt unanswered.
            proc = await asyncio.create_subprocess_exec(sys.executable, '-I', '-S', '-c',
                'import sys; sys.exit(0 if sys.stdin.readline().strip() == sys.argv[1] else 1)', token)
            try:
                return await proc.wait() == 0 and observed(self.workspace, path) == before
            finally:
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                    await proc.wait()
