"""Loopback-only task dashboard. The controller remains the sole action authority.

HTTP threads only read snapshots. All controller/SQLite writes happen on one
dedicated asyncio thread. Browser requests cannot select plugins, keys or paths.
"""
import asyncio
import hashlib
import json
import os
import re
import secrets
import sqlite3
import socket
import threading
from time import monotonic
import webbrowser
from argparse import Namespace
from contextlib import closing
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html import escape
from .acceptance_profiles import PROFILES as ACCEPTANCE_PROFILES
from .role_models import ROLES, RoleProvider, model_routes
from . import worker_models
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from .benchmarks import ScriptedProvider, builtin_cases
from .config import openai_settings, brave_settings
from .brave_search import configure_search
from .evaluation import make_task
from .models import Budget, Features, Task
from .providers import OpenAIProvider, REASONING_EFFORTS
from .runtime import Controller
from .store import Store
from .dashboard_trace import DashboardTrace
from .integration_contract import settled_result, task_request
from .request_journal import RequestConflict, RequestJournal
from .project_inputs import reference_documents
from .agent_timing import AgentTiming
from .tools import FileWorkspace, PolicyDenied, Registry
from .project_inputs import (validate_files, preview as preview_project, seed_project,
                             changes, changes_zip, ProjectInputError, MAX_REQUEST_BYTES)
from .trace import export_trace
from .sandbox import DockerPython, sandbox_status, source_snapshot, source_zip, enable_program_workflow, validate_required_files
from .continuation import load_checkpoint, restore_controller
from .dependencies import PROFILES, profile_spec, validate_profile, validate_environment, environment

DEFAULT_BUDGET = asdict(Budget(max_external_cost=1, max_wall_time=300))
ACTIVE = {"starting", "running", "stopping"}


class BusyError(ValueError):
    pass


class RunSettingsError(ValueError):
    """Fixed host-authored guidance safe to show in the browser."""


def check_execution_request(task):
    text = (task.objective + ' ' + ' '.join(task.acceptance_criteria)).lower()
    # A preflight hint for explicit Python test-execution requests, not a
    # permissions inference: the host never silently grants execution tools.
    explicit = ('tests in the sandbox' in text or 'tests pass against the final saved source' in text)
    if explicit and not (task.context.get('python_sandbox') or task.context.get('private_test_environment')):
        raise RunSettingsError('This task explicitly requires test execution. Enable “Build & test a Python program” before starting or continuing; file-only mode cannot execute those tests.')


def validate_request(data):
    if not isinstance(data, dict) or set(data) - {"review_packets", "relay_evidence", "swarm_completion", "swarm_exchange", "evidence_packets", "worker_models", "private_source_files", "reference_documents", "role_models", "completion_reserve_percent", "reviewed_program_summary", "request_id", "kind", "objective", "acceptance", "budget", "mode", "fixed_subtasks", "fixed_file_assignments", "worker_briefs", "reasoning_effort", "python_sandbox", "required_files", "project_files", "python_profile", "web_research", "research_questions", "research_requirements", "acceptance_profile", "organization", "preset", "team", "artifact_only"}:
        raise ValueError("Unrecognized run settings")
    request_id = data.get("request_id", "")
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", request_id):
        raise ValueError("A valid request identifier is required")
    kind = data.get("kind", "live")
    if kind not in ("live", "demo"):
        raise ValueError("Choose a live run or the scripted demo")
    if kind == "demo":
        if 'private_source_files' in data:
            raise RunSettingsError('Private sources require a configured team')
        if 'reference_documents' in data:
            raise RunSettingsError('Shared reference documents require a live task')
        if data.get("role_models") or data.get("worker_models"):
            raise RunSettingsError("Role models require a live run")
        if data.get('evidence_packets') or data.get('relay_evidence') or data.get('review_packets'):
            raise RunSettingsError('Evidence packets require a live fixed team')
        if data.get('worker_briefs'):
            raise RunSettingsError('Worker briefs require a live Python build request')
        if data.get('reviewed_program_summary'):
            raise RunSettingsError('Reviewed program summaries require a live Python build request.')
        if data.get('organization') is not None or data.get('preset') is not None or data.get('team') or data.get('artifact_only'):
            raise RunSettingsError('Scripted demo uses its own fixed settings; organization is for live run requests')
        if data.get('project_files'):
            raise ProjectInputError('Project inputs require a Python build run, not the scripted demo.')
        return request_id, kind, None, None
    from .presets import expand_request, validate_artifact_only, preset_record
    try:
        data = expand_request(data)
    except ValueError as exc:
        raise RunSettingsError(str(exc)) from None
    goal = data.get("objective")
    if not isinstance(goal, str) or not goal.strip() or len(goal) > 16000:
        raise ValueError("Enter a goal of 1 to 16000 characters")
    acceptance = data.get("acceptance", [])
    if not isinstance(acceptance, list) or len(acceptance) > 50 or any(not isinstance(x, str) or not x.strip() or len(x) > 2000 for x in acceptance):
        raise ValueError("Use up to 50 nonempty acceptance criteria, at most 2000 characters each")
    raw = data.get("budget", {})
    if not isinstance(raw, dict) or set(raw) - set(DEFAULT_BUDGET):
        raise ValueError("Unrecognized budget settings")
    budget = Budget(**{**DEFAULT_BUDGET, **raw})
    ceilings = {"max_agents": 32, "max_agent_depth": 5, "max_tokens": 2_000_000,
                "max_tool_calls": 1000, "max_wall_time": 3600, "max_external_cost": 100,
                "max_steps_per_agent": 200, "max_output_tokens": 32768}
    if any(getattr(budget, key) > cap for key, cap in ceilings.items()):
        raise ValueError("A dashboard limit is too large; use the CLI for larger workloads")
    from .organization import Organization
    organization = Organization.from_dict(data['organization']) if data.get('organization') is not None else None
    if organization and organization.version >= 3 and organization.communication != 'direct_peer' and not (data.get('artifact_only') or data.get('private_source_files')):
        raise RunSettingsError('Restricted communication requires artifact-only execution. Select Artifacts only and clear Python, file import and web settings before starting.')
    if organization and organization.version >= 2:
        required_slots = organization.coordinator_slots + organization.worker_slots + organization.verifier_slots
        if required_slots > budget.max_agents:
            raise RunSettingsError(f'This team requires {required_slots} lifetime budget slots: one lead, {organization.worker_slots} workers and {organization.verifier_slots} verifiers. Current allowance: {budget.max_agents}. Increase Agent slots or reduce the team.')
    mode = data.get("mode", organization.population if organization else "adaptive")
    if mode not in ("adaptive", "single", "fixed"):
        raise ValueError("Choose adaptive, fixed-team or single-agent mode")
    subtasks = data.get('fixed_subtasks', [])
    if not isinstance(subtasks, list) or any(not isinstance(s, str) or not s.strip() or len(s) > 8000 for s in subtasks):
        raise RunSettingsError('Each worker assignment must be nonempty text, up to 8,000 characters')
    flexible = data.get('preset') == 'flexible'
    review = organization.verification if flexible else 'disabled' if mode == 'single' else 'required'
    if mode == 'fixed':
        worker_count = organization.workers if organization and organization.version >= 4 else len(subtasks)
        if not worker_count or worker_count + 1 + int(review != 'disabled') > budget.max_agents or budget.max_agent_depth < 1:
            raise RunSettingsError('Fixed teams need at least one worker assignment, depth of at least one, and slots for every worker plus the lead and a final verifier')
    elif subtasks:
        raise RunSettingsError('Worker assignments require fixed-team mode')
    if mode == "adaptive" and budget.max_agents < 2 and review != 'disabled':
        raise ValueError("Adaptive mode needs at least two lifetime slots, including its verifier")
    effort = data.get("reasoning_effort") or None
    if effort is not None and effort not in REASONING_EFFORTS:
        raise ValueError("Unknown reasoning effort")
    python_sandbox = data.get("python_sandbox", False)
    if not isinstance(python_sandbox, bool):
        raise ValueError("Python sandbox must be enabled or disabled")
    profile = validate_profile(data.get('python_profile', 'stdlib'))
    if profile != 'stdlib' and not python_sandbox:
        raise RunSettingsError('Package profiles require Python build mode')
    required_files = validate_required_files(data.get('required_files', []))
    if required_files and not python_sandbox:
        raise ValueError("Required output files require Python build mode")
    context = {"python_sandbox": python_sandbox, "required_files": required_files, 'python_profile': profile}
    if 'private_source_files' in data:
        from .private_sources import validate_private_sources
        if (python_sandbox or data.get('artifact_only') or data.get('web_research') or not organization
                or organization.version < 3 or data.get('research_questions')):
            raise RunSettingsError('Choose dedicated private sources and an explicit communication policy')
        context['private_source_files'] = validate_private_sources(data['private_source_files'])
    if 'reference_documents' in data:
        context['reference_documents'] = reference_documents(data['reference_documents'])
    if 'reviewed_program_summary' in data:
        context['reviewed_program_summary'] = data['reviewed_program_summary']
    try:
        workers = worker_models.worker_routes(data.get('worker_models', {}), worker_count if mode == 'fixed' else 0)
    except ValueError as exc:
        raise RunSettingsError(str(exc)) from None
    if 'review_packets' in data:
        context['review_packets'] = data['review_packets']
    if 'relay_evidence' in data:
        context['relay_evidence'] = data['relay_evidence']
    if data.get('swarm_completion', 'strict') != 'strict':
        context['swarm_completion'] = data['swarm_completion']
    if data.get('swarm_exchange', 'standard') != 'standard':
        context['swarm_exchange'] = data['swarm_exchange']
    if workers:
        context['worker_models'] = workers
    routes = model_routes(data.get('role_models', {}))
    if routes:
        context['role_models'] = routes
    reserve = data.get('completion_reserve_percent', 0)
    if type(reserve) is not int or not 0 <= reserve < 100:
        raise RunSettingsError("Completion reserve must be an integer percentage from 0 to 99")
    if reserve and mode != 'single':
        context['completion_reserve_percent'] = reserve
    if 'artifact_only' in data:
        context['artifact_only'] = data['artifact_only']
    if data.get('preset'):
        context['execution_preset'] = preset_record(data)
    from .acceptance_profiles import contract as acceptance_contract
    selected = acceptance_contract(data.get('acceptance_profile'), python_sandbox)
    if selected:
        context['host_acceptance'] = selected
    from .web_research import research_policy
    context['web_research'] = research_policy(data.get('web_research'))
    from .research import configure_research
    configure_research(context, data.get('research_questions', []), data.get('research_requirements', []))
    if 'project_files' in data:
        if not python_sandbox:
            raise ProjectInputError('Enable Python build mode to import an existing project.')
        validate_files(data['project_files'])
    assignments = data.get('fixed_file_assignments')
    if assignments is not None:
        if mode != 'fixed' or not python_sandbox:
            raise RunSettingsError('Explicit worker files require fixed-team Python build mode')
        if not isinstance(assignments, list) or len(assignments) != worker_count:
            raise RunSettingsError('Provide one file list per worker; an empty list means investigation only')
        groups = [validate_required_files(group) for group in assignments]
        validate_required_files([path for group in groups for path in group])
        context['fixed_file_assignments'] = groups
    try:
        validate_artifact_only(context)
        task = Task(goal.strip(), tuple(x.strip() for x in acceptance), budget=budget,
                    context=context, worker_briefs=data.get('worker_briefs', ()),
                    evidence_packets=data.get('evidence_packets', ()),
                    features=Features(mode=mode, verification=review != 'disabled'),
                    require_verification=review == 'required',
                    fixed_subtasks=tuple(s.strip() for s in subtasks), organization=organization)
    except ValueError as exc:
        raise RunSettingsError(str(exc)) from None
    return request_id, kind, task, effort


