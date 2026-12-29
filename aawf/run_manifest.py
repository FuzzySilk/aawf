"""Build a task-scoped run manifest using the host audit trail, including continuations."""
import hashlib
from collections import Counter

from .benchmarks import ScriptedProvider
from .identity import agent_names
from .ollama import OllamaProvider
from .providers import OpenAIProvider
from .store import canonical


def backend_settings(backend):
    if backend is None or isinstance(backend, ScriptedProvider):
        return {'kind': 'scripted'}
    if isinstance(backend, OpenAIProvider):
        return {'kind': getattr(backend, 'provider', 'openai'), 'model': backend.model, 'reasoning_effort': backend.reasoning_effort,
                'timeout_seconds': backend.timeout, 'input_usd_per_million': backend.input_price,
                'output_usd_per_million': backend.output_price}
    if isinstance(backend, OllamaProvider):
        return {'kind':'ollama', 'model':backend.model, 'timeout_seconds':backend.timeout}
    return {'kind': 'custom', 'adapter': type(backend).__name__}


def session_configuration(controller):
    provider = controller.provider
    routes, call_cap = ({'all agents': provider}, None)
    # Trusted routers can identify their backends without serializing clients or credentials.
    if callable(getattr(type(provider), 'manifest_routes', None)):
        routes, call_cap = provider.manifest_routes()
    tools = {}
    for name in controller.tools.names():
        tool = controller.tools.get(name)
        tools[name] = {'permission': tool.permission.value, 'risk': tool.risk, 'cost': tool.cost}
    hooks = {}
    for name in ('approval', 'acceptance', 'context_provider', 'review_gate', 'verification_gate'):
        callback = getattr(controller, name)
        if callback is not None:
            hooks[name] = getattr(callback, '__qualname__', type(callback).__qualname__)
    return {'adapter': type(provider).__name__, 'routes': {k: backend_settings(v) for k, v in routes.items()},
            'session_call_cap': call_cap, 'tools': tools, 'host_hooks': hooks}


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def task_settings(task):
    context = task.get('context') or {}
    features = task.get('features') or {}
    org = task.get('organization') or {}
    mode = features.get('mode')
    subtasks = task.get('fixed_subtasks', [])
    workers = org.get('workers')
    if workers is None and mode in ('single', 'fixed'):
        workers = 0 if mode == 'single' else len(subtasks)
    settings = {k: task.get(k) for k in ('objective', 'acceptance_criteria', 'constraints', 'budget',
                'require_verification', 'validation_version', 'features', 'organization', 'fixed_subtasks')}
    settings['requested_workers'] = workers
    settings['strategy'] = org.get('strategy') or {'fixed': 'decomposition', 'single': 'direct',
                                                   'adaptive': 'decomposition'}.get(mode)
    communication = org.get('communication')
    if mode and communication in (None, 'legacy'):
        communication = ('single agent' if mode == 'single' else 'parent/child messages' if
                         mode == 'fixed' or features.get('peer_messaging') is False else
                         'direct peer messages' if features.get('peer_messaging') is True else None)
    settings['communication'] = communication
    settings['synthesis'] = 'lead selects the final deliverable' if mode in ('fixed', 'adaptive') else (
        'single agent delivers' if mode == 'single' else None)
    verification = org.get('verification')
    if verification is None and task.get('require_verification') is not None:
        if task['require_verification']:
            verification = 'required'
        elif mode == 'single' or features.get('verification') is False:
            verification = 'disabled'
        elif features.get('verification') is True:
            verification = 'optional'
    settings['verification'] = verification
    settings['worker_briefs'] = [{'worker': b['worker'], 'share_with_verifiers': b.get('share_with_verifiers', False),
                                 'text_sha256': hashlib.sha256(b['text'].encode()).hexdigest()}
                                for b in task.get('worker_briefs', [])]
    # Context can contain arbitrary caller data, including raw source or private URLs.
    # Fingerprint every input; copy only the host's named configuration fields.
    settings['input_sha256'] = {key: digest(value) for key, value in context.items()}
    selected = {}
    for key in ('execution_preset', 'artifact_only', 'python_sandbox', 'python_profile', 'case',
                'web_search_cost', 'reviewed_program_summary'):
        if key in context and isinstance(context[key], (str, int, float, bool)):
            selected[key] = context[key]
    for key, fields in {
        'execution_environment': ('profile', 'image_id', 'lock_sha256'),
        'host_acceptance': ('version', 'profile', 'check_sha256'),
        'candidate_contract': ('name', 'version', 'deliverable_type', 'implementation_sha256', 'inputs_sha256',
                               'max_checks', 'correction_limit', 'worker_submission_required', 'completed_attempts_required'),
        'web_research': ('max_requests', 'search', 'max_searches'),
        'research_contract': ('version',), 'recovery_finalization': ('version',),
        'project_input': ('sha256', 'bytes', 'file_count')
    }.items():
        value = context.get(key)
        if isinstance(value, dict):
            selected[key] = {field: value[field] for field in fields
                             if field in value and isinstance(value[field], (str, int, float, bool))}
    if 'project_input' in selected and isinstance(context['project_input'].get('files'), list):
        selected['project_input']['files'] = [
            {k: row[k] for k in ('path', 'bytes', 'sha256') if isinstance(row.get(k), (str, int))}
            for row in context['project_input']['files'] if isinstance(row, dict)]
    settings['task_context'] = selected
    return settings


