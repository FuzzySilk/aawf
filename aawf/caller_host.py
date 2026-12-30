"""Host-configured, loopback-only API for one bounded caller."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
import hashlib
from pathlib import Path
import re
from types import MappingProxyType

from .gui import Dashboard, RunSettingsError, make_server
from .models import Budget
from .role_models import ROLES, model_routes
from .worker_models import worker_routes
from .tools import FileWorkspace


@dataclass(frozen=True)
class CallerGrant:
    budget: Budget
    max_runs: int = 1
    allow_files: bool = False
    allow_python: bool = False
    allow_swarm: bool = False
    worker_catalog: dict = field(default_factory=dict)
    role_catalog: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.budget, Budget) or type(self.max_runs) is not int or self.max_runs < 1:
            raise ValueError('A caller needs a budget and a positive lifetime run limit')
        if type(self.allow_files) is not bool or type(self.allow_python) is not bool or (self.allow_python and not self.allow_files):
            raise ValueError('Python execution requires a file grant')

        if type(self.allow_swarm) is not bool or not isinstance(self.worker_catalog, dict):
            raise ValueError('Expected a swarm permission and worker catalog')
        if not isinstance(self.role_catalog, dict) or set(self.role_catalog) - set(ROLES):
            raise ValueError('Expected model choices by role')
        if (self.worker_catalog or self.role_catalog) and not self.allow_swarm:
            raise ValueError('Model selection requires a swarm grant')
        roles = {}
        for role, options in self.role_catalog.items():
            if not isinstance(options, dict) or any(not isinstance(a, str) or not re.fullmatch(
                    r'[A-Za-z0-9_-]{1,64}', a) for a in options):
                raise ValueError('Expected model aliases for this role')
            roles[role] = MappingProxyType({alias: MappingProxyType(model_routes({role: spec})[role])
                                            for alias, spec in options.items()})
        object.__setattr__(self, 'role_catalog', MappingProxyType(roles))
        catalog = {}
        for alias, spec in self.worker_catalog.items():
            if not isinstance(alias, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', alias):
                raise ValueError('Use short worker model aliases')
            catalog[alias] = MappingProxyType(worker_routes({'1': spec}, 1)['1'])
        object.__setattr__(self, 'worker_catalog', MappingProxyType(catalog))

    def resolve_workers(self, aliases):
        if not isinstance(aliases, dict) or any(
                not isinstance(alias, str) or alias not in self.worker_catalog for alias in aliases.values()):
            raise RunSettingsError('Choose a host-approved worker model alias')
        return {number: dict(self.worker_catalog[alias]) for number, alias in aliases.items()}

    def resolve_roles(self, aliases):
        if not isinstance(aliases, dict) or any(
                not isinstance(alias, str) or alias not in self.role_catalog.get(role, {})
                for role, alias in aliases.items()):
            raise RunSettingsError('Choose a host-approved model alias for this role')
        return {role: dict(self.role_catalog[role][alias]) for role, alias in aliases.items()}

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
    def __init__(self, root, grant, *, demo_only=False, team_root=None, **options):
        self.team_root = team_root
        self.demo_only = demo_only
        self.grant = grant
        super().__init__(root, **options)

    def teams(self):
        from .team_templates import catalog
        if self.demo_only:
            return []
        return [view for _, view in catalog(self.team_root, self.grant).values()]

    def start(self, data):
        if self.demo_only:
            if (not isinstance(data, dict) or set(data) != {'kind', 'request_id'}
                    or data['kind'] != 'demo'):
                raise RunSettingsError('This service accepts only scripted demos')
            return super().start(data)
        if isinstance(data, dict) and 'template' in data:
            from .team_templates import expand
            data = expand(data, self.team_root, self.grant)
        allowed = {'request_id', 'objective', 'acceptance', 'budget', 'fixed_subtasks',
                   'reference_documents', 'required_files', 'project_files', 'python_sandbox', 'acceptance_profile'}
        if self.grant.allow_swarm:
            allowed.update({'preset', 'team', 'swarm_exchange', 'swarm_completion', 'worker_models', 'role_models',
                            'evidence_packets', 'relay_evidence', 'review_packets', 'completion_reserve_percent',
                            'worker_briefs', 'fixed_file_assignments', 'artifact_only'})
        if not isinstance(data, dict) or set(data) - allowed:
            raise RunSettingsError('Caller request includes settings outside its grant')
        if (data.get('python_sandbox') or data.get('project_files')) and not self.grant.allow_python:
            raise RunSettingsError('Python and project imports require a host grant')
        request = dict(data)
        if 'preset' in request:
            if request['preset'] not in ('collaborative_swarm', 'controlled_experiment', 'coordinated_team'):
                raise RunSettingsError('Choose a team preset with required verification')
        else:
            request['mode'] = 'fixed' if request.get('fixed_subtasks') else 'adaptive'
        if 'role_models' in request:
            request['role_models'] = self.grant.resolve_roles(request['role_models'])
        if 'worker_models' in request:
            request['worker_models'] = self.grant.resolve_workers(request['worker_models'])
        if not self.grant.allow_files and request.get('artifact_only', True) is not True:
            raise RunSettingsError('File tools require a host grant')
        request.setdefault('artifact_only', not self.grant.allow_files)
        request['budget'] = self.grant.limits(request.get('budget', {}))
        return super().start(request)

    def resume(self, id_, data):
        if self.demo_only:
            raise RunSettingsError('Scripted demos cannot be resumed')
        if not isinstance(data, dict) or set(data) - {'request_id', 'note', 'budget'}:
            raise RunSettingsError('Caller continuation accepts only a key, note and cumulative limits')
        self.grant.limits(data.get('budget', {}))
        saved = self.snapshot(id_)
        self.grant.limits({**saved['budget'], **data.get('budget', {})})
        context = saved['task_context']
        if not self.grant.allow_swarm and any(context.get(k) for k in (
                'execution_preset', 'swarm_exchange', 'swarm_completion', 'role_models',
                'fixed_file_assignments', 'completion_reserve_percent')):
            raise RunSettingsError('The saved team requires a swarm grant')
        if any(route not in self.grant.worker_catalog.values()
               for route in context.get('worker_models', {}).values()):
            raise RunSettingsError('A saved worker model is no longer granted')
        if context.get('role_models'):
            settings = self.load_settings()
            default = {k: settings.get(k) for k in ('model', 'input_price', 'output_price', 'reasoning_effort')}
            for role, route in context['role_models'].items():
                if route != default and route not in self.grant.role_catalog.get(role, {}).values():
                    raise RunSettingsError('A saved role model is no longer granted')
        if ((saved['task_context'].get('python_sandbox') and not self.grant.allow_python) or
                (not saved['task_context'].get('artifact_only') and not self.grant.allow_files)):
            raise RunSettingsError('The saved task requires capabilities beyond the current grant')
        return super().resume(id_, data)


@contextmanager
def caller_server(root, caller, token, grant, *, port=0, callback_target=None, **host_options):
    """The host supplies the identity, private token, grant and provider settings."""
    if not isinstance(caller, str) or not caller.strip() or not isinstance(grant, CallerGrant):
        raise ValueError('Expected a caller name and host grant')
    workspace = FileWorkspace(Path(root).absolute())
    directory = workspace.path('caller_' + hashlib.sha256(caller.encode()).hexdigest())
    dashboard = CallerDashboard(directory, grant, **host_options)
    dashboard.callbacks = None
    try:
        server = make_server(dashboard, port, caller_token=token)
        try:
            if callback_target:
                from .callbacks import Outbox
                dashboard.callbacks = Outbox(dashboard, callback_target)
            yield server
        finally:
            # Refuse late submissions before draining in-flight HTTP handlers.
            with dashboard.lock:
                dashboard.closed = True
            server.server_close()
    finally:
        try:
            dashboard.close()
        finally:
            if dashboard.callbacks:
                dashboard.callbacks.close()