@dataclass
class Run:
    id: str
    directory: Path
    task_id: str | None = None
    objective: str = ""
    state: str = "starting"
    created: str = ""
    kind: str = "saved"
    error: str | None = None
    controller: Controller | None = None
    future: object = None
    sandbox_image: str | None = None
    cancel_requested: bool = False


class Dashboard:
    def __init__(self, runs_dir, env_file=None, *, settings_loader=None, search_settings_loader=None, live_factory=OpenAIProvider, demo_delay=.4, sandbox_probe=sandbox_status):
        self.root = Path(runs_dir).absolute()
        FileWorkspace(self.root)  # Reject symlink/reparse ancestors before resolving.
        self.root = self.root.resolve()
        self.load_settings = settings_loader or (lambda: openai_settings(Namespace(
            env_file=env_file, model=None, input_price=None, output_price=None, reasoning_effort=None)))
        self.live_factory = live_factory
        self.env_file = Path(env_file or '.env').absolute()
        self.load_search_settings = search_settings_loader or (lambda: brave_settings(env_file))
        self.demo_delay = demo_delay
        self.sandbox_probe = sandbox_probe
        self.runs = {}
        self.journal = RequestJournal(self.root)
        self._poll_lock = threading.Lock()
        self._poll_key = self._poll_trace = None
        self._history_lock = threading.Lock()
        self._history_cursors = {}
        self.lock = threading.RLock()
        self._restore_handles()
        self.closed = False
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._loop, name="aawf-dashboard", daemon=True)
        self.thread.start()

    def _restore_handles(self):
        for id_, directory, objective, kind, created, task_id in self.journal.runs():
            if id_ in self.runs and self.runs[id_].future is not None:
                continue
            run = Run(id_, self.journal.workspace.path(directory), task_id, objective, 'interrupted', created, kind)
            run.error = 'Launch was recorded. Execution is unconfirmed; inspect its trace before continuing.'
            if task_id:
                event = {}
                try:
                    with closing(self._database(run.directory)) as db:
                        last = db.execute('SELECT body FROM events WHERE task_id=? ORDER BY seq DESC LIMIT 1', (task_id,)).fetchone()
                    event = json.loads(last[0]) if last else {}
                    if event.get('event_type') in {'CHECKPOINT_SAVED', 'TASK_COMPLETED'}:
                        record = event['payload']['record']
                        run.state = record['status']
                        run.error = record.get('reconciled_write', {}).get('message')
                    elif event.get('event_type') == 'MODEL_REQUESTED' and event['payload'].get('model_state_hash'):
                        run.error = 'The lead request was interrupted. Settle its usage before continuing.'
                    elif event.get('event_type') in ('FILE_EFFECT_OBSERVED','PEER_SETTLEMENT_PENDING'):
                        run.error = event['payload']['message']
                    elif (event.get('event_type') == 'PRIVATE_FILE_WRITTEN' or (event.get('event_type') == 'TOOL_CALLED' and event['payload'].get('write_intent'))
                          or (event.get('event_type') == 'TOOL_COMPLETED' and event['payload'].get('write_call_id'))):
                        from .file_recovery import reconcile
                        with closing(self.journal.lease()):
                            directory = FileWorkspace(run.directory)
                            for suffix in ('', '-wal', '-shm', '-journal'):
                                directory.path('trace.sqlite' + suffix)
                            files = directory.path('files')
                            workspace = FileWorkspace(files) if files.is_dir() else None
                            with closing(Store(run.directory / 'trace.sqlite')) as store:
                                run.state, run.error = reconcile(store, task_id, workspace)
                    elif event.get('event_type') in ('TOOL_CALLED','TOOL_FAILED','WEB_SEARCH_STARTED','WEB_FETCH_STARTED'):
                        run.error = ('The host has no verified completion receipt for the interrupted tool. '
                                     'Check the destination or provider for its outcome and any charge. '
                                     'The run stays interrupted to prevent a duplicate side effect.')
                except RequestConflict:
                    pass  # A live host still owns this execution.
                except (ValueError, PolicyDenied) as exc:
                    if event.get('event_type') in ('TOOL_CALLED', 'TOOL_COMPLETED', 'PRIVATE_FILE_WRITTEN'):
                        run.error = str(exc)
                except (OSError, sqlite3.Error, KeyError):
                    pass
            self.runs[id_] = run

    def _loop(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_forever()
        finally:
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            self.loop.run_until_complete(self.loop.shutdown_default_executor())
            self.loop.close()

    def configuration(self):
        try:
            settings = self.load_settings()
            public = {"ready": True, "model": settings["model"],
                      "reasoning_effort": settings.get("reasoning_effort"),
                      "input_price": settings["input_price"], "output_price": settings["output_price"]}
        except (ValueError, OSError):
            public = {"ready": False, "message": "Live configuration needs attention. Check OPENAI_API_KEY, AAWF_MODEL and prices in .env. The demo works without a key."}
        try:
            search = self.load_search_settings()
            discovery = {'ready': bool(search), 'cost_per_search': search['cost_per_search'] if search else None}
        except (ValueError, OSError):
            discovery = {'ready': False, 'cost_per_search': None}
        sandbox = self.sandbox_probe()
        profiles = []
        for profile in PROFILES:
            status = sandbox if profile == 'stdlib' else self.sandbox_probe(profile=profile)
            profiles.append({'id': profile, 'label': profile_spec(profile)['label'],
                             'ready': status['ready'], 'message': status['message']})
        return {"live": public, 'brave': discovery, "budget": DEFAULT_BUDGET, "runs_directory": str(self.root),
                'python_profiles': profiles, "sandbox": {k: sandbox[k] for k in ("ready", "message")}}

    def _sandbox(self, task, saved=None):
        profile = task.context.get('python_profile', 'stdlib')
        if saved is not None:
            validate_environment(saved)
            if saved['profile'] != profile:
                raise RunSettingsError('Continuation cannot change the saved Python profile')
        state = self.sandbox_probe(profile=profile, image_id=saved['image_id'] if saved else None)
        if not state['ready']:
            raise RunSettingsError(state['message'])
        selected = environment(profile, state['image_id'])
        if saved is not None and saved != selected:
            raise RunSettingsError('Continuation requires the same immutable Python environment')
        task.context['execution_environment'] = selected
        return state

    def start(self, data):
        request_id, kind, task, effort = validate_request(data)
        with self.lock:
            if self.closed:
                raise BusyError("Dashboard is shutting down")
            fingerprint = self.journal.fingerprint('start', None, data)
            existing = self.journal.lookup(request_id, fingerprint)
            reserved = None
            if existing:
                if existing not in self.runs:
                    self._restore_handles()
                reserved = self.runs[existing]
                if reserved.future or reserved.task_id or reserved.directory.exists():
                    return existing
            if any(r.state in ACTIVE for r in self.runs.values()):
                raise BusyError("A run is already active. Stop it or wait for it to finish")
            settings = None
            sandbox = None
            search_settings = None
            if kind == "live":
                check_execution_request(task)
                search_settings = self._search(task)
                settings = self.load_settings()
                if task.context.get("python_sandbox"):
                    sandbox = self._sandbox(task)
                if effort is not None:
                    settings = {**settings, "reasoning_effort": effort}
                if task.context.get('role_models') or task.context.get('worker_models'):
                    default = {key: settings.get(key) for key in ('model', 'input_price', 'output_price', 'reasoning_effort')}
                    task.context['role_models'] = model_routes({role: task.context.get('role_models', {}).get(role, default)
                                                              for role in ROLES})
            id_ = existing or "gui_" + uuid4().hex
            run = reserved or Run(id_, self.root / id_, objective=task.objective if task else "Scripted parallel research demo",
                      created=datetime.now(timezone.utc).isoformat(), kind=kind,
                      sandbox_image=sandbox["image_id"] if sandbox else None)
            run.sandbox_image = sandbox["image_id"] if sandbox else None
            return self._launch(request_id, fingerprint, run, task, settings, reserved=bool(reserved),
                                input_files=data.get('project_files'), search_settings=search_settings)

    def _launch(self, key, fingerprint, run, task, settings, *, checkpoint_anchor=None, reserved=False, **kwargs):
        if task and task.context.get('worker_models'):
            try:
                kwargs['worker_backends'] = worker_models.backends(
                    task.context['worker_models'], self.env_file, settings, self.live_factory)
            except ValueError as exc:
                raise RunSettingsError(str(exc)) from None
        try:
            lease = self.journal.lease()
        except RequestConflict:
            existing = self.journal.lookup(key, fingerprint)
            if existing:
                if existing not in self.runs:
                    self._restore_handles()
                return existing
            raise
        try:
            existing = self.journal.lookup(key, fingerprint)
            if existing and (not reserved or run.directory.exists()):
                self._restore_handles()
                lease.close()
                return existing
            if checkpoint_anchor:
                with closing(self._database(run.directory)) as db:
                    head = db.execute('SELECT hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
                if head != checkpoint_anchor:
                    raise RequestConflict('The checkpoint changed while preparing this continuation')
                receipt = kwargs['continuation'].get('reconciled_write')
                if receipt:
                    from .file_recovery import confirm_observation
                    if receipt.get('workspace') == 'private':
                        from .private_recovery import confirm
                        state = kwargs['continuation']
                        with closing(Store.readonly(run.directory/'trace.sqlite')) as store:
                            confirm(store, state['id'], receipt, state['task']['context']['private_source_files'])
                    else:
                        confirm_observation(run.directory, receipt)
            if not existing:
                if checkpoint_anchor is None and getattr(self, 'grant', None) and len(self.journal.runs()) >= self.grant.max_runs:
                    raise RunSettingsError('Caller lifetime run allowance exhausted')
                self.journal.record(key, fingerprint, run, callbacks=getattr(self, 'callbacks', None),
                                    anchor=checkpoint_anchor)
            run.state, run.error, run.controller, run.cancel_requested = 'starting', None, None, False
            self.runs[run.id] = run
            async def execute_with_lease():
                try:
                    await self._execute(run, task, settings, **kwargs)
                finally:
                    lease.close()
            work = execute_with_lease()
            try:
                run.future = asyncio.run_coroutine_threadsafe(work, self.loop)
            except BaseException:
                work.close()
                run.state, run.future = 'interrupted', None
                raise
            return run.id
        except BaseException:
            lease.close()
            raise

    def _search(self, task):
        settings = self.load_search_settings() if (task.context.get('web_research') or {}).get('search') else None
        configure_search(task, settings)
        return settings

    def resume(self, id_, data):
        if not isinstance(data, dict) or set(data) - {'request_id', 'budget', 'python_sandbox', 'reasoning_effort', 'note'}:
            raise RunSettingsError('Use the continuation form to choose total limits and capabilities')
        with self.lock:
            if self.closed:
                raise BusyError('Dashboard is shutting down')
            key = data.get('request_id', '')
            if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,64}', key):
                raise RunSettingsError('A valid continuation request identifier is required')
            fingerprint = self.journal.fingerprint('resume', id_, data)
            if self.journal.lookup(key, fingerprint):
                return id_
            run = self.runs.get(id_)
            if run is None:
                raise KeyError('Unknown run')
            if any(r.state in ACTIVE for r in self.runs.values()):
                raise BusyError('Pause the active run before continuing another')
            if run.kind == 'demo':
                raise RunSettingsError('Continuation currently supports live file/Python tasks, not scripted demos')
            with closing(self._database(run.directory)):
                pass  # Validate the discovered directory and database path.
            store = Store(run.directory / 'trace.sqlite')
            try:
                store.db.execute('BEGIN')
                state = load_checkpoint(store, run.task_id)
                anchor = store.db.execute('SELECT hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
                if not isinstance(data.get('budget', {}), dict):
                    raise RunSettingsError('Budget must contain total limits')
                request = {'request_id': key, 'objective': state['task']['objective'],
                           'acceptance': state['task']['acceptance_criteria'],
                           'mode': state['task']['features']['mode'],
                           'organization': state['task'].get('organization'),
                           'swarm_completion': state['task']['context'].get('swarm_completion', 'strict'),
                           'swarm_exchange': state['task']['context'].get('swarm_exchange', 'standard'),
                           'review_packets': state['task']['context'].get('review_packets', False),
                           'relay_evidence': state['task']['context'].get('relay_evidence', False),
                           'artifact_only': state['task']['context'].get('artifact_only', False),
                           'fixed_subtasks': state['task'].get('fixed_subtasks', []),
                           'worker_briefs': state['task'].get('worker_briefs', []),
                           'evidence_packets': state['task'].get('evidence_packets', []),
                           'fixed_file_assignments': state['task']['context'].get('fixed_file_assignments'),
                           'required_files': state['task']['context'].get('required_files', []),
                           'python_profile': state['task']['context'].get('python_profile', 'stdlib'),
                           'acceptance_profile': (state['task']['context'].get('host_acceptance') or {}).get('profile'),
                           'reviewed_program_summary': state['task']['context'].get('reviewed_program_summary', False),
                           'web_research': state['task']['context'].get('web_research'),
                           'research_questions': [q['text'] for q in (state['task']['context'].get('research_contract') or {}).get('questions', [])],
                           'research_requirements': [f"{p['question_id'].split('_')[1]}: {p['text']}" for p in (state['task']['context'].get('research_contract') or {}).get('requirements', [])],
                           'budget': {**state['task']['budget'], **data.get('budget', {})},
                           'python_sandbox': data.get('python_sandbox', state['task']['context'].get('python_sandbox', False)),
                           'reasoning_effort': data.get('reasoning_effort')}
                saved_context = state['task']['context']
                if (saved_context.get('research_contract') or {}).get('version') == 2:
                    task.context['research_contract']['version'] = 2  # Preserve the saved review contract.
                if saved_context.get('operator_file_approval'):
                    raise RunSettingsError('This run requires its trusted terminal approval host.')
                if saved_context.get('role_providers'):
                    raise RunSettingsError('Custom Python provider routes require their trusted CLI host')
                request['role_models'] = saved_context.get('role_models', {})
                request['worker_models'] = saved_context.get('worker_models', {})
                if request['role_models'] and data.get('reasoning_effort'):
                    raise RunSettingsError('Role-routed runs preserve the saved effort for each role')
                preset = saved_context.get('execution_preset', {})
                if preset.get('name') == 'flexible':
                    org = request.pop('organization')
                    request.update(preset='flexible', team={'delegation': preset['delegation'], 'review': preset['review'],
                        **{key: org[key] for key in ('worker_slots','verifier_slots','communication','max_active_solvers')}})
                if 'private_source_files' in saved_context:
                    request['private_source_files'] = saved_context['private_source_files']
                _, _, task, effort = validate_request(request)
                if 'private_test_environment' in saved_context:
                    task.context['private_test_environment'] = saved_context['private_test_environment']
                if 'web_search_cost' in state['task']['context']:
                    task.context['web_search_cost'] = state['task']['context']['web_search_cost']
                search_settings = self._search(task)
                check_execution_request(task)
                note = data.get('note', '')
                if not isinstance(note, str) or len(note) > 4000:
                    raise RunSettingsError('Keep the continuation note under 4,000 characters')
                try:
                    settings = self.load_settings()
                except (ValueError, OSError):
                    raise RunSettingsError('Check the local .env model, key and pricing configuration') from None
                if effort is not None:
                    settings = {**settings, 'reasoning_effort': effort}
                image_id = None
                workspace = FileWorkspace(run.directory / 'files')
                capabilities = [] if task.context.get('artifact_only') or task.context.get('private_source_files') else workspace.tools()
                if task.context.get('python_sandbox'):
                    sandbox = self._sandbox(task, state['task']['context'].get('execution_environment'))
                    image_id = sandbox['image_id']
                    capabilities += DockerPython(workspace, image_id, task.context['execution_environment']).tools()
                # Preflight all restore constraints before accepting/paying.
                probe = Controller(task, None, store, Registry(capabilities))
                from .web_research import enable_web_research
                enable_web_research(probe, search_settings)
                restore_controller(probe, state, task.budget, python_sandbox=task.context.get('python_sandbox'), note=note)
            except ValueError as exc:
                raise RunSettingsError(str(exc)) from None
            finally:
                store.close()
            run.sandbox_image = image_id
            return self._launch(key, fingerprint, run, task, settings, checkpoint_anchor=anchor,
                                continuation=state, note=note, search_settings=search_settings)

    async def _execute(self, run, task, settings, continuation=None, note='', input_files=None, search_settings=None,
                       worker_backends=None):
        store = None
        try:
            if continuation is None:
                run.directory.mkdir()
            store = Store(run.directory / "trace.sqlite")
            if run.kind == "demo":
                case = builtin_cases()[0]
                task = make_task(case)
                base = ScriptedProvider()
                delay = self.demo_delay

                class AnimatedDemo:
                    def manifest_routes(self):
                        return {'all agents': base}, None

                    def estimate(self, context, max_output_tokens):
                        return base.estimate(context, max_output_tokens)

                    async def next(self, context, max_output_tokens):
                        await asyncio.sleep(delay)
                        return await base.next(context, max_output_tokens)

                provider = AnimatedDemo()
                registry = Registry(case.tools())
            else:
                routes = task.context.get('role_models', {})
                if routes or worker_backends:
                    backends = {role: self.live_factory(**{**settings, **spec}) for role, spec in model_routes(routes).items()}
                    default = None if set(backends) == set(ROLES) else self.live_factory(**settings)
                    provider = RoleProvider(default, backends, worker_backends)
                else:
                    provider = self.live_factory(**settings)
                workspace = FileWorkspace(run.directory / "files")
                capabilities = [] if task.context.get('artifact_only') or task.context.get('private_source_files') else workspace.tools()
                if run.sandbox_image:
                    capabilities += DockerPython(workspace, run.sandbox_image, task.context['execution_environment']).tools()
                registry = Registry(capabilities)
            controller = Controller(task, provider, store, registry)
            if run.kind != 'demo':
                controller.recovery_workspace = workspace
            from .web_research import enable_web_research
            enable_web_research(controller, search_settings)
            if input_files is not None and not continuation:
                seed_project(controller, workspace, input_files)
            if continuation:
                restore_controller(controller, continuation, task.budget, python_sandbox=task.context.get('python_sandbox'), note=note)
            if run.sandbox_image:
                enable_program_workflow(controller, workspace)
            if not continuation:
                controller.emit("DASHBOARD_RUN_CREATED", {"kind": run.kind})
            with self.lock:
                run.controller, run.task_id, run.objective = controller, controller.id, task.objective
                self.journal.bind(run.id, controller.id)
                stop = run.state == "stopping"
                if not stop:
                    run.state = "running"
            if stop:
                self.loop.call_soon(controller.request_stop if run.cancel_requested else controller.request_pause)
            result = await controller.run()
            (run.directory / "result.json").write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
            export_trace(store, controller.id, run.directory / "trace.html")
            with self.lock:
                run.state = result.status
        except Exception:
            # Do not reflect plugin exceptions or environment values into HTTP.
            with self.lock:
                run.error = "Run could not finish. Inspect its saved trace and local configuration."
                run.state = "failed"
        finally:
            if store:
                store.close()

    def stop(self, id_, *, cancel=False, request_id=None):
        with self.lock:
            run = self.runs.get(id_)
            if run is None:
                raise KeyError("Unknown run")
            if request_id is not None:
                if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,64}', request_id):
                    raise RunSettingsError('Invalid lifecycle request identifier')
                fingerprint = self.journal.fingerprint('cancel' if cancel else 'pause', id_, {})
                if self.journal.lookup(request_id, fingerprint):
                    return False
                if run.future is None and run.state == 'interrupted':
                    # Another process might own this handle. Acknowledge a
                    # control only if it can be delivered or execution has stopped.
                    self.journal.lease().close()
                self.journal.record(request_id, fingerprint, run)
            if run.state not in ACTIVE:
                return False
            run.cancel_requested |= cancel
            run.state = "stopping"
            if run.controller:
                self.loop.call_soon_threadsafe(run.controller.request_stop if run.cancel_requested else run.controller.request_pause)
            return True

    def _database(self, directory):
        # Only discovered direct children, never user-supplied filesystem paths.
        if directory.parent != self.root:
            raise ValueError("Run is outside the configured directory")
        db = directory / "trace.sqlite"
        try:
            FileWorkspace._reject_link(directory)
            FileWorkspace._reject_link(db)
        except PolicyDenied as exc:
            raise ValueError("Linked run databases are not allowed") from exc
        if not db.is_file() or db.stat().st_nlink != 1:
            raise ValueError("Run database is unavailable")
        return sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)

    def settle_request(self, id_, request_id, usage):
        from .settlement import settle
        with self.lock, closing(self.journal.lease()):
            run = self.runs[id_]
            with closing(self._database(run.directory)):
                pass
            directory = FileWorkspace(run.directory)
            for suffix in ('','-journal','-shm','-wal'):
                directory.path('trace.sqlite'+suffix)
            with closing(Store(run.directory/'trace.sqlite')) as store:
                changed = settle(store,run.directory,run.task_id,request_id,usage)
            if changed:
                self._restore_handles()
            return changed

    def history(self):
        return self.history_page(limit=150)['runs']

    def history_page(self, goal='', before='', limit=25):
        if len(goal) > 512 or len(before) > 80 or not 1 <= limit <= 150:
            raise ValueError('Invalid history query')
        with self._history_lock:
            self._discover_history()
        needle = goal.strip().casefold()
        with self.lock:
            ordered = sorted(self.runs.values(), key=lambda r: (r.created, r.id), reverse=True)
            active_id = next((r.id for r in ordered if r.state in ACTIVE), None)
            anchor = self.runs.get(before)
            if before and anchor is None:
                raise ValueError('Unknown history cursor')
            matches = [r for r in ordered if needle in r.objective.casefold()]
            start = next((i for i, r in enumerate(matches) if (r.created, r.id) < (anchor.created, anchor.id)),
                         len(matches)) if anchor else 0
            page = matches[start:start + limit]
            return {'runs': [{"id": r.id, "objective": r.objective[:160], "state": r.state,
                              "created": r.created, "kind": r.kind} for r in page],
                    'total': len(matches), 'start': start, 'active_id': active_id,
                    'next': page[-1].id if start + len(page) < len(matches) else None}

    def _discover_history(self):
        with self.lock:
            known = {(r.directory, r.task_id): r for r in self.runs.values()}
        for directory in sorted(self.root.iterdir(), key=lambda p: p.name):
            if not directory.is_dir():
                continue
            try:
                with closing(self._database(directory)) as db:
                    db.execute('BEGIN')
                    stat = (directory / 'trace.sqlite').stat()
                    identity = (stat.st_dev, stat.st_ino)
                    previous, cursor = self._history_cursors.get(directory, (None, 0))
                    last = db.execute('SELECT coalesce(max(seq),0) FROM records').fetchone()[0]
                    if previous != identity or last < cursor:
                        cursor = 0
                    for task_id, body in db.execute("SELECT task_id,body FROM records WHERE seq>? AND kind='result' ORDER BY seq", (cursor,)):
                        result = json.loads(body)
                        existing = known.get((directory, task_id))
                        if existing:
                            with self.lock:
                                if existing.id.startswith('saved_') and existing.state not in ACTIVE:
                                    existing.state = result['status']
                            continue
                        events = [json.loads(row[0]) for row in db.execute("SELECT body FROM events WHERE task_id=? ORDER BY seq LIMIT 4", (task_id,))]
                        start = next((event for event in events if event["event_type"] == "TASK_STARTED"), None)
                        kind = next((event["payload"].get("kind", "saved") for event in events if event["event_type"] == "DASHBOARD_RUN_CREATED"), "saved")
                        if not start:
                            continue
                        id_ = "saved_" + hashlib.sha256((directory.name + task_id).encode()).hexdigest()[:24]
                        with self.lock:
                            known[directory, task_id] = self.runs.setdefault(id_, Run(id_, directory, task_id, start["payload"]["objective"],
                                result["status"], start["timestamp"], kind=kind))
                    self._history_cursors[directory] = identity, last
            except (ValueError, OSError, sqlite3.Error, KeyError, TypeError):
                continue

    def event_page(self, id_, before=None, limit=200):
        if type(limit) is not int or not 1 <= limit <= 200 or (
                before is not None and (type(before) is not int or not 1 <= before <= 2**63 - 1)):
            raise ValueError("Invalid event cursor or page size")
        with self.lock:
            run = self.runs[id_]
            task_id = run.task_id
        rows = []
        if task_id:
            with closing(self._database(run.directory)) as db:
                where = 'task_id=?' if before is None else 'task_id=? AND seq<?'
                args = (task_id,) if before is None else (task_id, before)
                rows = db.execute(f'SELECT seq,body FROM events WHERE {where} ORDER BY seq DESC LIMIT ?',
                                  (*args, limit + 1)).fetchall()
        page = rows[:limit]
        return {'events': [json.loads(body) for _, body in reversed(page)],
                'older_before': page[-1][0] if len(rows) > limit else None}

    def snapshot(self, id_, *, full_events=False):
        with self._poll_lock:
            return self._snapshot(id_, full_events)

    def _snapshot(self, id_, full_events):
        with self.lock:
            run = self.runs.get(id_)
            if run is None:
                raise KeyError("Unknown run")
            info = {"id": run.id, "objective": run.objective, "state": run.state, "created": run.created,
                    "kind": run.kind, "error": run.error, "directory": str(run.directory), "task_id": run.task_id}
        trace = DashboardTrace(full_events)
        integrity = None
        task_id = info['task_id']
        if task_id:
            try:
                with closing(self._database(run.directory)) as db:
                    db.execute("BEGIN")  # Events and records come from one consistent snapshot.
                    if info['state'] in ACTIVE and not full_events:
                        identity = (run.directory / 'trace.sqlite').stat()
                        key = (id_, task_id, identity.st_dev, identity.st_ino)
                        if key != self._poll_key:
                            self._poll_key, self._poll_trace = key, trace
                        trace = self._poll_trace
                    elif self._poll_key and self._poll_key[0] == id_ and info['state'] not in ACTIVE:
                        self._poll_key = self._poll_trace = None
                    trace.read(db, task_id)
                    if info["state"] not in ACTIVE:
                        integrity = True
                        previous = "0" * 64
                        for body, prev, digest in db.execute("SELECT body,previous_hash,hash FROM events ORDER BY seq"):
                            integrity &= prev == previous and hashlib.sha256((previous + body).encode()).hexdigest() == digest
                            previous = digest
            except (ValueError, OSError, sqlite3.Error):
                self._poll_key = self._poll_trace = None
                trace = DashboardTrace(full_events)
                info["error"] = "Trace is not available yet; retry shortly."
        records = lambda kind: [value for (k, _), value in trace.latest.items() if k == kind]
        results = records("result")
        result = results[-1] if results and info['state'] not in ACTIVE else None
        reservations = trace.reservations
        started, resumed = trace.started, trace.resumed
        events = [event for _, event in trace.tail]
        older_before = trace.tail[0][0] if trace.count > len(trace.tail) else None
        task = resumed['payload']['task'] if resumed else started['payload'] if started else {}
        segment_start = resumed or started
        elapsed = result['elapsed_time'] if result else (resumed['payload']['elapsed_before'] if resumed else 0) + max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(segment_start['timestamp'] if segment_start else info['created'])).total_seconds())
        if events and events[-1]['event_type'] == 'CHECKPOINT_SAVED':
            checkpoint = events[-1]['payload']['record']
            if checkpoint.get('reconciled_write'):
                result = None
                elapsed = checkpoint['elapsed']
        can_resume = (info['state'] not in ACTIVE and info['state'] != 'completed' and info['kind'] != 'demo'
                      and integrity is True and bool(events) and events[-1]['event_type'] in {'CHECKPOINT_SAVED', 'TASK_COMPLETED'})
        if can_resume and events[-1]['event_type']=='CHECKPOINT_SAVED' and events[-1]['payload']['record'].get('overrun'):
            can_resume = False
        info['can_settle'] = bool(info['state']=='interrupted' and integrity and reservations and events
                                  and ((events[-1]['event_type'] in ('FILE_EFFECT_OBSERVED','PEER_SETTLEMENT_PENDING') and events[-1]['payload'].get('has_checkpoint'))
                                       or (events[-1]['event_type']=='MODEL_REQUESTED' and events[-1]['payload'].get('model_state_hash'))))
        info.update(agents=records("agent"), artifacts=records("artifact"), messages=records("message"),
                    agent_timing=(trace.timing if integrity is not False else AgentTiming({})).snapshot(records("agent"),
                                              datetime.now(timezone.utc) if info['state'] in ACTIVE else None),
                    work_items=records('work_item'),
                    file_ownership=next(iter(records('file_ownership')), {'owners': {}, 'scopes': {}}),
                    file_handoffs=records('file_handoff'),
                    verification=records("verification"), claims=records("claim"), result=result,
                    events=events, older_before=older_before, event_count=trace.count, integrity=integrity,
                    budget=task.get('budget', {}), task_context=task.get('context', {}), execution_mode=task.get('features', {}).get('mode'), can_resume=can_resume,
                    metrics={"tokens": trace.tokens, "cost": trace.cost, "uncertain_calls": trace.uncertain, "tool_calls": trace.tools,
                             "reserved_cost": sum(p["reserved_cost"] for p in reservations.values()),
                             "reserved_tokens": sum(p["reserved_tokens"] for p in reservations.values()),
                             "elapsed": elapsed, "requests_in_flight": len(reservations)})
        if trace is self._poll_trace:
            # Python callers own their snapshot. Timing rows and metrics were
            # constructed for this response; records and event payloads are cached.
            for key in ('agents', 'artifacts', 'messages', 'work_items', 'file_ownership',
                        'file_handoffs', 'verification', 'claims', 'events', 'budget', 'task_context'):
                info[key] = deepcopy(info[key])
        from .run_guidance import guidance, replan_note
        names = {a['id']: a.get('display_name') or a['id'] for a in info['agents']}
        info['pending_requests'] = [dict(agent_id=actor, display_name=names.get(actor, actor), **reservation)
                                    for actor, reservation in reservations.items()]
        info['continuation_guidance'] = guidance(info)
        info['replan_note'] = replan_note(info)
        return info

    def export(self, id_):
        from .trace import render_trace
        return render_trace(self.report_data(id_))

    def report_data(self, id_):
        from .programming_scorecard import programming_scorecard
        from .run_manifest import run_manifest
        snapshot = self.snapshot(id_, full_events=True)
        if snapshot["state"] in ACTIVE:
            raise BusyError("Wait for the run to stop before exporting")
        # Export the selected task, not another task sharing the same database.
        data = {"task_id": snapshot["task_id"], "events": snapshot["events"], "agent_timing": snapshot["agent_timing"],
            "agents": snapshot["agents"], "artifacts": snapshot["artifacts"], "claims": snapshot["claims"],
            "verification": snapshot["verification"],
            "results": [snapshot["result"]] if snapshot["result"] else [], "integrity": snapshot["integrity"]}
        directory = self.runs[id_].directory
        data['run_manifest'] = run_manifest(data)
        data['programming_scorecard'] = programming_scorecard(data, directory / 'files', directory.name)
        return data

    def report(self, id_, markdown=False):
        from .report import report_html, report_markdown
        data = self.report_data(id_)
        return report_markdown(data) if markdown else report_html(data)

    def verified_project(self, id_):
        grant = getattr(self, 'grant', None)
        if grant and not grant.allow_files:
            raise BusyError('Project export requires file access')
        snapshot = self.snapshot(id_, full_events=True)
        if snapshot['state'] != 'completed':
            raise BusyError('Project export requires a completed run')
        try:
            result = settled_result(snapshot)
            if result['status'] != 'completed' or not result['verified']:
                raise ValueError
            programs = [a for a in result['output']['artifacts']
                        if a['type'] == 'program' and a['id'] in result['evidence']]
            if len(programs) != 1 or not isinstance(programs[0]['content'], dict):
                raise ValueError
            digest = programs[0]['content'].get('source_snapshot_sha256')
            if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
                raise ValueError
            run = self.runs[id_]
            if run.directory.parent != self.root:
                raise ValueError
            return source_zip(run.directory / 'files', snapshot['task_context'].get('execution_environment'),
                              expected_digest=digest)
        except ValueError:
            raise BusyError('A verified program matching the saved source is unavailable') from None

    def project_files(self, id_, archive=False):
        with self.lock:
            run = self.runs.get(id_)
            if run is None:
                raise KeyError("Unknown run")
            if run.state in ACTIVE:
                raise BusyError("Wait for the run to finish before downloading its files")
        if run.directory.parent != self.root:
            raise ValueError("Run is outside the configured directory")
        snapshot = self.snapshot(id_)
        if snapshot['integrity'] is False:
            raise ValueError('Audit integrity failed; cannot export saved runtime metadata')
        runtime = snapshot.get('task_context', {}).get('execution_environment')
        if archive:
            return source_zip(run.directory / "files", runtime)
        _, manifest, digest = source_snapshot(run.directory / "files")
        return {"files": manifest, "snapshot_sha256": digest, "directory": str(run.directory / "files"),
                'execution_environment': runtime,
                "note": "Current saved source files. CLI runs sharing one directory may have overwritten files from older tasks."}

    def project_changes(self, id_, archive=False):
        with self.lock:
            run = self.runs.get(id_)
            if run is None:
                raise KeyError('Unknown run')
            if run.state in ACTIVE:
                raise BusyError('Pause the run or wait for it to finish before reviewing changes')
            if run.directory.parent != self.root:
                raise ValueError('Run is outside the configured directory')
            # Use the same read-only, path-checked connection as saved-run views.
            with closing(self._database(run.directory)) as db:
                reader = Store.__new__(Store)
                reader.db = db
                return (changes_zip if archive else changes)(reader, run.task_id, run.directory / 'files')

    def close(self):
        with self.lock:
            self.closed = True
            active = [r for r in self.runs.values() if r.state in ACTIVE]
        for run in active:
            self.stop(run.id)
        try:
            for run in active:
                if run.future:
                    run.future.result(timeout=35)
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(timeout=35)


