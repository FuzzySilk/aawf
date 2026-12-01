"""Host-configured, loopback-only API for one bounded caller."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
from pathlib import Path

from .gui import Dashboard, RunSettingsError, make_server
from .models import Budget
from .tools import FileWorkspace


@dataclass(frozen=True)
class CallerGrant:
    budget: Budget
    max_runs: int = 1
    allow_files: bool = False
    allow_python: bool = False

    def __post_init__(self):
        if not isinstance(self.budget, Budget) or type(self.max_runs) is not int or self.max_runs < 1:
            raise ValueError('A caller needs a budget and a positive lifetime run limit')
        if type(self.allow_files) is not bool or type(self.allow_python) is not bool or (self.allow_python and not self.allow_files):
            raise ValueError('Python execution requires a file grant')

    def limits(self, requested):
        if not isinstance(requested, dict):
            raise RunSettingsError('Expected a budget object')
        ceiling = asdict(self.budget)
        if set(requested) - ceiling.keys():
            raise RunSettingsError('Unknown resource limit')
        effective = asdict(Budget(**{**ceiling, **requested}))
        if any(effective[key] > bound for key, bound in ceiling.items()):
            raise RunSettingsError('Requested cumulative limits exceed the caller grant')
        return effective


class CallerDashboard(Dashboard):
    def __init__(self, root, grant, **options):
        self.grant = grant
        super().__init__(root, **options)

    def start(self, data):
        allowed = {'request_id', 'objective', 'acceptance', 'budget', 'fixed_subtasks',
                   'reference_documents', 'required_files', 'project_files', 'python_sandbox', 'acceptance_profile'}
        if not isinstance(data, dict) or set(data) - allowed:
            raise RunSettingsError('Caller request includes settings outside its grant')
        if (data.get('python_sandbox') or data.get('project_files')) and not self.grant.allow_python:
            raise RunSettingsError('Python and project imports require a host grant')
        return super().start({**data, 'mode': 'fixed' if data.get('fixed_subtasks') else 'adaptive',
                              'artifact_only': not self.grant.allow_files,
                              'budget': self.grant.limits(data.get('budget', {}))})

    def resume(self, id_, data):
        if not isinstance(data, dict) or set(data) - {'request_id', 'note', 'budget'}:
            raise RunSettingsError('Caller continuation accepts only a key, note and cumulative limits')
        self.grant.limits(data.get('budget', {}))
        saved = self.snapshot(id_)
        self.grant.limits({**saved['budget'], **data.get('budget', {})})
        if ((saved['task_context'].get('python_sandbox') and not self.grant.allow_python) or
                (not saved['task_context'].get('artifact_only') and not self.grant.allow_files)):
            raise RunSettingsError('The saved task requires capabilities beyond the current grant')
        return super().resume(id_, data)


@contextmanager
def caller_server(root, caller, token, grant, *, port=0, **host_options):
    """The host supplies the identity, private token, grant and provider settings."""
    if not isinstance(caller, str) or not caller.strip() or not isinstance(grant, CallerGrant):
        raise ValueError('Expected a caller name and host grant')
    workspace = FileWorkspace(Path(root).absolute())
    directory = workspace.path('caller_' + hashlib.sha256(caller.encode()).hexdigest())
    dashboard = CallerDashboard(directory, grant, **host_options)
    try:
        server = make_server(dashboard, port, caller_token=token)
        try:
            yield server
        finally:
            server.server_close()
    finally:
        dashboard.close()
