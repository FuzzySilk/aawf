"""Host-managed expert briefs and named team layouts for scoped callers."""
import json
import re

from .gui import RunSettingsError, validate_request
from .service import _private_file, _unique, load

STARTER = {
    'version': 1,
    'roles': {
        'analyst': {'name': 'Evidence analyst',
                    'brief': 'Reconstruct the facts. Identify missing evidence and check the arithmetic.'},
        'skeptic': {'name': 'Critical reviewer',
                    'brief': 'Find counterexamples and challenge assumptions. Explain what would change your conclusion.'},
        'operator': {'name': 'Operations planner',
                     'brief': 'Propose practical actions, owners, rollback steps and measurable checks.'},
    },
    'teams': {
        'investigation': {'layout': 'swarm', 'workers': ['analyst', 'skeptic', 'operator'],
                          'exchange': 'autonomous', 'completion': 'accounted', 'verifier_slots': 2},
        'release-plan': {'layout': 'team', 'workers': ['operator', 'skeptic'], 'verifier_slots': 1},
    },
}
_LOCKED = {'team', 'preset', 'fixed_subtasks', 'worker_models', 'role_models',
           'swarm_exchange', 'swarm_completion', 'worker_briefs'}


def _check(valid, message):
    if not valid:
        raise RunSettingsError(message)


def _catalog(value):
    return (isinstance(value, dict) and 1 <= len(value) <= 64 and
            all(re.fullmatch('[a-zA-Z0-9_-]{1,64}', key) for key in value))


def _compile(name, spec, roles, grant):
    _check(isinstance(spec, dict) and not set(spec) - {
        'layout', 'workers', 'exchange', 'completion', 'role_models', 'max_active_solvers', 'verifier_slots'},
        'Unknown team template fields')
    workers = spec.get('workers')
    _check(isinstance(workers, list) and 2 <= len(workers) <= 30 and
           all(isinstance(k, str) and k in roles for k in workers) and len(set(workers)) == len(workers),
           'Choose at least two distinct registered worker roles')
    aliases = {str(i): roles[k]['model'] for i, k in enumerate(workers, 1) if 'model' in roles[k]}
    routes = spec.get('role_models', {})
    briefs = [roles[k]['name'] + ' - ' + roles[k]['brief'] for k in workers]
    options = dict(verifier_slots=spec.get('verifier_slots', 1),
                   max_active_solvers=spec.get('max_active_solvers', 2))
    _check(all(type(v) is int and v > 0 for v in options.values()), 'Use positive integer slot limits')
    settings = dict(team=options, worker_models=aliases, role_models=routes)
    if spec.get('layout') == 'swarm':
        options['approaches'] = briefs
        settings.update(preset='collaborative_swarm', swarm_exchange=spec.get('exchange', 'autonomous'),
                        swarm_completion=spec.get('completion', 'strict'))
    else:
        _check(spec.get('layout') == 'team' and not {'exchange', 'completion'}.intersection(spec),
               'Choose swarm or team. Only a swarm takes exchange and completion settings')
        settings.update(preset='coordinated_team', fixed_subtasks=briefs)
    # Validate through the same admission rules as a live submission without contacting providers.
    validate_request(dict(settings, request_id='template-check', objective='Validate saved team',
                          budget=grant.limits({}), artifact_only=True,
                          worker_models=grant.resolve_workers(aliases), role_models=grant.resolve_roles(routes)))
    preview = dict(name=name, layout=spec['layout'], required_slots=1 + len(workers) + options['verifier_slots'],
                   workers=[dict(role=k, name=roles[k]['name'], model=roles[k].get('model')) for k in workers],
                   role_models=routes, verifier_slots=options['verifier_slots'],
                   max_active_solvers=options['max_active_solvers'])
    if spec['layout'] == 'swarm':
        preview.update(exchange=settings['swarm_exchange'], completion=settings['swarm_completion'])
    return settings, preview


def catalog(root, grant):
    if not grant.allow_swarm or root is None or not root.path('teams.json').exists():
        return {}
    try:
        data = json.loads(root.read('teams.json').lstrip('\ufeff'), object_pairs_hook=_unique)
        _check(isinstance(data, dict) and set(data) == {'version', 'roles', 'teams'}
               and type(data['version']) is int and data['version'] == 1
               and _catalog(data['roles']) and _catalog(data['teams']), 'Expected a v1 role and team library')
        roles = data['roles']
        for role in roles.values():
            _check(isinstance(role, dict) and not set(role) - {'name', 'brief', 'model'}
                   and all(isinstance(role.get(k), str) and role[k].strip() and len(role[k]) <= n
                           for k, n in [('name', 80), ('brief', 3900)]), 'Invalid role name or brief')
            if 'model' in role:
                grant.resolve_workers({'1': role['model']})
        return {k: _compile(k, spec, roles, grant) for k, spec in data['teams'].items()}
    except RunSettingsError:
        raise
    except (ValueError, RecursionError, TypeError, OverflowError):
        raise RunSettingsError('Invalid teams.json. Check layout, roles, policies and granted slots.') from None


def expand(data, root, grant):
    request = dict(data)
    key = request.pop('template')
    _check(not _LOCKED.intersection(request), 'Choose a saved template or explicit team settings')
    library = catalog(root, grant)
    _check(isinstance(key, str) and key in library, 'Choose an available team template')
    request.update(library[key][0])
    return request


def manage(args):
    root, _, _, mode, grant = load(args.service_dir)
    _check(mode == 'live' and grant.allow_swarm, 'Use a live service directory with allow_swarm enabled')
    if args.init:
        _private_file(root.path('teams.json'), json.dumps(STARTER, indent=2) + '\n')
    print(json.dumps([preview for _, preview in catalog(root, grant).values()], indent=2))
    return 0