def make_server(dashboard, port=8765, *, caller_token=None):
    if caller_token is not None and (not isinstance(caller_token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', caller_token)):
        raise ValueError('Use a private randomly generated URL-safe caller token of at least 32 characters')
    if getattr(dashboard, 'grant', None) and caller_token is None:
        raise ValueError('A scoped caller listener requires a private caller token')
    token = caller_token or secrets.token_urlsafe(32)
    assets = Path(__file__).with_name("web")

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, format, *args):
            pass  # Goals, headers and response bodies never go to HTTP logs.

        def send(self, status, value, content_type="application/json; charset=utf-8", download=False):
            body = value if isinstance(value, bytes) else json.dumps(value, allow_nan=False).encode() if content_type.startswith("application/json") else value.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            if download:
                filename = download if isinstance(download, str) else ("aawf-project.zip" if content_type == "application/zip" else "aawf-trace.html")
                self.send_header("Content-Disposition", 'attachment; filename="' + filename + '"')
            self.end_headers()
            self.wfile.write(body)

        def allowed(self, api=False):
            route = urlsplit(self.path).path
            if caller_token is not None and route not in ('/api/v1/health', '/api/v1/teams') and not route.startswith('/api/v1/runs'):
                self.send(404, {'error': 'Not found'})
                return False
            hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            if host not in hosts or (origin and origin != "http://" + host):
                self.send(403, {"error": "Only same-origin loopback requests are allowed"})
                return False
            if api and not secrets.compare_digest(self.headers.get("X-AAWF-Token", ""), token):
                self.send(403, {"error": "Reload the dashboard to establish a local session"})
                return False
            return True

        def do_GET(self):
            path = urlsplit(self.path).path
            if not self.allowed(path.startswith("/api/")):
                return
            try:
                if path == '/api/v1/teams' and hasattr(dashboard, 'teams'):
                    try:
                        self.send(200, dict(version=1, teams=dashboard.teams()))
                    except RunSettingsError as exc:
                        self.send(400, {'error': str(exc)})
                elif path == '/api/v1/health':
                    with dashboard.lock:
                        busy = any(r.state in ACTIVE for r in dashboard.runs.values())
                        ready = not dashboard.closed and dashboard.thread.is_alive()
                    self.send(200, dict(version=1, ready=ready, busy=busy,
                                        mode=getattr(self.server, 'service_mode', 'embedded'),
                                        instance=getattr(self.server, 'service_id', None)))
                elif path == "/":
                    options = ''.join(f'<option value="{escape(key)}">{escape(spec["label"])}</option>'
                                      for key, spec in ACCEPTANCE_PROFILES.items())
                    page = (assets / "index.html").read_text(encoding="utf-8")
                    self.send(200, page.replace("__SESSION_TOKEN__", token).replace("__ACCEPTANCE_OPTIONS__", options),
                              "text/html; charset=utf-8")
                elif path in ("/app.js", "/app.css"):
                    self.send(200, (assets / path[1:]).read_text(encoding="utf-8"), "text/javascript; charset=utf-8" if path.endswith(".js") else "text/css; charset=utf-8")
                elif path == "/api/config":
                    self.send(200, dashboard.configuration())
                elif path == "/api/runs":
                    self.send(200, dashboard.history())
                elif re.fullmatch(r"/api/v1/runs/[a-z0-9_]+/status", path):
                    snap = dashboard.snapshot(path.split('/')[4])
                    self.send(200, {'version': 1, 'run_id': snap['id'], 'task_id': snap['task_id'],
                                    'status': snap['state'], 'can_resume': snap['can_resume'],
                                    'usage': snap['metrics'], 'pending_requests': snap['pending_requests'], 'error': snap['error']})
                elif re.fullmatch(r"/api/v1/runs/[a-z0-9_]+/artifacts/[A-Za-z0-9_]+", path):
                    _, _, _, _, run_id, _, artifact_id = path.split('/')
                    snap = dashboard.snapshot(run_id, full_events=True)
                    if snap['state'] in ACTIVE or snap['integrity'] is not True:
                        raise BusyError('Artifact retrieval requires a settled, intact trace')
                    artifact = next((e['payload']['record'] for e in reversed(snap['events'])
                                     if e['payload'].get('kind') == 'artifact' and
                                     e['payload']['record']['id'] == artifact_id), None)
                    self.send(200 if artifact else 404, {'version': 1, 'artifact': artifact} if artifact else {'error': 'Unknown artifact'})
                elif re.fullmatch(r"/api/v1/runs/[a-z0-9_]+/result", path):
                    snapshot = dashboard.snapshot(path.split('/')[4], full_events=True)
                    if snapshot['state'] in ACTIVE:
                        raise BusyError('Wait for the run to settle before reading its result')
                    try:
                        result = settled_result(snapshot)
                    except ValueError:
                        self.send(409, {'error': 'A settled, audit-verified result is unavailable'})
                        return
                    self.send(200, result)
                elif re.fullmatch(r"/api/v1/runs/[a-z0-9_]+/project\.zip", path):
                    self.send(200, dashboard.verified_project(path.split('/')[4]), "application/zip", download=True)
                elif path == "/api/history":
                    try:
                        query = parse_qs(urlsplit(self.path).query, strict_parsing=True, keep_blank_values=True, max_num_fields=3)
                        if set(query) - {'goal', 'before', 'limit'} or any(len(v) != 1 for v in query.values()):
                            raise ValueError
                        page = dashboard.history_page(query.get('goal', [''])[0], query.get('before', [''])[0],
                                                      int(query.get('limit', ['25'])[0]))
                    except ValueError:
                        self.send(400, {'error': 'Invalid saved-run search or page'})
                        return
                    self.send(200, page)
                elif re.fullmatch(r"/api/runs/[a-z0-9_]+", path):
                    self.send(200, dashboard.snapshot(path.rsplit("/", 1)[1]))
                elif re.fullmatch(r"/api/(?:v1/)?runs/[a-z0-9_]+/events", path):
                    try:
                        query = parse_qs(urlsplit(self.path).query, strict_parsing=True, keep_blank_values=True, max_num_fields=2)
                        if set(query) - {'before', 'limit'} or any(len(v) != 1 for v in query.values()):
                            raise ValueError
                        page = dashboard.event_page(path.split('/')[-2], int(query['before'][0]) if 'before' in query else None,
                                                    int(query.get('limit', ['200'])[0]))
                    except ValueError:
                        self.send(400, {'error': 'Invalid event page request'})
                        return
                    self.send(200, page)
                elif re.fullmatch(r"/api/runs/[a-z0-9_]+/export", path):
                    self.send(200, dashboard.export(path.split("/")[3]), "text/html; charset=utf-8", download=True)
                elif re.fullmatch(r"/api/runs/[a-z0-9_]+/manifest\.json", path):
                    self.send(200, dashboard.report_data(path.split('/')[3])['run_manifest'], download="aawf-manifest.json")
                elif re.fullmatch(r"/api/runs/[a-z0-9_]+/sources\.(html|md)", path):
                    from .research_report import sources_html, sources_markdown
                    markdown = path.endswith('.md')
                    content = (sources_markdown if markdown else sources_html)(dashboard.report_data(path.split('/')[3]))
                    self.send(200, content, 'text/markdown; charset=utf-8' if markdown else 'text/html; charset=utf-8',
                              download='aawf-sources.md' if markdown else 'aawf-sources.html')
                elif re.fullmatch(r"/api/(?:v1/)?runs/[a-z0-9_]+/report\.(html|md)", path):
                    markdown = path.endswith(".md")
                    self.send(200, dashboard.report(path.split("/")[-2], markdown=markdown),
                              "text/markdown; charset=utf-8" if markdown else "text/html; charset=utf-8",
                              download="aawf-report.md" if markdown else "aawf-report.html")
                elif re.fullmatch(r"/api/runs/[a-z0-9_]+/files", path):
                    self.send(200, dashboard.project_files(path.split("/")[3]))
                elif re.fullmatch(r"/api/runs/[a-z0-9_]+/project.zip", path):
                    self.send(200, dashboard.project_files(path.split("/")[3], archive=True), "application/zip", download=True)
                elif re.fullmatch(r"/api/runs/[a-z0-9_]+/changes(?:\.zip)?", path):
                    archive = path.endswith('.zip')
                    self.send(200, dashboard.project_changes(path.split('/')[3], archive),
                              'application/zip' if archive else 'application/json; charset=utf-8',
                              download='aawf-changes.zip' if archive else False)
                else:
                    self.send(404, {"error": "Not found"})
            except KeyError:
                self.send(404, {"error": "Run not found"})
            except (BusyError, RequestConflict) as exc:
                self.send(409, {"error": str(exc)})
            except (OSError, ValueError, PolicyDenied, sqlite3.Error):
                self.send(500, {"error": "Unable to read the saved run"})

        def do_POST(self):
            if not self.allowed(api=True):
                # Closing with unread request bytes can reset a Windows socket
                # before the client receives the 403. Finish the reply first.
                try:
                    self.connection.shutdown(socket.SHUT_WR)
                    remaining = int(self.headers.get("Content-Length", "0"))
                    if 0 < remaining <= MAX_REQUEST_BYTES:
                        deadline = monotonic() + 1
                        while remaining and (wait := deadline - monotonic()) > 0:
                            self.connection.settimeout(wait)
                            chunk = self.rfile.read1(min(remaining, 65536))
                            if not chunk:
                                break
                            remaining -= len(chunk)
                except (ValueError, OSError):
                    pass
                return
            path = urlsplit(self.path).path
            try:
                length = int(self.headers.get("Content-Length", "0"))
                limit = MAX_REQUEST_BYTES if path in {'/api/runs', '/api/v1/runs', '/api/project-preview'} else 100_000
                if not 0 < length <= limit or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                    raise ValueError("Send a bounded JSON request")
                data = json.loads(self.rfile.read(length))
                if caller_token is None and path in ('/api/models', '/api/provider-key'):
                    saving = path == '/api/provider-key'
                    fields = {'provider','key'} if saving else {'provider'}
                    if not isinstance(data, dict) or set(data) != fields or data['provider'] not in (*worker_models.KEYS, 'ollama'):
                        raise RunSettingsError('Choose a supported provider.')
                    try:
                        if saving:
                            worker_models.save_key(dashboard.env_file, data['provider'], data['key'])
                            response = {'saved': True}
                        else:
                            response = {'models': worker_models.discover(data['provider'], dashboard.env_file)}
                    except worker_models.ProviderError as exc:
                        raise RunSettingsError(exc.safe_message) from None
                    except (ValueError, OSError, TypeError):
                        raise RunSettingsError('Check the provider key and local service. Saving requires a writable .env file and no process override.') from None
                    self.send(200, response)
                elif path == '/api/project-preview':
                    if not isinstance(data, dict) or set(data) != {'project_files'}:
                        raise ProjectInputError('Preview needs only the selected source files.')
                    self.send(200, preview_project(data['project_files']))
                elif path == "/api/runs":
                    self.send(202, {"id": dashboard.start(data)})
                elif path == "/api/v1/runs":
                    self.send(202, {"version": 1, "run_id": dashboard.start(task_request(data))})
                elif re.fullmatch(r"/api/v1/runs/[a-z0-9_]+/(pause|cancel|resume)", path):
                    run_id, command = path.split('/')[-2:]
                    if command == 'resume':
                        dashboard.resume(run_id, data)
                    elif isinstance(data, dict) and set(data) == {'request_id'} and isinstance(data['request_id'], str):
                        dashboard.stop(run_id, cancel=command == 'cancel', request_id=data['request_id'])
                    else:
                        raise RunSettingsError('Pause and cancel require a request identifier')
                    self.send(202, {'version': 1, 'run_id': run_id})
                elif caller_token is None and re.fullmatch(r"/api/runs/[a-z0-9_]+/settle", path):
                    if not isinstance(data,dict) or set(data) != {'request_event_id','usage'}:
                        raise RunSettingsError('Choose the pending request and a settlement method.')
                    try:
                        applied = dashboard.settle_request(path.split('/')[3],data['request_event_id'],data['usage'])
                    except ValueError as exc:
                        raise RunSettingsError(str(exc)) from exc
                    self.send(200, {'applied':applied})
                elif re.fullmatch(r"/api/runs/[a-z0-9_]+/stop", path):
                    self.send(200, {"stopping": dashboard.stop(path.split("/")[3])})
                elif re.fullmatch(r"/api/runs/[a-z0-9_]+/resume", path):
                    self.send(202, {"id": dashboard.resume(path.split('/')[3], data)})
                else:
                    self.send(404, {"error": "Not found"})
            except (BusyError, RequestConflict) as exc:
                self.send(409, {"error": str(exc)})
            except KeyError:
                self.send(404, {"error": "Run not found"})
            except (RunSettingsError, ProjectInputError) as exc:
                self.send(400, {'error': str(exc)})
            except (ValueError, TypeError):
                # Validation errors are host-authored, but JSON decoding errors
                # can echo input. Keep the HTTP error text fixed.
                self.send(400, {"error": "Invalid run settings. Check the goal, limits and .env configuration."})
            except (OSError, sqlite3.Error):
                self.send(500, {"error": "Unable to start or stop the run"})

    class LocalHTTPServer(ThreadingHTTPServer):
        # Windows SO_REUSEADDR permits multiple listeners on the same port,
        # allowing a stale dashboard to silently serve requests after restart.
        allow_reuse_address = os.name != "nt"

        def server_bind(self):
            if os.name == "nt":
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    server = LocalHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def serve(runs_dir=Path("runs"), env_file=None, port=8765, open_browser=True):
    dashboard = Dashboard(runs_dir, env_file)
    try:
        server = make_server(dashboard, port)
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"AAWF dashboard: {url}\nPress Ctrl+C to stop the server and any active GUI run.", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever(poll_interval=.2)
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    finally:
        dashboard.close()
    return 0
