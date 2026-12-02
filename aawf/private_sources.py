"""Per-agent text workspaces for controlled programming and document tasks."""
import asyncio
import tempfile
from pathlib import Path

from .project_inputs import validate_files, validate_paths
from .store import canonical
from .tools import FileWorkspace, Permission, PolicyDenied, Registry, Tool


def validate_private_sources(files):
    validate_files(files)
    if len(canonical(files).encode()) > 32000:
        raise ValueError('Private source inputs must fit within 32 KB')
    return files


def replacement(files, name, arguments):
    expected = {'path', 'content'} if name == 'write_file' else {'path', 'old_text', 'new_text'}
    if name not in ('edit_file', 'write_file') or set(arguments) != expected:
        raise ValueError('Unexpected private mutation arguments')
    path = arguments['path']
    validate_paths([path])
    if name == 'edit_file' and path not in files:
        raise ValueError('File is absent from your workspace')
    content = (arguments['content'] if name == 'write_file' else
               FileWorkspace.edited_content(files[path], arguments['old_text'], arguments['new_text']))
    updated = {**files, path: content}
    validate_files(updated)
    if len(canonical(updated).encode()) > 32000:
        raise ValueError('Private workspace exceeds 32 KB')
    return content


def unscoped(**arguments):
    raise PolicyDenied('Private file tools require an authenticated controller agent')


class PrivateSources:
    def __init__(self, controller, files):
        validate_private_sources(files)
        self.c = controller
        self.seed = files.copy()
        self.registry = Registry([
            Tool('read_file', 'Read your private text file', unscoped, parameters={'path': 'relative path'}),
            Tool('list_files', 'List your private files', unscoped),
            Tool('write_file', 'Write one file in your private workspace', unscoped, Permission.REVIEW_AFTER,
                 parameters={'path': 'relative path', 'content': 'text'}),
            Tool('edit_file', 'Replace one matching fragment in your private workspace', unscoped, Permission.REVIEW_AFTER,
                 parameters={'path': 'relative path', 'old_text': 'old fragment', 'new_text': 'new fragment'}),
            Tool('snapshot_file', 'Publish the current private file version for handoff by artifact reference', unscoped,
                 Permission.REVIEW_AFTER, parameters={'path': 'relative path'}),
        ])
        self.environment = controller.task.context.get('private_test_environment')
        self.test_lock = asyncio.Lock()
        self.cleanup_failed = False
        if self.environment:
            from .dependencies import validate_environment
            validate_environment(self.environment)
            self.registry.register(Tool('run_tests', 'Run unittest in a disposable Docker copy of your visible files',
                                        unscoped, parameters={}))

    def files(self, agent):
        files = self.seed.copy()
        if agent.role == 'verifier' and agent.verification_target:
            target = self.c._artifact(agent.verification_target)
            if target['type'] == 'private_source_snapshot':
                source = target['content']
                files[source['path']] = source['content']
        for row in self.c.store.records(self.c.id, 'private_file'):
            if row['author'] == agent.id:
                files[row['path']] = row['content']
        return files

    async def invoke(self, agent, name, arguments):
        keys = self.registry.get(name).parameters or {}
        if set(arguments) != set(keys):
            raise ValueError('Unexpected private file arguments')
        files = self.files(agent)
        if name == 'run_tests':
            from .sandbox import DockerPython, sandbox_status
            async with self.test_lock:
                if self.cleanup_failed:
                    raise PolicyDenied('Private test execution stopped after a failed container cleanup')
                state = await asyncio.to_thread(sandbox_status, self.environment['profile'], self.environment['image_id'])
                if not state['ready']:
                    raise PolicyDenied('The saved private test environment is unavailable')
                with tempfile.TemporaryDirectory(prefix='aawf-private-tests-') as directory:
                    workspace = FileWorkspace(Path(directory))
                    for path, content in files.items():
                        workspace.write(path, content)
                    runner = DockerPython(workspace, self.environment['image_id'], self.environment)
                    try:
                        return await runner.run_tests()
                    finally:
                        self.cleanup_failed = runner.cleanup_failed
        if name == 'list_files':
            return sorted(files)
        path = arguments['path']
        validate_paths([path])
        if name != 'write_file' and path not in files:
            raise ValueError('File is absent from your workspace')
        if name == 'read_file':
            return files[path]
        if agent.role == 'verifier':
            raise PolicyDenied('Review the assigned immutable source artifact')
        if name == 'snapshot_file':
            return self.c._publish(agent, 'private_source_snapshot', path, {'path': path})
        content = replacement(files, name, arguments)
        if files.get(path) == content:
            return {'path': path, 'changed': False}
        record = {'id': agent.id + '/' + path, 'author': agent.id, 'path': path, 'content': content}
        self.c.store.put(self.c.id, 'private_file', record, 'PRIVATE_FILE_WRITTEN', agent.id)
        return {'path': path, 'changed': True}

    def snapshot(self, agent, content):
        if (not isinstance(content, dict) or set(content) != {'path'} or agent.role == 'verifier'
                or 'snapshot_file' not in agent.tools):
            raise PolicyDenied('A solver may snapshot one file from its own workspace')
        path = content['path']
        validate_paths([path])
        files = self.files(agent)
        if path not in files:
            raise ValueError('File is absent from your workspace')
        return {'path': path, 'content': files[path]}