def changes(before, after, prefix=''):
    fields = []
    for key in sorted(before.keys() | after.keys()):
        name = prefix + key
        if key not in before or key not in after:
            fields.append(name)
        elif isinstance(before[key], dict) and isinstance(after[key], dict):
            fields.extend(changes(before[key], after[key], name + '.'))
        elif before[key] != after[key]:
            fields.append(name)
    return fields


def run_manifest(data):
    manifest = {'schema_version': 1, 'task_id': data.get('task_id'), 'audit_intact': data.get('integrity'),
                'sessions': [], 'agents': [], 'outcome': 'unrecorded'}
    if manifest['audit_intact'] is not True:
        return manifest
    sessions = manifest['sessions']
    roster = {}
    for event in data.get('events', []):
        kind, p = event['event_type'], event['payload']
        if kind in ('TASK_STARTED', 'TASK_RESUMED'):
            task = p if kind == 'TASK_STARTED' else p['task']
            sessions.append({'number': len(sessions) + 1, 'start': kind, 'timestamp': event.get('timestamp'),
                             'settings': task_settings(task), 'runtime': None, 'agent_requests': {}, 'agents_created': [],
                             'outcome': 'unrecorded', 'model_usage_by_role': {}})
        elif sessions:
            session = sessions[-1]
            if p.get('kind') == 'agent' and isinstance(p.get('record'), dict):
                agent = p['record']
                roster[agent['id']] = agent
                if kind in ('AGENT_STARTED', 'AGENT_SPAWNED'):
                    session['agents_created'].append(agent['id'])
            elif kind == 'SESSION_CONFIGURED':
                session['runtime'] = p
            elif kind == 'MODEL_REQUESTED' and event.get('agent_id'):
                actor = event['agent_id']
                calls = session['agent_requests']
                calls[actor] = calls.get(actor, 0) + 1
            elif kind in ('MODEL_COMPLETED', 'MODEL_FAILED'):
                role = roster.get(event.get('agent_id'), {}).get('role', 'unknown')
                usage = session['model_usage_by_role'].setdefault(role, {'calls': 0, 'tokens': 0, 'cost': 0, 'uncertain_calls': 0})
                usage['calls'] += 1
                usage['tokens'] += event.get('token_cost', 0)
                charge = p.get('cost', 0) if kind == 'MODEL_COMPLETED' else event.get('tool_cost', 0)
                usage['cost'] = round(usage['cost'] + charge, 12)
                usage['uncertain_calls'] += int(bool(p.get('usage_uncertain')))
            elif kind == 'TASK_COMPLETED':
                result = p.get('record', {})
                session['outcome'] = result.get('status', 'unrecorded')
                session['verified'] = result.get('verified')
    for before, after in zip(sessions, sessions[1:]):
        after['changed_fields'] = changes(before['settings'], after['settings'], 'settings.')
        if before['runtime'] is not None and after['runtime'] is not None:
            after['changed_fields'].extend(changes(before['runtime'], after['runtime'], 'runtime.'))
    if sessions:
        manifest['outcome'] = sessions[-1]['outcome']
    agents = roster.values()
    names = agent_names(agents)
    for a in agents:
        manifest['agents'].append({'id': a['id'], 'name': names[a['id']], 'role': a['role'],
                                   'status': a.get('status'), 'parent_id': a.get('parent_id'),
                                   'objective': a.get('objective'), 'tools': a.get('tools')})
    manifest['lifetime_roles'] = dict(Counter(a['role'] for a in agents))
    return manifest


def manifest_markdown(manifest):
    if not manifest or not manifest['sessions']:
        return []
    sessions = manifest['sessions']
    settings = sessions[-1]['settings']
    roles = ', '.join(f"{n} {role}{'s' if n != 1 else ''}" for role, n in manifest['lifetime_roles'].items()) or 'none recorded'
    workers = settings['requested_workers']
    requested = str(workers) if workers is not None else ('adaptive' if
        (settings['features'] or {}).get('mode') == 'adaptive' else 'unrecorded')
    out = ['## Run settings', f"Requested workers: {requested}. Lifetime agents: {roles}.",
           f"Strategy: {settings['strategy'] or 'unrecorded'}. Communication: {settings['communication'] or 'unrecorded'}. "
           f"Delivery: {settings['synthesis'] or 'unrecorded'}. Independent verification: {settings['verification'] or 'unrecorded'}."]
    for s in sessions:
        out.append(f"### Session {s['number']} · {s['outcome']}")
        runtime = s['runtime']
        if runtime:
            for scope, route in runtime['routes'].items():
                if route['kind'] == 'openai':
                    desc = f"OpenAI {route['model']} · reasoning {route['reasoning_effort'] or 'provider default'}"
                elif route['kind'] in ('anthropic', 'xai', 'groq'):
                    desc = f"{route['kind']} {route['model']}"
                elif route['kind'] == 'ollama':
                    desc = f"Ollama {route['model']} - local inference"
                elif route['kind'] == 'scripted':
                    desc = 'scripted fixture'
                else:
                    desc = f"{route['adapter']} · model and reasoning unrecorded"
                out.append(f"**{scope}** — {desc}")
            for role, usage in s.get('model_usage_by_role', {}).items():
                out.append(f"{role.capitalize()} model usage — {usage['calls']} calls, {usage['tokens']:,} tokens, "
                           f"${usage['cost']:.6f}, {usage['uncertain_calls']} uncertain calls.")
            tools = ', '.join(runtime['tools']) or 'none'
            out.append(f"Registered tools: {tools}.")
            if runtime.get('session_call_cap') is not None:
                out.append(f"Shared call limit for this session: {runtime['session_call_cap']}.")
        else:
            out.append('Model, reasoning effort and tool registry were not recorded for this session.')
        budget = s['settings'].get('budget') or {}
        out.append(f"Total limits through this session — USD {budget.get('max_external_cost', 'unknown')}, "
                   f"{budget.get('max_tokens', 'unknown')} tokens, {budget.get('max_agents', 'unknown')} lifetime slots.")
        if 'changed_fields' in s:
            out.append('Changes among comparable settings: ' + (', '.join(s['changed_fields']) or 'none recorded') + '.')
    return out
